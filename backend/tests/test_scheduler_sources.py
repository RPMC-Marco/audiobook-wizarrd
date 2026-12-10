"""Geplante Suche und Qualitäts-Upgrade laufen mit jeder brauchbaren Quelle, nicht nur mit Usenet.

Brauchbar heisst: die Quelle kann suchen und ein Client kann den Treffer übernehmen. Ein Client ohne Indexer
reicht nicht, und ein ausgeschalteter Gesamtlauf sucht nicht die ganze Bibliothek.
"""
from abw import config, db, importer, library, plugins, search, torrent, upgrade, usenet


def _book(c, title="Half a King", wanted="2026-01-01"):
    return c.execute(
        "INSERT INTO book(lang, title, author, owned, wanted, release_date) VALUES('en',?,?,0,?,?)",
        (title, "Joe Abercrombie", wanted, "2020-01-01")).lastrowid


def _weak(c):
    sid = c.execute("INSERT INTO series(name, norm, added_at) VALUES('Schwach','schwach','2026-01-01')").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,?,?,?)",
                    (sid, "en", "Schwach", "schwachen")).lastrowid
    return c.execute(
        "INSERT INTO book(edition_id, lang, title, owned, size, runtime_min, rel_path) VALUES(?,?,?,1,?,?,?)",
        (eid, "en", "Schwach", 60 * 600 * 24_000 // 8, 600, "Schwach")).lastrowid


class _Plugin:
    def __init__(self, configured=True, ready=True):
        self._configured, self._ready = configured, ready

    def configured(self):
        return self._configured

    def can_start(self):
        return self._ready


def _sources(monkeypatch, *, indexers=False, client=False, torrent_ready=False, plugin=None):
    monkeypatch.setattr(usenet, "configured", lambda: indexers)
    monkeypatch.setattr(usenet, "sab_configured", lambda: client)
    monkeypatch.setattr(torrent, "configured", lambda: torrent_ready)
    monkeypatch.setattr(plugins, "sources", lambda: [plugin] if plugin else [])
    monkeypatch.setattr("abw.space.check", lambda: None)


def test_client_without_a_search_source_cannot_start(monkeypatch):
    """Real-Debrid oder SABnzbd allein starten keine Suche. Indexer und Client gehören zusammen."""
    monkeypatch.setattr(config, "TORRENT_CLIENT", "realdebrid")
    monkeypatch.setattr(config, "PROWLARR_URL", "http://prowlarr:9696")
    monkeypatch.setattr(config, "TORRENT_INDEXER_IDS", [])
    monkeypatch.setattr(config, "USENET_INDEXER_IDS", [])
    monkeypatch.setattr(config, "NEWZNAB_INDEXERS", "")
    monkeypatch.setattr(config, "SAB_URL", "http://sab:8080")
    monkeypatch.setattr(config, "secret", lambda name: {"PROWLARR_API_KEY": "p", "DEBRID_API_KEY": "d", "SABNZBD_API_KEY": "s"}.get(name, ""))
    assert torrent.client_ready() and usenet.sab_configured()
    assert not torrent.configured() and not usenet.configured()
    assert search.can_start() is False
    monkeypatch.setattr(config, "TORRENT_INDEXER_IDS", [4])
    assert torrent.configured() and search.can_start()
    monkeypatch.setattr(config, "TORRENT_INDEXER_IDS", [])
    monkeypatch.setattr(config, "USENET_INDEXER_IDS", [8])
    assert usenet.configured() and usenet.sab_configured() and search.can_start()


def test_plugin_client_without_the_source_does_not_count(monkeypatch):
    _sources(monkeypatch, plugin=_Plugin(configured=False, ready=True))
    assert search.can_start() is False
    _sources(monkeypatch, plugin=_Plugin(configured=True, ready=False))
    assert search.can_start() is False
    _sources(monkeypatch, plugin=_Plugin(configured=True, ready=True))
    assert search.can_start() is True


def _run(monkeypatch, **sources):
    db.init()
    c = db.conn()
    bid = _book(c)
    asked = []
    monkeypatch.setattr(search, "guided", lambda book_id, early_stop=False: asked.append(book_id) or {"results": [], "errors": [], "paused": []})
    _sources(monkeypatch, **sources)
    db.set_setting("auto_search", "1")
    text = search.auto_run()
    c.execute("DELETE FROM book WHERE id=?", (bid,))
    c.execute("DELETE FROM book_search WHERE book_id=?", (bid,))
    db.set_setting("auto_search", "0")
    return text, asked, bid


def test_torrent_only_scheduled_search(monkeypatch):
    text, asked, bid = _run(monkeypatch, torrent_ready=True)
    assert "SABnzbd" not in text and bid in asked


def test_plugin_only_scheduled_search(monkeypatch):
    text, asked, bid = _run(monkeypatch, plugin=_Plugin())
    assert "SABnzbd" not in text and bid in asked


def test_mixed_sources_scheduled_search(monkeypatch):
    text, asked, bid = _run(monkeypatch, indexers=True, client=True, torrent_ready=True)
    assert "SABnzbd" not in text and bid in asked


def test_nothing_configured_does_not_search(monkeypatch):
    text, asked, _ = _run(monkeypatch)
    assert text == "Keine Download-Quelle ist eingerichtet" and asked == []


def test_upgrade_follows_the_same_rule(monkeypatch):
    db.init()
    c = db.conn()
    bid = _weak(c)
    seen = []
    monkeypatch.setattr(upgrade, "search_one", lambda book_id, auto=True: seen.append(book_id) or {"result": "none", "text": ""})
    _sources(monkeypatch, torrent_ready=True)
    db.set_setting("auto_upgrade", "1")
    assert "SABnzbd" not in upgrade.run() and bid in seen
    _sources(monkeypatch)
    assert upgrade.run() == "Keine Download-Quelle ist eingerichtet"
    db.set_setting("auto_upgrade", "0")
    c.execute("DELETE FROM book WHERE id=?", (bid,))
    c.execute("DELETE FROM upgrade_search WHERE book_id=?", (bid,))


def test_global_switch_off_does_not_search_the_library(monkeypatch):
    db.init()
    c = db.conn()
    bid = _book(c)
    asked = []
    monkeypatch.setattr(search, "guided", lambda book_id, early_stop=False: asked.append(book_id) or {"results": [], "errors": [], "paused": []})
    _sources(monkeypatch, torrent_ready=True)
    db.set_setting("auto_search", "0")
    assert search.auto_run() == "Automatik ist ausgeschaltet" and asked == []
    calls = []
    monkeypatch.setattr(search, "start_book", lambda book_id: calls.append(("book", book_id)))
    monkeypatch.setattr(search, "start_auto", lambda series_id: calls.append(("series", series_id)))
    library.kick(None, bid)
    library.kick(9, None)
    assert calls == [("book", bid), ("series", 9)]
    c.execute("DELETE FROM book WHERE id=?", (bid,))


def test_manual_import_flag_is_independent_of_automatic_import(monkeypatch):
    monkeypatch.setattr(config, "IMPORT_ENABLED", False)
    monkeypatch.setattr(db, "setting", lambda key: "1" if key == "auto_import" else "0")
    try:
        importer.execute({"lang": "en", "title": "x"}, {"source": "audiobookbay", "marker": "abw-t"})
    except PermissionError as exc:
        assert "ABW_IMPORT_ENABLED" in str(exc)
    else:
        raise AssertionError("Ablage lief trotz gesperrtem Import")
    monkeypatch.setattr(config, "IMPORT_ENABLED", True)
    monkeypatch.setattr(db, "setting", lambda key: "0")
    assert search.auto_file() == 0
