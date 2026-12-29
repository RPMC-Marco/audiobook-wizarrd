"""Isolated migration from a 0.13-era schema: identifiers and listening data must survive."""
import sqlite3

from abw import config, db


LEGACY = """
CREATE TABLE series (id INTEGER PRIMARY KEY, name TEXT NOT NULL, norm TEXT NOT NULL, added_at TEXT);
CREATE TABLE edition (
    id INTEGER PRIMARY KEY, series_id INTEGER NOT NULL, lang TEXT NOT NULL, name TEXT NOT NULL, norm TEXT NOT NULL,
    audible_asin TEXT, monitored INTEGER, link_source TEXT NOT NULL DEFAULT 'abs', synced_at TEXT, sync_error TEXT
);
CREATE TABLE book (
    id INTEGER PRIMARY KEY, edition_id INTEGER, lang TEXT NOT NULL, asin TEXT, title TEXT NOT NULL, subtitle TEXT,
    author TEXT, narrator TEXT, sequence TEXT, seq REAL, release_date TEXT, runtime_min INTEGER, cover_url TEXT,
    abs_item_id TEXT UNIQUE, owned INTEGER NOT NULL DEFAULT 0, size INTEGER, num_files INTEGER, added_at TEXT,
    progress REAL, finished INTEGER NOT NULL DEFAULT 0, rel_path TEXT
);
CREATE TABLE user (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'user',
    goodreads_user TEXT NOT NULL DEFAULT '', goodreads_shelf TEXT NOT NULL DEFAULT 'to-read', created TEXT NOT NULL,
    abs_user_id TEXT, abs_name TEXT, abs_active INTEGER
);
CREATE TABLE user_token (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, kind TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE, token TEXT,
    name TEXT, hint TEXT, created TEXT NOT NULL, last_used TEXT
);
CREATE TABLE listen_session (
    id TEXT PRIMARY KEY, abs_user_id TEXT NOT NULL, username TEXT, item_id TEXT, lang TEXT, title TEXT, author TEXT,
    day TEXT NOT NULL, started TEXT NOT NULL, updated TEXT NOT NULL, seconds INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE download (
    id INTEGER PRIMARY KEY, book_id INTEGER NOT NULL, source TEXT NOT NULL, indexer TEXT, release_title TEXT NOT NULL,
    guid TEXT, size INTEGER, score INTEGER, reasons TEXT, marker TEXT NOT NULL UNIQUE, client_id TEXT, state TEXT NOT NULL,
    progress REAL, path TEXT, error TEXT, auto INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE TABLE setting (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def test_legacy_library_survives_upstream_migrations(tmp_path, monkeypatch):
    path = tmp_path / "legacy.db"
    raw = sqlite3.connect(path)
    raw.executescript(LEGACY)
    raw.execute("INSERT INTO series(id, name, norm) VALUES(11, 'Legacy Series', 'legacyseries')")
    raw.execute(
        "INSERT INTO edition(id, series_id, lang, name, norm, monitored) VALUES(21, 11, 'en', 'Legacy Series', 'legacyseries', NULL)"
    )
    raw.execute(
        "INSERT INTO book(id, edition_id, lang, asin, title, owned, rel_path) VALUES(31, 21, 'en', 'B0LEGACY01', 'Legacy Book', 1, 'Series/Legacy Book')"
    )
    raw.execute(
        "INSERT INTO user(id, name, hash, role, created, abs_user_id, abs_name, abs_active)"
        " VALUES(7, 'marco', 'salt$hash', 'admin', '2026-01-01', 'abs-7', 'Marco', 1)"
    )
    raw.execute(
        "INSERT INTO user_token(id, user_id, kind, token_hash, name, created)"
        " VALUES(3, 7, 'api', 'abc123hash', 'assistant', '2026-01-02')"
    )
    raw.execute(
        "INSERT INTO listen_session(id, abs_user_id, day, started, updated, seconds)"
        " VALUES('sess-7', 'abs-7', '2026-12-01', '2026-12-01T00:00:00+00:00', '2026-12-01T01:00:00+00:00', 3600)"
    )
    raw.execute(
        "INSERT INTO download(id, book_id, source, release_title, guid, marker, state, auto, created, updated)"
        " VALUES(9, 31, 'rdinventory', 'Legacy Book', 'rd:tid', 'abw-legacy', 'imported', 0, '2026', '2026')"
    )
    raw.execute("INSERT INTO setting(key, value) VALUES('auto_search', '0')")
    raw.commit()
    raw.close()

    previous = getattr(db._local, "c", None)
    monkeypatch.setattr(config, "DB_PATH", path)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    db._local.c = None
    try:
        db.init()
        c = db.conn()
        book = c.execute("SELECT id, title, asin, rel_path, owned FROM book WHERE id=31").fetchone()
        assert book["title"] == "Legacy Book" and book["asin"] == "B0LEGACY01"
        assert book["rel_path"] == "Series/Legacy Book" and book["owned"] == 1
        user = c.execute("SELECT id, name, role, abs_user_id FROM user WHERE id=7").fetchone()
        assert user["name"] == "marco" and user["role"] == "admin" and user["abs_user_id"] == "abs-7"
        token = c.execute("SELECT id, user_id, token_hash, scope FROM user_token WHERE id=3").fetchone()
        assert token["user_id"] == 7 and token["token_hash"] == "abc123hash" and token["scope"] is None
        hours = c.execute("SELECT seconds FROM listen_session WHERE id='sess-7'").fetchone()
        assert hours["seconds"] == 3600
        dl = c.execute("SELECT source, state FROM download WHERE id=9").fetchone()
        assert dl["source"] == "rdinventory" and dl["state"] == "imported"
        cols = {r["name"] for r in c.execute("PRAGMA table_info(user)")}
        assert {"app_version", "abs_libs", "player_settings"} <= cols
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"shelf", "listen_goal", "book_report", "preflight_log"} <= tables
        assert {"playlist", "playlist_item", "playlist_abs", "narrator_rating", "volume_pick"} <= tables
        book_cols = {r["name"] for r in c.execute("PRAGMA table_info(book)")}
        dl_cols = {r["name"] for r in c.execute("PRAGMA table_info(download)")}
        assert "publisher" in book_cols  # 0.36.2+
        assert "edition" in dl_cols  # 0.38.0 alternate narration on manual import
        assert c.execute("SELECT value FROM setting WHERE key='auto_search'").fetchone()["value"] == "0"
        assert db.stored("auto_libsplit") == "1"  # upstream default when the key is absent
        assert db.stored("auto_abs_lists") == "1"  # new in 0.34.1; live instance must keep this off
        assert db.stored("auto_library_trash_purge") == "0"  # 0.36.2; live instance must stay off
        assert db.stored("library_trash_keep_days") == "14"
    finally:
        try:
            db.conn().close()
        except Exception:
            pass
        db._local.c = previous
