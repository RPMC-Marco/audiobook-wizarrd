"""Meldungen auf Englisch, wenn die Oberfläche Englisch ist; Vorlagen mit eingesetzten Werten."""
import pytest

from abw import i18n


@pytest.fixture(autouse=True)
def _frischer_zwischenspeicher():
    """Tests tauschen die Übersetzungen aus; der Zwischenspeicher darf keine alten Ergebnisse liefern."""
    i18n._en.cache_clear()
    i18n._fr.cache_clear()
    yield
    i18n._en.cache_clear()
    i18n._fr.cache_clear()


def test_vorlagen_und_genaue_treffer(monkeypatch):
    import re
    monkeypatch.setitem(i18n._tables, "en", ({"Bitte anmelden.": "Please sign in."}, [
        (re.compile(r"^Audible ist gerade nicht erreichbar: (?P<p0>.+?)$", re.S), "Audible is not reachable right now: {0}")]))
    assert i18n.tr("Bitte anmelden.", "en") == "Please sign in."
    assert i18n.tr("Bitte anmelden.", "de") == "Bitte anmelden."
    assert i18n.tr("Audible ist gerade nicht erreichbar: Zeitüberschreitung", "en") == "Audible is not reachable right now: Zeitüberschreitung"
    assert i18n.tr("Unbekannt", "en") == "Unbekannt"
    assert i18n.pick("en-GB") == "en" and i18n.pick(None) == "de"


def test_fehler_der_schnittstelle_auf_englisch(monkeypatch):
    from fastapi.testclient import TestClient
    from abw import db
    from abw.api import app
    db.init()
    monkeypatch.setitem(i18n._tables, "en", ({"Unbekannter Dienst": "Unknown service"}, []))
    c = TestClient(app)
    assert c.post("/api/config/test", json={"service": "x"}, headers={"X-ABW-Lang": "en"}).json()["detail"] == "Unknown service"
    assert c.post("/api/config/test", json={"service": "x"}).json()["detail"] == "Unbekannter Dienst"


def test_meldungen_uebersetzt():
    from abw import i18n
    assert i18n.tr("Neuer Band angekündigt", "en") == "New volume announced"
    assert i18n.tr("The Expanse, Band 10: Leviathan Falls (erscheint am 01.02.2027)", "en") == "The Expanse, volume 10: Leviathan Falls (out on 01/02/2027)"
    assert i18n.tr("Dune, Band 2: Dune Messiah", "en") == "Dune, volume 2: Dune Messiah"
    assert i18n.tr("Alex empfiehlt dir «Red Rising»", "en") == "Alex recommends “Red Rising” to you"
    assert i18n.tr("Neue Serie von Brandon Sanderson", "en") == "New series by Brandon Sanderson"


def test_antworten_mit_meldungen_uebersetzt():
    from fastapi.testclient import TestClient
    from abw import api, i18n
    client = TestClient(api.app)
    de = client.get("/api/tasks").json()
    en = client.get("/api/tasks", headers={"X-ABW-Lang": "en"}).json()
    names = {t["key"]: t["name"] for t in en["tasks"]}
    assert names["verify"] == "Arrival check" and {t["key"]: t["name"] for t in de["tasks"]}["verify"] == "Ankunftsprüfung"
    tree = i18n.tr_tree({"checks": [{"name": "Laufzeit", "text": "Laufzeit passt nicht zu Audible (76 min statt 79 min)"}],
                         "title": "Laufzeit", "reasons": [{"text": "Titel passt", "points": 40}]}, "en")
    assert tree["checks"][0] == {"name": "Runtime", "text": "The duration does not match Audible’s (76 min instead of 79 min)"} or \
        tree["checks"][0]["name"] == "Runtime"
    assert tree["title"] == "Laufzeit"  # Titel bleiben unberührt
    assert tree["reasons"][0]["text"] == "Title matches"
    assert i18n.tr("Dune: Der Wüstenplanet", "en") == "Dune: Der Wüstenplanet"  # allgemeine Vorlagen greifen nicht


def test_alle_texte_haben_eine_englische_und_franzoesische_fassung(tmp_path):
    """Jeder gesammelte Text der Oberfläche und des Backends hat eine englische (GitHub #2) und eine französische Fassung."""
    import json
    import subprocess
    import sys
    from pathlib import Path
    repo = Path(__file__).resolve().parents[2]
    script = repo / "scripts/i18n/extract.py"
    if not script.is_file():
        pytest.skip("scripts/i18n fehlt (nur im Repo)")
    subprocess.run([sys.executable, str(script), str(repo), str(tmp_path)], check=True, capture_output=True)
    for keys, loc in (("ui-keys.json", "frontend/src/locales/en.json"), ("py-keys.json", "backend/abw/locales/en.json"),
                      ("ui-keys.json", "frontend/src/locales/fr.json"), ("py-keys.json", "backend/abw/locales/fr.json")):
        have = json.loads((repo / loc).read_text(encoding="utf-8"))
        missing = [k for k in json.loads((tmp_path / keys).read_text(encoding="utf-8")) if not have.get(k)]
        assert missing == [], f"{loc}: {missing[:10]}"


def test_stand_der_dienste_auf_englisch():
    """Verwaltung › Verbindungen: die Hinweise der Dienste sind übersetzt («E-Book-Torrents» stand auf Englisch noch deutsch)."""
    from fastapi.testclient import TestClient
    from abw import api
    client = TestClient(api.app)
    de = client.get("/api/settings").json()["sources"]
    en = client.get("/api/settings", headers={"X-ABW-Lang": "en"}).json()["sources"]
    assert "E-book torrents" in [s["name"] for s in en]
    assert [d["hint"] for d, e in zip(de, en) if d["hint"] == e["hint"]] == []


def test_aufgaben_auf_englisch():
    """Name und Beschreibung jeder Aufgabe sind übersetzt («Bibliothek komplett einlesen» fehlte)."""
    from abw import tasks
    untranslated = [text for name, desc, *_ in tasks.TASKS.values() for text in (name, desc) if i18n.tr(text, "en") == text]
    assert untranslated == []


def test_gruende_unter_zu_hoeren_auf_englisch():
    from abw import api
    assert api.TRANSLATE.match("/api/toread")
    assert i18n.tr("5,0 Sterne", "en") == "5.0 stars"
    assert i18n.tr("7 von 8 Bänden gehört", "en") == "7 of 8 volumes listened to"
    assert i18n.tr_tree({"why": ["4,5 Sterne", "7 von 8 Bänden gehört"]}, "en") == {"why": ["4.5 stars", "7 of 8 volumes listened to"]}


def test_push_in_der_sprache_des_geraets():
    from abw import push
    msgs = [{"title": "Neuer Band angekündigt", "body": "Dune, Band 2: Dune Messiah", "url": "/", "tag": "x"}]
    assert push._in_lang(msgs, "en")[0]["title"] == "New volume announced"
    assert push._in_lang(msgs, "de")[0]["title"] == "Neuer Band angekündigt"
    many = push._in_lang(msgs * (push.MAX_SINGLE + 1), "en")
    assert len(many) == 1 and many[0]["title"] == f"{push.MAX_SINGLE + 1} new notifications" and many[0]["body"].startswith("Dune, volume 2")


def test_datum_in_meldungen_im_gewaehlten_format():
    """Gespeicherte Meldungen schreiben TT.MM.JJJJ; angezeigt wird das gewählte Format (GitHub #2, Reddit)."""
    text = "Neuer Band erscheint am 01.02.2027"
    assert i18n.tr(text, "de", "dmy") == text
    assert i18n.tr(text, "de", "mdy") == "Neuer Band erscheint am 02/01/2027"
    assert i18n.tr(text, "de", "ymd") == "Neuer Band erscheint am 2027-02-01"
    assert i18n.redate(text, "en", "dmy") == "Neuer Band erscheint am 01/02/2027"
    assert i18n.redate("Version 31.13.2026", "en", "mdy") == "Version 31.13.2026"  # kein gültiges Datum
    tree = i18n.tr_tree({"message": text, "title": "Am 01.02.2027"}, "de", "ymd")
    assert tree == {"message": "Neuer Band erscheint am 2027-02-01", "title": "Am 01.02.2027"}  # Titel bleiben unberührt
    assert i18n.fmt_date("2027-02-01", "en", "mdy", year=False) == "2/1"


def test_datumsformat_admin_standard_und_eigene_wahl():
    from fastapi.testclient import TestClient
    from abw import api, db
    db.init()
    db.conn().execute("INSERT OR IGNORE INTO user(id, name, hash, role, created) VALUES(1, 'admin', 'x', 'admin', datetime('now'))")
    from abw import auth
    c = TestClient(api.app, cookies={auth.COOKIE: auth.open_session(1)})
    assert c.post("/api/display", json={"date_format": "mdy", "time_format": "12"}).status_code == 200
    st = c.get("/api/auth/state").json()
    assert (st["date_format"], st["time_format"]) == ("mdy", "12")
    r = c.post("/api/me/prefs", json={"date_format": "ymd"}).json()
    assert (r["date_format"], r["time_format"], r["own_date_format"]) == ("ymd", "12", "ymd")
    assert c.post("/api/me/prefs", json={"date_format": "dd.mm"}).status_code == 400
    r = c.post("/api/me/prefs", json={"date_format": ""}).json()  # zurück zum Standard
    assert r["date_format"] == "mdy" and r["own_date_format"] is None
    assert c.post("/api/display", json={"date_format": "auto", "time_format": "auto"}).status_code == 200


def test_push_mit_datumsformat_des_geraets():
    from abw import push
    msgs = [{"title": "Neuer Band angekündigt", "body": "Dune, Band 2: Dune Messiah (erscheint am 01.02.2027)", "url": "/", "tag": "x"}]
    assert push._in_lang(msgs, "en", "mdy")[0]["body"] == "Dune, volume 2: Dune Messiah (out on 02/01/2027)"


def test_oberflaeche_formatiert_daten_nur_ueber_dates_ts():
    """Jede Datums- und Uhrzeitausgabe läuft über frontend/src/dates.ts, sonst gilt das gewählte Format dort nicht."""
    import re
    from pathlib import Path
    src = Path(__file__).resolve().parents[2] / "frontend/src"
    if not src.is_dir():
        pytest.skip("frontend fehlt")
    pattern = re.compile(r"toLocaleDateString|toLocaleTimeString|Intl\.DateTimeFormat|toLocaleString\([^)]*\b(day|month|hour|weekday|year)\b")
    hits = [f"{f.relative_to(src)}:{i}" for f in src.rglob("*.ts*") if f.name != "dates.ts"
            for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if pattern.search(line)]
    assert hits == []


def test_serienliste_genres_und_tags_auf_englisch():
    """GitHub #7: Serienliste, Hinweis «keine Serie» sowie Genre- und Tag-Namen kommen auf Englisch an."""
    from abw import audible, i18n
    from abw.api import TRANSLATE
    assert all(TRANSLATE.match(p) for p in ("/api/singles", "/api/singles/x", "/api/library/tags"))
    assert i18n.tr("Terry Pratchett – Einzelbücher", "en") == "Terry Pratchett – standalone books"
    for text in audible.NO_SERIES.values():
        assert i18n.tr(text, "en") != text
    tree = i18n.tr_tree({"series": {"1": {"genres": ["Belletristik", "Fantasy"], "tags": ["Drachen", "LitRPG"]}},
                         "sync_error": audible.NO_SERIES["single"]}, "en")
    assert tree["series"]["1"] == {"genres": ["Literature & Fiction", "Fantasy"], "tags": ["Dragons", "LitRPG"]}
    assert tree["sync_error"].startswith("Audible does not list")


def test_sprache_aus_header_oder_browser():
    """X-ABW-Lang der Oberfläche zuerst, sonst Accept-Language des Browsers (unbekannte Sprache: Englisch), sonst Deutsch."""
    assert i18n.pick("fr") == "fr" and i18n.pick("fr-CA") == "fr" and i18n.pick("de-CH") == "de"
    assert i18n.pick("es-ES,es;q=0.9,fr;q=0.8") == "fr"
    assert i18n.pick("es") == "de" and i18n.pick("es", "en") == "en"
    assert i18n.pick_request({"x-abw-lang": "en", "accept-language": "fr-FR"}) == "en"
    assert i18n.pick_request({"accept-language": "fr-FR,fr;q=0.9,en;q=0.8"}) == "fr"
    assert i18n.pick_request({"accept-language": "es-ES"}) == "en"
    assert i18n.pick_request({}) == "de"


def test_fehler_ohne_sprach_header_in_der_sprache_des_browsers(monkeypatch):
    """Anfragen ausserhalb von api() (Anmeldestatus beim ersten Aufruf) schicken kein X-ABW-Lang."""
    from fastapi.testclient import TestClient
    from abw import db
    from abw.api import app
    db.init()
    db.conn().execute("INSERT OR IGNORE INTO user(id, name, hash, role, created) VALUES(1, 'admin', 'x', 'admin', datetime('now'))")
    monkeypatch.setitem(i18n._tables, "en", ({"Bitte anmelden.": "Please sign in."}, []))
    monkeypatch.setitem(i18n._tables, "fr", ({"Bitte anmelden.": "Veuillez vous connecter."}, []))
    c = TestClient(app)
    assert c.get("/api/series", headers={"Accept-Language": "fr-FR,fr;q=0.9"}).json()["detail"] == "Veuillez vous connecter."
    assert c.get("/api/series", headers={"Accept-Language": "en-US"}).json()["detail"] == "Please sign in."
    assert c.get("/api/series", headers={"X-ABW-Lang": "fr", "Accept-Language": "de"}).json()["detail"] == "Veuillez vous connecter."
    assert c.get("/api/series").json()["detail"] == "Bitte anmelden."


def test_franzoesisch_mit_englisch_als_rueckfall(monkeypatch):
    import re
    monkeypatch.setitem(i18n._tables, "en", ({"Bitte anmelden.": "Please sign in.", "Unbekannt": "Unknown"}, []))
    monkeypatch.setitem(i18n._tables, "fr", ({"Bitte anmelden.": "Veuillez vous connecter."},
                                             [(re.compile(r"^(?P<p0>.*?) Sterne$", re.S), "{0} étoiles")]))
    assert i18n.tr("Bitte anmelden.", "fr") == "Veuillez vous connecter."
    assert i18n.tr("Unbekannt", "fr") == "Unknown"  # fehlt auf Französisch: Englisch statt Deutsch
    assert i18n.tr("4,5 Sterne", "fr") == "4,5 étoiles"  # Dezimalkomma bleibt
    assert i18n.tr("Neuer Band erscheint am 01.02.2027", "fr", "dmy").endswith("01/02/2027")
    assert i18n.needed("fr", "dmy")


def test_aufgabenergebnisse_ganz_uebersetzt():
    assert i18n.tr("Bücher: EN 123, DE 456", "en") == "Books: EN 123, DE 456"
    assert i18n.tr("Hörfortschritt von 1 Konto gelesen, 12 Serien und Autoren neu markiert", "en") \
        == "Listening progress of 1 account read, 12 series and authors newly marked"
    assert i18n.tr("Hörfortschritt von 2 Konten gelesen, 12 Serien und Autoren neu markiert, 1 verknüpfte Konten in Audiobookshelf "
                   "gesperrt oder gelöscht", "en") \
        == "Listening progress of 2 accounts read, 12 series and authors newly marked, 1 linked accounts disabled or deleted in Audiobookshelf"
    assert i18n.tr("Der Weg der Könige (Einzelbuch)", "fr") == "Der Weg der Könige (livre isolé)"


def test_gleichzeitiges_laden_liefert_nie_halbe_tabellen(monkeypatch):
    """Mehrere Anfragen beim Start: keine darf gegen eine halb geladene Tabelle übersetzen (GitHub #14)."""
    import threading
    import time
    echt = i18n._read

    def langsam(file):
        time.sleep(0.05)
        return echt(file)
    monkeypatch.setattr(i18n, "_read", langsam)
    monkeypatch.setattr(i18n, "_tables", {})
    text = "Example Series, Band 8: Example Title (wird jetzt gesucht)"
    out: list[str] = []
    ts = [threading.Thread(target=lambda: out.append(i18n.tr(text, "en"))) for _ in range(8)]
    for th in ts:
        th.start()
    for th in ts:
        th.join()
    assert len(out) == 8 and all("Band" not in x and "gesucht" not in x for x in out), out


@pytest.mark.parametrize("de, en", [
    ("Prüfung bestanden. Die automatische Ablage ist ausgeschaltet.", "Check passed. Automatic importing is switched off."),
    ("Example Series, Band 8: Example Title (wird jetzt gesucht)", "Example Series, volume 8: Example Title (searching now)"),
    ("5 gematcht, 2 ohne Treffer, 3 warten auf den nächsten Lauf", "5 matched, 2 without a match, 3 waiting for the next run"),
    ("Vergleich mit dem Bestand nicht möglich: x.mp3 ist nicht lesbar", "Comparison with the library not possible: x.mp3 is not readable"),
])
def test_meldungen_aus_verschachtelten_bedingungen(de, en):
    """Texte aus «a if x else b if y else c» fehlten im Wörterbuch (GitHub #14)."""
    assert i18n.tr(de, "en") == en
    assert i18n.tr(de, "fr") not in (de, en)


def test_seriennamen_mit_band_bleiben():
    """«Band {0} {1}» meint eine Bandnummer, nicht Serien wie «Band of Brothers»."""
    assert i18n.tr("Band of Brothers", "en") == "Band of Brothers"
    assert i18n.tr("Band 3 zu kurz", "en") != "Band 3 zu kurz"


@pytest.mark.parametrize("de, en", [
    ("Usenet-Ziel", "Usenet destination"),
    ("gestartet", "started"),
    ("12 gematcht", "12 matched"),
    ("Durch Neustart abgebrochen", "Interrupted by a restart"),
    ("Aufteilen", "Split"),
    ("Titel anders", "Different title"),
    ("Laufzeit ±0%", "Runtime ±0%"),
    ("Kapitel 91%", "Chapters 91%"),
    ("Kopiert, wird geprüft (Tab «Prüfen»), danach mit dem Bestand verglichen",
     "Copied, being checked (Review tab), then compared with the library copy"),
    ("3 Bücher mit Goodreads-Genres, 1 nicht gefunden, 2 Fehler, 4 offen", "3 books with Goodreads genres, 1 not found, 2 errors, 4 left"),
])
def test_nachtraege_zu_github_14(de, en):
    """Speicherplatz, Fortschritt, Verlauf, ASIN-Abgleich und Handimport zeigten Deutsch (GitHub #14, Nachträge)."""
    assert i18n.tr(de, "en") == en
    assert i18n.tr(de, "fr") not in (de, en)


def test_asin_abgleich_wird_uebersetzt():
    """Die Gründe unter Werkzeuge > ASIN-Abgleich kommen über /api/asin und brauchen die Übersetzung der Antwort."""
    from abw import api
    assert api.TRANSLATE.match("/api/asin")
    tree = i18n.tr_tree({"best_why": ["Titel gleich", "Sprecher gleich", "Band gleich", "Laufzeit ±0%"]}, "en")
    assert tree["best_why"] == ["Same title", "Same narrator", "Same volume", "Runtime ±0%"]


def test_weekly_digest_body_in_device_language():
    """Die Wochen-Zusammenfassung reiht Meldungstitel aneinander; übersetzt wird jeder Titel einzeln (GitHub #33)."""
    from abw import push
    parts = [("Hörbuch erschienen", 3), ("Neuer Band angekündigt", 1)]
    msgs = [{"title": "Deine Woche: 4 Meldungen", "body": "Hörbuch erschienen (3), Neuer Band angekündigt", "url": "/", "tag": "abw-digest", "parts": parts}]
    out = push._in_lang(msgs, "en")[0]
    assert out["title"] == "Your week: 4 notifications"
    assert out["body"] == "Audiobook released (3), New volume announced"
    assert "parts" not in out
    assert push._in_lang(msgs, "de")[0]["body"] == "Hörbuch erschienen (3), Neuer Band angekündigt"


def test_zusammengesetzte_meldungen_ganz_uebersetzt():
    """Aus Teilen gebaute Meldungen (Goodreads-Abgleich, Laufzeit alter Downloads, Sammelband nach Titel) bleiben nicht halb deutsch."""
    assert i18n.tr("100 Bücher in den Goodreads-Regalen gelesen, 0 bei Audible gesucht, 0 in die Bibliothek aufgenommen", "en") \
        == "100 books read from the Goodreads shelves, 0 looked up on Audible, 0 added to the library"
    assert "Abweichung" not in i18n.tr("6 h 00 min, Audible nennt 7 h 46 min (-106 min). Abweichung über 60 Minuten: falsche Ausgabe oder unvollständig", "en")
    split = i18n.tr("Sammelband Band 1–41 aufgeteilt (nach Titel im Datei- oder Ordnernamen; nicht im Audible-Katalog der Serie, bleibt im Sammelband: Book 18)", "en")
    assert split.startswith("Omnibus volumes 1–41 split (by title in the file or folder name") and "Sammelband" not in split
    nested = i18n.tr("Sammelband Band 1–9 aufgeteilt (nach Titel im Datei- oder Ordnernamen; nicht im Audible-Katalog der Serie, bleibt im Sammelband: Book 8; "
                     "Laufzeit passt nicht zu Audible, einzeln unter «Entscheiden»: Band 2, 4); schon im Bestand, wird mit dem Bestand verglichen: Band 1, 3", "en")
    assert nested.startswith("Omnibus volumes 1–9 split (") and nested.endswith("compared with the library copy: volume 1, 3") and "Sammelband" not in nested


def test_gesperrter_indexer_in_der_gefuehrten_suche():
    """«ABB ist in Prowlarr bis … gesperrt» kam auf Englisch halb deutsch an (GitHub #44): der Sammler übersah Listen-Ausdrücke, und das Feld «errors» lief nicht durch die Übersetzung."""
    from abw import api
    assert api.TRANSLATE.match("/api/books/12/search/source/torrent")
    tree = i18n.tr_tree({"errors": ["ABB ist in Prowlarr bis 20.12. 15:56 gesperrt"]}, "en")
    assert tree["errors"] == ["ABB is blocked in Prowlarr until 20.12. 15:56"]
    assert i18n.tr("ABB ist in Prowlarr bis 15:56 gesperrt", "fr") == "ABB est bloqué dans Prowlarr jusqu’à 15:56"
    assert i18n.tr_tree({"errors": ["Suche «Dune»: ReadTimeout"]}, "en")["errors"] == ["Search “Dune”: ReadTimeout"]


def test_neue_antworten_werden_uebersetzt():
    """Meldungen der Wiedergabelisten, der Wunschliste und der E-Book-Suche gehen durch die Übersetzung."""
    from abw import api
    for path in ("/api/lists/3/suggest", "/api/watchlist", "/api/chapters/names/7", "/api/toread/discover"):
        assert api.TRANSLATE.match(path), path
    assert not api.TRANSLATE.match("/api/lists")  # nur selbst vergebene Namen
    text = "Vorgemerkt; kommt auf die Liste, sobald der Titel in der Bibliothek ist."
    for lang in ("en", "fr"):
        out = i18n.tr_tree({"message": text, "blocked": "Der Ordner des Hörbuchs ist nicht zu finden", "title": "Laufzeit"}, lang)
        assert out["message"] != text and "Ordner" not in out["blocked"] and out["title"] == "Laufzeit"
    assert i18n.tr_tree({"blocked": [{"id": 1, "why": "x"}]}, "en") == {"blocked": [{"id": 1, "why": "x"}]}


def test_prometheus_kennzahlen_ohne_angabe_auf_englisch(monkeypatch):
    """Prometheus schickt keine Sprache: die Beschreibungen (# HELP) sind dann englisch, andere Sprachen gibt es auf Wunsch."""
    from fastapi.testclient import TestClient
    from abw import api, auth, db, metrics
    db.init()
    db.conn().execute("INSERT OR IGNORE INTO user(id, name, hash, role, created) VALUES(1, 'admin', 'x', 'admin', datetime('now'))")
    db.conn().commit()
    m = metrics.collect() | {"next_release": {"title": "X", "release_date": "2027-02-01", "series": None}}
    monkeypatch.setattr(metrics, "collect", lambda *a: m)
    client = TestClient(api.app, headers={"X-Api-Key": auth.create_api_key(1, "prometheus", "metrics")})
    client.headers.pop("accept-language", None)  # falls der Testclient je eine Sprache mitschickt
    helps = lambda **kw: [x for x in client.get("/api/metrics", **kw).text.splitlines() if x.startswith("# HELP")]
    en, de = helps(), helps(params={"lang": "de"})
    assert "# HELP abw_books_owned Audiobooks in the library" in en
    assert "# HELP abw_next_release_timestamp Next release (Unix time)" in en
    assert "# HELP abw_books_owned Hörbücher im Bestand" in de
    assert len(en) == len(de) == 8 and not set(en) & set(de)  # keine Beschreibung bleibt deutsch
    assert "# HELP abw_upcoming Tomes annoncés" in helps(params={"lang": "fr"})
    assert helps(headers={"X-ABW-Lang": "de"}) == de
    assert helps(params={"lang": "xx"}) == en
