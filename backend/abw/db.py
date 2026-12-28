import os
import re
import sqlite3
import threading
import unicodedata
from functools import lru_cache

from . import config, langs

_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS series (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, norm TEXT NOT NULL, added_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_series_norm ON series(norm);
CREATE TABLE IF NOT EXISTS edition (
    id INTEGER PRIMARY KEY, series_id INTEGER NOT NULL REFERENCES series(id),
    lang TEXT NOT NULL, name TEXT NOT NULL, norm TEXT NOT NULL,
    audible_asin TEXT, monitored INTEGER, link_source TEXT NOT NULL DEFAULT 'abs',
    synced_at TEXT, sync_error TEXT,
    UNIQUE(lang, norm)
);
CREATE TABLE IF NOT EXISTS book (
    id INTEGER PRIMARY KEY, edition_id INTEGER REFERENCES edition(id),
    lang TEXT NOT NULL, asin TEXT, title TEXT NOT NULL, subtitle TEXT,
    author TEXT, narrator TEXT, sequence TEXT, seq REAL,
    release_date TEXT, runtime_min INTEGER, cover_url TEXT,
    abs_item_id TEXT UNIQUE, owned INTEGER NOT NULL DEFAULT 0,
    size INTEGER, num_files INTEGER, added_at TEXT,
    progress REAL, finished INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_book_edition ON book(edition_id);
CREATE INDEX IF NOT EXISTS idx_book_asin ON book(asin);
CREATE TABLE IF NOT EXISTS author_catalog (
    author_norm TEXT NOT NULL, lang TEXT NOT NULL, series_asin TEXT NOT NULL,
    series_title TEXT NOT NULL, book_count INTEGER NOT NULL, cover_url TEXT,
    first_asin TEXT, fetched_at TEXT NOT NULL,
    PRIMARY KEY(author_norm, lang, series_asin)
);
CREATE TABLE IF NOT EXISTS author_fetch (
    author_norm TEXT NOT NULL, lang TEXT NOT NULL, fetched_at TEXT NOT NULL,
    PRIMARY KEY(author_norm, lang)
);
CREATE TABLE IF NOT EXISTS watchlist (
    asin TEXT PRIMARY KEY, lang TEXT, title TEXT, author TEXT, series TEXT,
    cover_url TEXT, kind TEXT NOT NULL DEFAULT 'book', added_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS task_run (
    id INTEGER PRIMARY KEY, key TEXT NOT NULL, started TEXT NOT NULL,
    finished TEXT, status TEXT NOT NULL, message TEXT
);
CREATE TABLE IF NOT EXISTS download (
    id INTEGER PRIMARY KEY, book_id INTEGER NOT NULL, source TEXT NOT NULL, indexer TEXT,
    release_title TEXT NOT NULL, guid TEXT, size INTEGER, score INTEGER, reasons TEXT,
    marker TEXT NOT NULL UNIQUE, client_id TEXT, state TEXT NOT NULL, progress REAL,
    path TEXT, error TEXT, auto INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_download_book ON download(book_id);
CREATE TABLE IF NOT EXISTS setting (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS abs_tag (item TEXT NOT NULL, tag TEXT NOT NULL, PRIMARY KEY(item, tag));
CREATE TABLE IF NOT EXISTS book_search (
    book_id INTEGER PRIMARY KEY, attempts INTEGER NOT NULL DEFAULT 0, last_search TEXT, next_search TEXT,
    last_result TEXT, hits INTEGER, unsure INTEGER
);
CREATE TABLE IF NOT EXISTS book_result (book_id INTEGER PRIMARY KEY, searched_at TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS narrator_seen (narrator TEXT NOT NULL, asin TEXT NOT NULL, seen_at TEXT NOT NULL, PRIMARY KEY(narrator, asin));
CREATE TABLE IF NOT EXISTS invite (code TEXT PRIMARY KEY, name TEXT NOT NULL, created TEXT NOT NULL, expires TEXT NOT NULL, opened TEXT, created_by INTEGER);
CREATE TABLE IF NOT EXISTS manual_hidden (path TEXT PRIMARY KEY, hidden_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS manual_auto (path TEXT PRIMARY KEY, book_id INTEGER, tried_at TEXT NOT NULL, result TEXT);
CREATE TABLE IF NOT EXISTS upgrade_search (
    book_id INTEGER PRIMARY KEY, attempts INTEGER NOT NULL DEFAULT 0, last_search TEXT, next_search TEXT, last_result TEXT, text TEXT
);
CREATE TABLE IF NOT EXISTS book_reject (book_id INTEGER NOT NULL, guid TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY(book_id, guid));
CREATE TABLE IF NOT EXISTS book_hide (book_id INTEGER NOT NULL, guid TEXT NOT NULL, until TEXT NOT NULL, PRIMARY KEY(book_id, guid));
CREATE TABLE IF NOT EXISTS convert_job (
    id INTEGER PRIMARY KEY, book_id INTEGER NOT NULL, state TEXT NOT NULL, message TEXT,
    started TEXT NOT NULL, finished TEXT, src_files INTEGER, src_bytes INTEGER, out_bytes INTEGER
);
CREATE TABLE IF NOT EXISTS chapter_job (book_id INTEGER PRIMARY KEY, state TEXT NOT NULL, message TEXT, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS libsplit_job (
    book_id INTEGER PRIMARY KEY, title TEXT, rel_path TEXT, lang TEXT, state TEXT NOT NULL, message TEXT,
    parent_id INTEGER, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ebook_job (
    id INTEGER PRIMARY KEY, book_id INTEGER NOT NULL, indexer TEXT, release_title TEXT NOT NULL, guid TEXT, size INTEGER,
    score INTEGER, marker TEXT NOT NULL UNIQUE, client_id TEXT, state TEXT NOT NULL, error TEXT, imported_to TEXT,
    auto INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ebook_job_book ON ebook_job(book_id);
CREATE TABLE IF NOT EXISTS ebook_search (
    book_id INTEGER PRIMARY KEY, attempts INTEGER NOT NULL DEFAULT 0, last_search TEXT, next_search TEXT,
    last_result TEXT, message TEXT
);
CREATE TABLE IF NOT EXISTS session (token_hash TEXT PRIMARY KEY, created REAL NOT NULL, expires REAL NOT NULL, agent TEXT);
CREATE TABLE IF NOT EXISTS wishlist_item (
    source TEXT NOT NULL, ext_id TEXT NOT NULL, title TEXT NOT NULL, author TEXT, asin TEXT, lang TEXT,
    state TEXT NOT NULL, checked_at TEXT NOT NULL, PRIMARY KEY(source, ext_id)
);
CREATE TABLE IF NOT EXISTS user (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'user',
    goodreads_user TEXT NOT NULL DEFAULT '', goodreads_shelf TEXT NOT NULL DEFAULT 'to-read', created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS follow (
    user_id INTEGER NOT NULL, kind TEXT NOT NULL, key TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(user_id, kind, key)
);
CREATE TABLE IF NOT EXISTS notification (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT, link TEXT, cover TEXT,
    dedupe TEXT NOT NULL, created TEXT NOT NULL, read_at TEXT, UNIQUE(user_id, dedupe)
);
CREATE INDEX IF NOT EXISTS idx_notification_user ON notification(user_id, id);
CREATE TABLE IF NOT EXISTS user_progress (
    user_id INTEGER NOT NULL, book_id INTEGER NOT NULL, progress REAL, finished INTEGER NOT NULL DEFAULT 0, updated TEXT,
    PRIMARY KEY(user_id, book_id)
);
-- Zusammengeführte Karte: Serienname aus Audiobookshelf -> Fassung, auf die er zeigt (abw/merge.py)
CREATE TABLE IF NOT EXISTS edition_alias (
    lang TEXT NOT NULL, norm TEXT NOT NULL, edition_id INTEGER NOT NULL, created TEXT NOT NULL, PRIMARY KEY(lang, norm)
);
-- Hörposition vor «als gehört markieren», damit «nicht gehört» sie zurückbringt
CREATE TABLE IF NOT EXISTS mark_undo (
    user_id INTEGER NOT NULL, book_id INTEGER NOT NULL, cur_time REAL, progress REAL, created TEXT NOT NULL, PRIMARY KEY(user_id, book_id)
);
CREATE TABLE IF NOT EXISTS rating (
    user_id INTEGER NOT NULL, book_id INTEGER NOT NULL, stars INTEGER, updated TEXT NOT NULL, PRIMARY KEY(user_id, book_id)
);
-- Sprecher bewerten, unabhängig vom Buch (voices): Wertung und Stummschalten je Benutzer, dazu jede gestellte Frage.
-- end_seq: Bandnummer, wenn die Frage beim letzten Band der Serie kam
CREATE TABLE IF NOT EXISTS narrator_rating (
    user_id INTEGER NOT NULL, norm TEXT NOT NULL, name TEXT NOT NULL, stars INTEGER, muted INTEGER NOT NULL DEFAULT 0, updated TEXT NOT NULL,
    PRIMARY KEY(user_id, norm)
);
CREATE TABLE IF NOT EXISTS narrator_ask (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, norm TEXT NOT NULL, book_id INTEGER, edition_id INTEGER, end_seq REAL, at TEXT NOT NULL,
    UNIQUE(user_id, norm, book_id)
);
CREATE TRIGGER IF NOT EXISTS narrator_ask_book_gone AFTER DELETE ON book BEGIN UPDATE narrator_ask SET book_id=NULL WHERE book_id=OLD.id; END;
CREATE TRIGGER IF NOT EXISTS narrator_ask_edition_gone AFTER DELETE ON edition BEGIN UPDATE narrator_ask SET edition_id=NULL WHERE edition_id=OLD.id; END;
CREATE TABLE IF NOT EXISTS volume_pick (  -- von Hand gewählte Ausgabe (Lesung) eines fehlenden Bandes (editions.py)
    edition_id INTEGER NOT NULL, seq REAL NOT NULL, part INTEGER NOT NULL DEFAULT 0, asin TEXT NOT NULL, data TEXT NOT NULL, at TEXT NOT NULL,
    PRIMARY KEY(edition_id, seq, part)
);
CREATE TRIGGER IF NOT EXISTS volume_pick_edition_gone AFTER DELETE ON edition BEGIN DELETE FROM volume_pick WHERE edition_id=OLD.id; END;
-- Buch gelöscht: Bewertung mit, sonst hinge sie an einem neuen Buch, das dieselbe ID bekommt
CREATE TRIGGER IF NOT EXISTS rating_book_gone AFTER DELETE ON book BEGIN DELETE FROM rating WHERE book_id=OLD.id; END;
-- Buch gelöscht: offene Downloads dazu scheitern sichtbar, statt später die Ankunftsprüfung aufzuhalten oder an einem
-- neuen Buch mit derselben ID zu hängen
CREATE TRIGGER IF NOT EXISTS download_book_gone AFTER DELETE ON book BEGIN
    UPDATE download SET state='failed', error='Das Buch gibt es im Bestand nicht mehr', updated=strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
    WHERE book_id=OLD.id AND state IN ('queued','downloading','arrived','verified','review');
END;
CREATE TABLE IF NOT EXISTS auto_follow (
    user_id INTEGER NOT NULL, kind TEXT NOT NULL, key TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(user_id, kind, key)
);
-- Schlüssel ausserhalb der Sitzung: «ics» = Kalender-Abo (nur der Kalender, Schlüssel lesbar gespeichert, damit der Link
-- sich wieder anzeigen lässt), «api» = API-Schlüssel mit den Rechten des Benutzers (nur als Hash gespeichert)
CREATE TABLE IF NOT EXISTS user_token (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, kind TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE, token TEXT, name TEXT,
    hint TEXT, created TEXT NOT NULL, last_used TEXT
);
-- Zusammengeführte Autoren: derselbe Autor unter einer anderen Schreibweise (Audible führt manche Autoren mehrfach)
CREATE TABLE IF NOT EXISTS author_alias (alias_norm TEXT PRIMARY KEY, alias_name TEXT NOT NULL, target_name TEXT NOT NULL, created TEXT NOT NULL);
-- Einstellungen je Benutzer für Meldungen: «off:<Art>» = 1 schaltet eine Meldungsart ab, «digest» = weekly sammelt Push
CREATE TABLE IF NOT EXISTS notify_pref (user_id INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(user_id, key));
-- Stummgeschaltet: Serie bleibt markiert (Kalender, Liste), meldet aber nichts
CREATE TABLE IF NOT EXISTS follow_mute (
    user_id INTEGER NOT NULL, kind TEXT NOT NULL, key TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(user_id, kind, key)
);
CREATE TABLE IF NOT EXISTS push_sub (
    endpoint TEXT PRIMARY KEY, user_id INTEGER NOT NULL, p256dh TEXT NOT NULL, auth TEXT NOT NULL, agent TEXT,
    created TEXT NOT NULL, last_ok TEXT, fails INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS push_inbox (
    id INTEGER PRIMARY KEY, endpoint TEXT NOT NULL, payload TEXT NOT NULL, created TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_push_inbox ON push_inbox(endpoint, id);
-- Eigene Regale auf «Hören» (abw/shelves.py)
CREATE TABLE IF NOT EXISTS shelf (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, name TEXT NOT NULL, rules TEXT NOT NULL, match TEXT NOT NULL DEFAULT 'all',
    sort TEXT NOT NULL DEFAULT 'added', position INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL
);
-- Rückgängig für Stapeländerungen in Audiobookshelf (abw/journal.py)
CREATE TABLE IF NOT EXISTS change_batch (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, label TEXT NOT NULL, created TEXT NOT NULL, undone TEXT, undo_note TEXT
);
CREATE TABLE IF NOT EXISTS change_item (
    batch_id INTEGER NOT NULL, book_id INTEGER NOT NULL, abs_item_id TEXT NOT NULL, before TEXT NOT NULL, cover_file TEXT
);
CREATE INDEX IF NOT EXISTS idx_change_item ON change_item(batch_id);
-- Importläufe je Titel (abw/runlog.py)
CREATE TABLE IF NOT EXISTS import_run (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, user_id INTEGER, started TEXT NOT NULL, finished TEXT, summary TEXT
);
CREATE TABLE IF NOT EXISTS import_run_item (
    run_id INTEGER NOT NULL, outcome TEXT NOT NULL, title TEXT NOT NULL, author TEXT, reason TEXT, extra TEXT
);
CREATE INDEX IF NOT EXISTS idx_import_run_item ON import_run_item(run_id);
-- Tagespensum: bis zu einem Datum ein Buch oder eine Serie fertig hören (kind «book» oder «series», ref deren ID)
CREATE TABLE IF NOT EXISTS listen_goal (
    user_id INTEGER NOT NULL, kind TEXT NOT NULL, ref INTEGER NOT NULL, target TEXT NOT NULL, created TEXT NOT NULL,
    PRIMARY KEY(user_id, kind, ref)
);
CREATE TABLE IF NOT EXISTS listen_session (
    id TEXT PRIMARY KEY, abs_user_id TEXT NOT NULL, username TEXT, item_id TEXT, lang TEXT, title TEXT, author TEXT,
    day TEXT NOT NULL, started TEXT NOT NULL, updated TEXT NOT NULL, seconds INTEGER NOT NULL DEFAULT 0, raw_seconds INTEGER,
    pos_start REAL, pos_end REAL, duration REAL, device TEXT
);
CREATE INDEX IF NOT EXISTS idx_listen_day ON listen_session(day, abs_user_id);
CREATE TABLE IF NOT EXISTS listen_progress (
    abs_user_id TEXT NOT NULL, item_id TEXT NOT NULL, progress REAL, finished INTEGER NOT NULL DEFAULT 0, finished_at TEXT, updated TEXT,
    PRIMARY KEY(abs_user_id, item_id)
);
CREATE TABLE IF NOT EXISTS author_auto (
    lang TEXT NOT NULL, series_asin TEXT NOT NULL, author_norm TEXT NOT NULL, created TEXT NOT NULL,
    PRIMARY KEY(lang, series_asin)
);
-- Download-Adressen gespeicherter Treffer ohne Schlüssel (abw/links.py), kind usenet oder torrent
CREATE TABLE IF NOT EXISTS release_link (kind TEXT NOT NULL, guid TEXT NOT NULL, saved TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(kind, guid));
CREATE INDEX IF NOT EXISTS idx_release_link_saved ON release_link(saved);
CREATE TABLE IF NOT EXISTS cache (
    key TEXT PRIMARY KEY, value TEXT NOT NULL, fetched_at TEXT NOT NULL
);
-- Bis 0.31: einzige Liste je Benutzer. Seither playlist und playlist_item; kind edition = ganze Fassung (zeigt den nächsten Band), book = Einzelbuch
CREATE TABLE IF NOT EXISTS toread (
    user_id INTEGER NOT NULL, kind TEXT NOT NULL, ref_id INTEGER NOT NULL, pos REAL NOT NULL, source TEXT NOT NULL,
    added TEXT NOT NULL, PRIMARY KEY(user_id, kind, ref_id)
);
-- Wiedergabelisten (abw/lists.py); std = Standardliste, eine je Benutzer. Die Tabelle toread darüber ist der alte Stand vor den Listen
CREATE TABLE IF NOT EXISTS playlist (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, name TEXT NOT NULL DEFAULT '', pos REAL NOT NULL, std INTEGER NOT NULL DEFAULT 0,
    keep INTEGER NOT NULL DEFAULT 0, timed INTEGER NOT NULL DEFAULT 0, t_from INTEGER NOT NULL DEFAULT 21, t_to INTEGER NOT NULL DEFAULT 5,
    mirror INTEGER NOT NULL DEFAULT 1, played TEXT, created TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_playlist_std ON playlist(user_id) WHERE std=1;
CREATE TABLE IF NOT EXISTS playlist_item (
    list_id INTEGER NOT NULL, user_id INTEGER NOT NULL, kind TEXT NOT NULL, ref_id INTEGER NOT NULL, pos REAL NOT NULL, source TEXT NOT NULL,
    added TEXT NOT NULL, PRIMARY KEY(list_id, kind, ref_id)
);
CREATE INDEX IF NOT EXISTS idx_playlist_item_user ON playlist_item(user_id, list_id);
-- Von ABW in Audiobookshelf angelegte Playlists (abw/listmirror.py): items = zuletzt übertragene Bücher
CREATE TABLE IF NOT EXISTS playlist_abs (
    user_id INTEGER NOT NULL, list_id INTEGER NOT NULL, library TEXT NOT NULL, abs_id TEXT NOT NULL, name TEXT NOT NULL, items TEXT NOT NULL,
    PRIMARY KEY(user_id, list_id, library)
);
-- Von einer Liste fertig gehört (bleibt, wenn der Eintrag wegfällt) und dort abgelehnte Vorschläge: Grundlage für abw/listfit.py
CREATE TABLE IF NOT EXISTS playlist_heard (
    list_id INTEGER NOT NULL, user_id INTEGER NOT NULL, book_id INTEGER NOT NULL, at TEXT NOT NULL, PRIMARY KEY(list_id, book_id)
);
CREATE TABLE IF NOT EXISTS playlist_dismiss (
    list_id INTEGER NOT NULL, user_id INTEGER NOT NULL, asin TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(list_id, asin)
);
CREATE TABLE IF NOT EXISTS playlist_note (user_id INTEGER PRIMARY KEY, at TEXT NOT NULL);
-- Aus Entdecken auf eine Liste gesetzt, aber noch nicht in der Bibliothek (Audible war nicht erreichbar): nach der Aufnahme einreihen
CREATE TABLE IF NOT EXISTS toread_pending (user_id INTEGER NOT NULL, asin TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(user_id, asin));
-- Weiterempfehlen: Serie (kind edition) oder Einzelbuch von einem Benutzer an einen anderen; state open, accepted, declined
CREATE TABLE IF NOT EXISTS toread_rec (
    id INTEGER PRIMARY KEY, from_user INTEGER NOT NULL, to_user INTEGER NOT NULL, kind TEXT NOT NULL, ref_id INTEGER NOT NULL,
    created TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'open', UNIQUE(from_user, to_user, kind, ref_id)
);
-- Wer wem empfehlen darf, wenn die Einstellung rec_mode auf «custom» steht
CREATE TABLE IF NOT EXISTS rec_allow (from_user INTEGER NOT NULL, to_user INTEGER NOT NULL, PRIMARY KEY(from_user, to_user));
-- Vorschlag «nicht auf die Liste»: ausgeblendet, solange book_id der nächste Band ist
CREATE TABLE IF NOT EXISTS toread_dismiss (user_id INTEGER NOT NULL, edition_id INTEGER NOT NULL, book_id INTEGER, created TEXT NOT NULL, PRIMARY KEY(user_id, edition_id));
-- Drei Serien aus Entdecken unter der Liste: «Nicht auf die Liste» (Buch- und Serien-ASIN)
CREATE TABLE IF NOT EXISTS toread_pick_dismiss (user_id INTEGER NOT NULL, asin TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(user_id, asin));
-- Von Hand entfernte Serien: nicht automatisch wieder einreihen
CREATE TABLE IF NOT EXISTS toread_skip (user_id INTEGER NOT NULL, edition_id INTEGER NOT NULL, created TEXT NOT NULL, PRIMARY KEY(user_id, edition_id));
-- Geteilte Hörstelle (abw/player.py): kurzer Ausschnitt zum Anhören, zählt beim Empfänger nirgends
CREATE TABLE IF NOT EXISTS player_share (
    token TEXT PRIMARY KEY, book_id INTEGER NOT NULL, start REAL NOT NULL, seconds INTEGER NOT NULL,
    user_id INTEGER NOT NULL, created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS asin_check (  -- ASIN-Abgleich: Ergebnis je Buch; asin = ASIN beim Prüfen (ändert sie sich, neu prüfen)
    book_id INTEGER PRIMARY KEY, asin TEXT, state TEXT NOT NULL, best TEXT, best_title TEXT, best_min INTEGER, asin_min INTEGER,
    best_why TEXT, asin_why TEXT, checked_at TEXT NOT NULL, applied_at TEXT, prev_asin TEXT
);
CREATE TABLE IF NOT EXISTS folder_move (  -- Ordnerstruktur: verschobene Buchordner, zum Zurücknehmen
    id INTEGER PRIMARY KEY, book_id INTEGER NOT NULL, old_rel TEXT NOT NULL, new_rel TEXT NOT NULL, moved_at TEXT NOT NULL,
    abs_ok INTEGER NOT NULL DEFAULT 0, undone_at TEXT
);
CREATE TABLE IF NOT EXISTS folder_ignore (  -- Ordnerstruktur: ausgeblendeter Vorschlag; gilt, solange das Ziel gleich bleibt
    book_id INTEGER PRIMARY KEY, to_rel TEXT NOT NULL, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS probe (  -- ffprobe-Ergebnis je Datei, gilt solange Grösse und Änderungszeit gleich sind; übersteht Neustarts
    path TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, data TEXT NOT NULL, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chapter_names (  -- Kapitelnamen von Audible: Vorschlag, übernommen, passt nicht (chapters.py)
    book_id INTEGER PRIMARY KEY, state TEXT NOT NULL, message TEXT, preview TEXT, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rss_seen (guid TEXT PRIMARY KEY, at TEXT NOT NULL);  -- schon gelesene Indexer-Einträge (rss.py)
CREATE TABLE IF NOT EXISTS rss_hit (  -- Treffer neuer Indexer-Einträge für fehlende Bände (rss.py)
    id INTEGER PRIMARY KEY, at TEXT NOT NULL, guid TEXT NOT NULL, release_title TEXT, indexer TEXT, size INTEGER, book_id INTEGER,
    score INTEGER, verdict TEXT, blocked INTEGER NOT NULL DEFAULT 0, action TEXT
);
CREATE INDEX IF NOT EXISTS idx_rss_hit_at ON rss_hit(at);
CREATE TABLE IF NOT EXISTS preflight_log (  -- Sicherheitsprüfung der Downloads (preflight.py), vor dem Start und nach der Ankunft
    id INTEGER PRIMARY KEY, at TEXT NOT NULL, stage TEXT NOT NULL, book_id INTEGER, source TEXT, release_title TEXT, guid TEXT,
    marker TEXT, verdict TEXT NOT NULL, findings TEXT, mode TEXT
);
CREATE INDEX IF NOT EXISTS idx_preflight_at ON preflight_log(at);
CREATE TABLE IF NOT EXISTS book_report (  -- Mitglieder melden ein Problem an einem Buch im Bestand (reports.py)
    id INTEGER PRIMARY KEY, book_id INTEGER NOT NULL, user_id INTEGER NOT NULL, reason TEXT NOT NULL, note TEXT,
    position REAL, state TEXT NOT NULL DEFAULT 'open', created TEXT NOT NULL, resolved_at TEXT, resolved_by INTEGER, answer TEXT
);
CREATE INDEX IF NOT EXISTS idx_book_report_state ON book_report(state);
CREATE TABLE IF NOT EXISTS note (  -- Notizen an Sätzen im Mitlesen (notes.py), zusätzlich als Lesezeichen in Audiobookshelf
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, book_id INTEGER NOT NULL, time REAL NOT NULL, quote TEXT, text TEXT,
    created TEXT NOT NULL, mark_time INTEGER
);
CREATE INDEX IF NOT EXISTS idx_note_user ON note(user_id, book_id);
CREATE TABLE IF NOT EXISTS translation (  -- Übersetzungen beim Mitlesen (translate.py), je Dienst, Sprache und Text
    key TEXT PRIMARY KEY, provider TEXT NOT NULL, target TEXT NOT NULL, text TEXT NOT NULL, created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS integrity (  -- Bestandsprüfung: Lücken aus Null-Bytes (unfertige Torrents)
    book_id INTEGER PRIMARY KEY, checked_at TEXT NOT NULL, sig TEXT NOT NULL, state TEXT NOT NULL, detail TEXT
);
"""


def conn() -> sqlite3.Connection:
    c = getattr(_local, "c", None)
    if c is None:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(config.DB_PATH, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        c.create_function("abw_order_seq", 1, order_seq, deterministic=True)
        _local.c = c
    return c


MIGRATIONS = [  # (Tabelle, Spalte, Typ) für Spalten, die nach der ersten Version dazukamen
    ("rating", "narrator_stars", "INTEGER"),  # bis 0.26: Sterne für den Sprecher je Buch; seither narrator_rating
    ("book", "pub_year", "TEXT"),  # Erscheinungsjahr laut Audiobookshelf (publishedYear), Platzhalter {pubyear}
    ("user_token", "scope", "TEXT"),  # API-Schlüssel: leer = alle Rechte des Benutzers, «metrics» = nur die Kennzahlen
    ("user", "app_version", "TEXT"),  # zuletzt benutzte Version der ABW-App
    ("user", "app_seen", "TEXT"),  # Tag (UTC), an dem die App zuletzt den Server erreicht hat
    ("listen_session", "app_version", "TEXT"),  # Version der ABW-App, wenn die Sitzung aus ihr kommt
    ("push_sub", "lang", "TEXT"),
    ("push_sub", "date_order", "TEXT"),  # Datumsformat des Geräts beim Anmelden (dmy, mdy, ymd) für Daten in Push-Meldungen
    ("user", "date_format", "TEXT"),  # eigenes Datumsformat (auto, dmy, mdy, ymd); leer: Standard des Administrators
    ("user", "player_settings", "TEXT"),  # Player-Einstellungen des Kontos als JSON (Sprungweiten, Schlaf-Timer, Ausblenden); leer: noch nie gespeichert
    ("user", "time_format", "TEXT"),  # eigene Uhrzeit (auto, 24, 12); leer: Standard des Administrators  # Sprache der Oberfläche beim Anmelden; Push-Meldungen kommen in dieser Sprache
    ("book", "rel_path", "TEXT"),
    ("book", "audible_rating", "REAL"),  # Schnitt der Sterne bei Audible
    ("book", "audible_ratings", "INTEGER"),  # Anzahl Bewertungen bei Audible (0: keine; leer: noch nicht abgefragt)
    ("integrity", "gaps", "TEXT"),  # Lücken je Datei als JSON: Datei, Nummer, ungefähre Zeit im Buch, Kapitel
    ("book", "has_cover", "INTEGER"),  # Audiobookshelf hat ein Cover (1/0; leer: noch nicht abgeglichen)
    ("book", "has_desc", "INTEGER"),  # Audiobookshelf hat eine Beschreibung
    ("book", "gap_fill", "TEXT"),  # letzter Versuch «von Audible ergänzen» (Zeitpunkt oder «Fehler: …»)
    ("book", "rating_at", "TEXT"),  # Zeitpunkt der letzten Abfrage der Audible-Wertung (nur Einzelbücher)
    ("book", "audible_min", "INTEGER"),  # Laufzeit laut Audible; runtime_min ist bei Büchern im Bestand die Dauer aus Audiobookshelf
    ("user", "follow_on_add", "INTEGER NOT NULL DEFAULT 1"),  # beim Hinzufügen im Entdecken der Serie folgen
    ("user", "goals_show", "INTEGER NOT NULL DEFAULT 0"),  # Tagespensum auf «Hören» zeigen (standardmässig aus)
    ("edition", "pref_narr", "TEXT"),  # bevorzugter Sprecher für fehlende Bände, leer = Mehrheit im Bestand (editions.py)
    ("edition", "drama", "INTEGER"),  # Serie ist bei Audible überwiegend Hörspiel (Die drei ???, TKKG)
    ("download", "checks", "TEXT"),
    ("download", "verified_at", "TEXT"),
    ("download", "imported_to", "TEXT"),
    ("book", "num_chapters", "INTEGER"),
    ("download", "bundle", "TEXT"),  # Sammelband: "[14, 16]" = enthält die Bände 14 bis 16
    ("download", "parent_id", "INTEGER"),
    ("download", "origin", "TEXT"),  # Handimport: Quellordner (oder -datei), aus dem kopiert wurde
    ("ebook_job", "origin", "TEXT"),  # Handimport: Quelle des E-Books, damit sie nicht erneut angeboten wird
    ("ebook_job", "origin_sig", "TEXT"),
    ("download", "origin_sig", "TEXT"),  # Handimport: Anzahl und Grösse der Dateien beim Kopieren («12:345678»)
    ("download", "misfit", "INTEGER"),  # 1 = aus Sammelband nach Titel herausgelöst, Laufzeit passt nicht: nur von Hand ablegen
    ("download", "replaces", "INTEGER"),  # 1 = Band liegt schon im Bestand; nur nach Vergleich und von Hand ersetzen  # Teil eines aufgeteilten Sammelbands
    ("series", "auto", "INTEGER"),
    ("book", "epub", "INTEGER"),
    ("book", "no_ebook", "TEXT"),  # Zeitpunkt, zu dem «kein E-Book vorhanden» gesetzt wurde (z. B. Naturgeräusche): zählt nicht als fehlend, wird nicht gesucht
    ("book", "publisher", "TEXT"),  # Verlag laut Audible, abgefragt für Hörbücher ohne E-Book (originals.py); leer = gefragt, unbekannt
    ("ebook_job", "source", "TEXT"),  # usenet oder torrent (EBookBay, Internet Archive)
    ("ebook_job", "manual", "INTEGER"),  # 1 = Treffer von Hand gewählt
    ("session", "user_id", "INTEGER"),
    ("book", "wanted", "TEXT"),  # Zeitpunkt, zu dem das Buch von Hand hinzugefügt wurde: wird gesucht (mit Vorrang), auch ohne überwachte Serie
    ("book", "wanted_by", "INTEGER"),
    ("book", "pre_path", "TEXT"),  # Ordner eines noch fehlenden Bandes, in dem schon das E-Book liegt (relativ zur Bibliothek)
    ("series", "prio", "TEXT"),  # Zeitpunkt des Hinzufügens: fehlende Bände dieser Serie sucht die Automatik zuerst
    ("watchlist", "user_id", "INTEGER"),
    ("watchlist", "state", "TEXT"),  # NULL/pending = noch nicht in die Bibliothek aufgenommen, done, error
    ("watchlist", "message", "TEXT"),
    ("watchlist", "series_id", "INTEGER"),
    ("watchlist", "book_id", "INTEGER"),
    ("user", "abs_user_id", "TEXT"),  # verknüpftes Konto in Audiobookshelf: Anmeldung mit dessen Passwort, eigener Hörfortschritt
    ("user", "abs_name", "TEXT"),  # Benutzername in Audiobookshelf (wird beim Abgleich nachgeführt)
    ("user", "abs_active", "INTEGER"),
    ("user", "abs_session", "TEXT"),  # verschlüsselter Erneuerungsschlüssel der Audiobookshelf-Sitzung (nur zum Setzen des Hörstands)
    ("user", "abs_session_at", "TEXT"),  # 0 = Konto in Audiobookshelf gesperrt oder gelöscht
    ("book", "abs_match", "TEXT"),  # von ABW abgelegt und in Audiobookshelf mit Audible gematcht: Zeitpunkt, «Fehler: …» oder «offen: {Serien, ASIN}» während des Matches
    ("ebook_job", "seq_ok", "INTEGER"),  # 1 = der Treffer nannte die richtige Bandnummer  # 1 = im Buchordner liegt ein EPUB  # NULL/1 = Automatik folgt dem Hauptschalter, 0 = für diese Serie aus
    ("edition", "kind", "TEXT"),
    ("series", "ended", "TEXT"),
    ("book", "embedded", "TEXT"),  # Metadaten in die Dateitags: «gesendet n Zeit», «eingelesen n Zeit», «ok Zeit» oder «Fehler: …»  # Zeitpunkt: Serie vom Autor beendet; Audible wird dann nur noch selten geprüft
    ("edition", "variant", "TEXT"),  # zusätzliche Fassung derselben Sprache («Rob Inglis», «BBC-Hörspiel»); NULL = Hauptfassung
    ("edition", "narr", "TEXT"),  # Sprecher, an den die Fassung gebunden ist
    ("edition", "base_id", "INTEGER"),  # Sprecher-Fassung: Hauptfassung, aus deren Audiobookshelf-Serie die Bücher kommen
    ("download", "edition", "TEXT"),  # Handimport: gewählte Audible-Ausgabe (JSON), wenn eine andere Lesung das Buch im Bestand ersetzen soll
    ("download", "picked_by", "TEXT"),  # von einem KI-Assistenten über MCP gewählt: Name des API-Schlüssels
    ("edition", "vlock", "INTEGER"),  # 1 = Fassung von Hand getrennt, nicht wieder automatisch zuordnen  # ohne Audible-Serie: single = Einzelbücher, absent = nicht bei Audible, NULL = ungeprüft
    ("book", "library", "TEXT"),  # Bibliothek in Audiobookshelf, in der das Buch liegt; NULL = Hauptbibliothek der Sprache
    ("edition", "library", "TEXT"),  # Bibliothek der Fassung: neue Bände kommen dorthin; NULL = Hauptbibliothek der Sprache
    ("user", "abs_libs", "TEXT"),  # Bibliotheken, die das verknüpfte Konto in Audiobookshelf sieht (JSON-Liste); NULL = alle
    ("book", "src", "TEXT"),  # Band aus einem weiteren Katalog (abw/fallback.py): guild, audiosilo, hardcover; NULL = Audible oder Bestand
    ("book", "src_url", "TEXT"),  # Seite des Bandes in diesem Katalog
    ("book", "src_date", "TEXT"),  # Hardcover: Erscheinen des Buches (E-Book), wenn das Hörbuch noch keinen Termin hat
    ("edition", "fb_at", "TEXT"),  # letzte Abfrage der weiteren Kataloge
    ("book", "ignored", "TEXT"),  # Zeitpunkt, zu dem der Band von Hand ignoriert wurde: zählt nicht als fehlend, wird nicht gesucht
    ("book", "series_all", "TEXT"),  # alle Audible-Serien des Buches als JSON [[ASIN, Name, Nummer], …], auch Teilreihen einer Sammelreihe
    ("toread_pending", "list_id", "INTEGER"),  # gewünschte Liste; NULL = Standardliste
    ("notification", "cleared_at", "TEXT"),  # vom Benutzer gelöscht: bleibt bis zum Aufräumen, damit dieselbe Meldung nicht wiederkommt
]


# Dasselbe Hörbuch steht mehrfach in der Tabelle: gleiche ASIN (unter zwei Serien) oder ein doppelter Audible-Eintrag
# (andere ASIN, aber gleicher Titel, gleiche Sprache, Laufzeit bis 2 Minuten gleich, Sprecher nicht widersprüchlich).
# Zwei Nummern derselben Fassung mit verschiedenen Terminen sind zwei Bände, auch wenn alle Bände nur den Seriennamen als
# Titel tragen; ein doppelter Eintrag hat denselben Termin (1. Januar steht oft nur für das Jahr und beweist nichts).
# Nur für Bände, die nicht im Bestand liegen; Platzhalter wie ASIN «0» zählen nicht.
TWIN_VIEW = """
CREATE INDEX IF NOT EXISTS idx_book_title ON book(title COLLATE NOCASE);
DROP VIEW IF EXISTS book_twin;
CREATE VIEW book_twin AS
SELECT b.id AS id, o.id AS twin_id FROM book b JOIN book o ON b.owned=0 AND o.id<>b.id AND (
    (length(b.asin)=10 AND o.asin=b.asin)
 OR (o.title=b.title COLLATE NOCASE AND o.lang=b.lang AND b.runtime_min>0
     AND o.runtime_min BETWEEN b.runtime_min-2 AND b.runtime_min+2
     AND (COALESCE(b.narrator,'')='' OR COALESCE(o.narrator,'')='' OR o.narrator=b.narrator COLLATE NOCASE)
     AND NOT (b.edition_id IS NOT NULL AND o.edition_id=b.edition_id AND b.seq<>o.seq AND substr(b.release_date,1,10)<>substr(o.release_date,1,10)
              AND b.release_date NOT LIKE '%-01-01%' AND o.release_date NOT LIKE '%-01-01%') IS TRUE));
"""
# Bände, die als fehlend geführt sind, obwohl dasselbe Hörbuch schon im Bestand liegt
HAVE_TWIN = "SELECT t.id FROM book_twin t JOIN book o ON o.id=t.twin_id WHERE o.owned=1"
# Bände, deren Doppel gerade lädt oder auf Prüfung und Ablage wartet
BUSY_TWIN = ("SELECT t.id FROM book_twin t JOIN download d ON d.book_id=t.twin_id"
             " WHERE d.state IN ('queued','downloading','arrived','verified','review','imported')")
# Dasselbe als Bedingung für eine Abfrage mit «book b» (schneller als die ganze Liste)
B_HAS_TWIN = "EXISTS (SELECT 1 FROM book_twin t JOIN book o ON o.id=t.twin_id WHERE t.id=b.id AND o.owned=1)"
B_TWIN_BUSY = ("EXISTS (SELECT 1 FROM book_twin t JOIN download d ON d.book_id=t.twin_id WHERE t.id=b.id"
               " AND d.state IN ('queued','downloading','arrived','verified','review','imported'))")


def init() -> None:
    c = conn()
    c.executescript(SCHEMA)
    c.executescript(TWIN_VIEW)
    for r in c.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'list_rev_%'").fetchall():
        c.execute(f"DROP TRIGGER {r['name']}")  # vor den Migrationen weg, am Schluss neu mit den aktuellen Spalten
    for table, col, typ in MIGRATIONS:
        if col not in {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
    migrate_users(c)
    migrate_series_keys(c)
    migrate_folder_safe(c)
    from . import lists, news, voices
    lists.migrate(c)
    news.migrate(c)
    voices.migrate(c)
    watch_list(c)


# Woraus die Serienliste entsteht: Tabelle -> beachtete Spalten (None = alle). Was sie liest, muss hier stehen (prüft ein Test).
LIST_TABLES: dict[str, tuple[str, ...] | None] = {
    "series": None, "edition": None, "book": None, "rating": None, "user_progress": None, "author_alias": None, "setting": None,
    "download": ("book_id", "state"),  # nicht der Fortschritt, der sich beim Laden dauernd ändert
    "user": ("role", "abs_user_id", "abs_libs"),
}


def watch_list(c) -> None:
    """Zählt list_rev hoch, sobald sich etwas ändert, woraus die Serienliste entsteht. So bleibt die fertige Liste
    gültig, bis wirklich etwas anders ist; Schreibvorgänge ohne neuen Wert zählen nicht."""
    c.execute("CREATE TABLE IF NOT EXISTS list_rev(id INTEGER PRIMARY KEY CHECK(id=1), n INTEGER NOT NULL)")
    c.execute("INSERT OR IGNORE INTO list_rev VALUES(1, 0)")
    for table, cols in LIST_TABLES.items():
        cols = cols or [r["name"] for r in c.execute(f"PRAGMA table_info({table})")]
        changed = " OR ".join(f'OLD."{x}" IS NOT NEW."{x}"' for x in cols)
        for event, when in (("INSERT", ""), ("DELETE", ""), ("UPDATE", f"WHEN {changed}")):
            c.execute(f"CREATE TRIGGER list_rev_{table}_{event.lower()} AFTER {event} ON {table} {when}"
                      " BEGIN UPDATE list_rev SET n=n+1; END")


def list_rev() -> int:
    return conn().execute("SELECT n FROM list_rev").fetchone()[0]


def migrate_folder_safe(c) -> None:
    """Seit 0.15.36 ersetzt ABW «:» in Ordnernamen (Einstellung FOLDER_SAFE, Grundwert an). Installationen von vorher
    behalten «:», sonst schlüge die Ordnerprüfung auf einen Schlag viele Umbenennungen vor. Läuft einmal."""
    if c.execute("SELECT 1 FROM setting WHERE key='mig:folder_safe'").fetchone():
        return
    old = c.execute("SELECT 1 FROM book WHERE rel_path IS NOT NULL LIMIT 1").fetchone()
    if old and not os.environ.get("ABW_FOLDER_SAFE"):
        c.execute("INSERT OR IGNORE INTO setting(key, value) VALUES('cfg:FOLDER_SAFE', '0')")
    c.execute("INSERT INTO setting(key, value) VALUES('mig:folder_safe', '1')")


def migrate_users(c) -> None:
    """Bis Etappe 4 gab es einen einzigen Benutzer in den Einstellungen. Er wird der erste Administrator (Nummer 1)
    und behält Passwort, Sitzungen, Goodreads-Regal und Wunschliste."""
    get = lambda k: (c.execute("SELECT value FROM setting WHERE key=?", (k,)).fetchone() or {"value": ""})["value"]
    if get("auth_hash") and not c.execute("SELECT 1 FROM user").fetchone():
        c.execute("INSERT INTO user(id, name, hash, role, goodreads_user, goodreads_shelf, created) VALUES(1,?,?,'admin',?,?,datetime('now'))",
                  (get("auth_user") or "admin", get("auth_hash"), get("goodreads_user"), get("goodreads_shelf") or "to-read"))
        c.execute("DELETE FROM setting WHERE key IN ('auth_hash','auth_user')")
    c.execute("UPDATE session SET user_id=1 WHERE user_id IS NULL")
    c.execute("UPDATE watchlist SET user_id=1 WHERE user_id IS NULL")
    c.execute("UPDATE wishlist_item SET source='gr1' WHERE source='goodreads'")
    # Schlüssel gelöschter Benutzer (vor 0.10.34 blieben sie stehen). Ohne Benutzerkonten gehören sie Benutzer 1 und bleiben.
    if c.execute("SELECT 1 FROM user").fetchone():
        c.execute("DELETE FROM user_token WHERE user_id NOT IN (SELECT id FROM user)")


DEFAULTS = {"auto_search": "0", "auto_import": "0", "auto_batch": "10", "auto_cleanup": "0", "auto_sab_history": "0", "auto_manual_import": "0", "auto_remove_originals": "0", "auto_convert": "0", "auto_chapters": "0", "notify": "0", "auto_ebook": "0", "auto_ebook_upcoming": "0", "auto_ebook_listening": "1", "notify_ebook": "0", "auto_author_series": "0", "auto_integrity": "0", "auto_embed": "0", "auto_upgrade": "0", "auto_asin": "0", "auto_libsplit": "1", "auto_abs_match": "1", "auto_paused": "0", "folders_resume": "", "upgrade_kbps": "40", "min_free_gb": "20", "trash_keep_days": "14", "auto_trash_purge": "0", "library_trash_keep_days": "14", "auto_library_trash_purge": "0", "mcp_write": "0", "mcp_pick": "0", "mcp_pick_daily": "5",
            "update_check": "1", "preflight_mode": "log", "rss_mode": "log", "auto_chapter_names": "0", "update_latest": "", "update_checked": "", "update_skipped": "",
            "setup_done": "0", "date_format": "auto", "time_format": "auto", "rec_mode": "admins", "auth_user": "", "auth_hash": "", "goodreads_user": "", "goodreads_shelf": "to-read",
            "player_settings": "", "placement_rules": "", "features_hint": "1", "auto_abs_lists": "1", "notify_lang": "de", "notify_date": "dmy",
            **{f"feature_{k}": "1" for k in ("authors", "listen", "discover", "ratings", "history", "stats", "users")}}  # Player ohne Passwort (keine Benutzerzeile); sonst in user.player_settings


# Zuschaltbare Funktionen. Bibliothek, Fehlend, Kalender, Meldungen und Verwaltung gehören immer dazu («Essential»).
FEATURES = ("authors", "listen", "discover", "ratings", "history", "stats", "users")


def features() -> dict[str, bool]:
    return {k: stored(f"feature_{k}") == "1" for k in FEATURES}


# Schalter, die «Alles pausieren» anhält. Meldungen laufen weiter; gespeichert bleibt der eigene Stand jedes Schalters.
PAUSABLE = {"auto_search", "auto_import", "auto_cleanup", "auto_convert", "auto_chapters", "auto_ebook", "auto_ebook_upcoming",
            "auto_ebook_listening", "auto_author_series", "auto_integrity", "auto_embed", "auto_upgrade", "auto_asin", "auto_trash_purge", "auto_library_trash_purge", "auto_chapter_names",
            "auto_libsplit", "auto_abs_match", "auto_abs_lists", "auto_sab_history", "auto_manual_import", "auto_remove_originals"}


def stored(key: str) -> str:
    """Gespeicherter Wert, ohne die Pause."""
    r = conn().execute("SELECT value FROM setting WHERE key=?", (key,)).fetchone()
    return r["value"] if r else DEFAULTS[key]


def setting(key: str) -> str:
    """Wert, nach dem sich die Aufgaben richten: in der Pause sind alle Schalter der Automatik aus."""
    value = stored(key)
    if value == "1" and key in PAUSABLE and stored("auto_paused") == "1":
        return "0"
    return value


def set_setting(key: str, value: str) -> None:
    if key not in DEFAULTS:
        raise KeyError(key)
    conn().execute("INSERT OR REPLACE INTO setting VALUES(?,?)", (key, value))


_EDITION = langs.edition_rx()  # «(German Edition)», «(édition française)»


@lru_cache(maxsize=32768)
def norm(text: str | None) -> str:
    """Vergleichsschlüssel: Kleinbuchstaben, ohne Akzente, Artikel und Sonderzeichen."""
    t = unicodedata.normalize("NFKD", (text or "").lower().replace("ß", "ss"))
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = _EDITION.sub(" ", t)
    t = re.sub(r"\b(the|a|an|der|die|das|series|saga|serie|reihe|trilogy|trilogie)\b", " ", t)
    return re.sub(r"[^a-z0-9]+", "", t)


def series_key(name: str | None) -> str:
    """Schlüssel für Seriennamen: wie norm(), aber Folgen von «?» und «!» zählen mit («Die drei ???» und «Die drei !!!»
    sind zwei Serien). Ohne Buchstaben und Ziffern der Name in Kleinbuchstaben."""
    return (norm(name) + "".join(re.findall(r"[?!]{2,}", name or ""))) or (name or "").lower()


def migrate_series_keys(c) -> None:
    """Bis 0.10.40 fielen «?» und «!» aus dem Serienschlüssel: Serien, die sich nur darin unterscheiden, landeten auf
    einer Karte. Schlüssel neu berechnen; der nächste Abgleich mit Audiobookshelf verteilt die Bücher wieder."""
    for t in ("series", "edition"):
        for r in c.execute(f"SELECT id, name, norm FROM {t} WHERE name LIKE '%??%' OR name LIKE '%!!%'").fetchall():
            old, new = norm(r["name"]) or r["name"].lower(), series_key(r["name"])
            if new != old and r["norm"].startswith(old) and not r["norm"].startswith(new):
                c.execute(f"UPDATE OR IGNORE {t} SET norm=? WHERE id=?", (new + r["norm"][len(old):], r["id"]))


def parse_seq(sequence: str | None) -> float | None:
    if not sequence:
        return None
    m = re.match(r"^\s*(\d+(?:[.,]\d+)?)\s*$", sequence)
    return float(m.group(1).replace(",", ".")) if m else None


_OMNIBUS_SEQ = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*[-&]\s*(\d+(?:[.,]\d+)?)\s*$")
# Sortierung in SQL: Einzelbände und Sammelbände nach ihrem ersten Band, ohne Nummer zuletzt. COALESCE ruft die
# Python-Funktion nur für Bücher ohne einzelne Bandnummer auf.
BOOK_POS_B = "COALESCE(b.seq, abw_order_seq(b.sequence))"
BOOK_ORDER_B = f"{BOOK_POS_B} IS NULL, {BOOK_POS_B}"
BOOK_ORDER = BOOK_ORDER_B.replace("b.", "")


def order_seq(sequence: str | None, seq: float | None = None, end: bool = False) -> float | None:
    """Sortierschlüssel: Einzelbände nach ihrer Nummer, Sammelbände («1-2») nach dem ersten Band, mit end nach dem letzten.
    Nur für die Reihenfolge; für die Zuordnung gilt parse_seq."""
    if seq is not None:
        return seq
    m = _OMNIBUS_SEQ.match(sequence or "")
    return float(m.group(2 if end else 1).replace(",", ".")) if m else None
