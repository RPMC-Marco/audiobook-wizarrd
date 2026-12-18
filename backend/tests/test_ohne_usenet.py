"""Automatik ohne Usenet, Kennzahlen und Kapitelregion (Hinweise aus einem Fork)."""
from datetime import date

from abw import chapters, config, db, mcp, metrics, plugins, search, torrent, upgrade, usenet


class _Source:
    key, name = "testquelle", "Testquelle"

    def __init__(self, ready, start):
        self.ready, self.start = ready, start

    def configured(self):
        return self.ready

    def can_start(self):
        return self.start


def _sources(monkeypatch, usenet_index=False, usenet_client=False, abb=False, plugin=None):
    monkeypatch.setattr(usenet, "configured", lambda: usenet_index)
    monkeypatch.setattr(usenet, "sab_configured", lambda: usenet_client)
    monkeypatch.setattr(torrent, "configured", lambda: abb)
    monkeypatch.setattr(plugins, "sources", lambda: [plugin] if plugin else [])


def test_can_start_braucht_quelle_und_client(monkeypatch):
    _sources(monkeypatch)
    assert not search.can_start()
    _sources(monkeypatch, usenet_client=True)  # Client ohne Indexer findet nichts
    assert not search.can_start()
    _sources(monkeypatch, usenet_index=True, usenet_client=True)
    assert search.can_start()
    _sources(monkeypatch, abb=True)
    assert search.can_start()
    _sources(monkeypatch, plugin=_Source(ready=False, start=True))
    assert not search.can_start()
    _sources(monkeypatch, plugin=_Source(ready=True, start=True))
    assert search.can_start()


def test_automatik_und_upgrade_ohne_usenet(monkeypatch):
    db.init()
    db.set_setting("auto_search", "1")
    db.set_setting("auto_upgrade", "1")
    _sources(monkeypatch)
    assert search.auto_run() == "Keine Download-Quelle ist eingerichtet"
    assert upgrade.run() == "Keine Download-Quelle ist eingerichtet"
    _sources(monkeypatch, abb=True)  # nur AudioBookBay: die Automatik läuft
    monkeypatch.setattr(search, "guided", lambda bid, early_stop=False: {"results": []})
    assert search.auto_run() != "Keine Download-Quelle ist eingerichtet"
    assert upgrade.run() != "Keine Download-Quelle ist eingerichtet"
    db.set_setting("auto_search", "0")
    db.set_setting("auto_upgrade", "0")


def test_fehlende_baende_ohne_ueberwachungsangabe():
    db.init()
    c = db.conn()
    before = metrics.collect()["missing_monitored"]
    sid = c.execute("INSERT INTO series(name, norm, added_at) VALUES('Kennzahl Serie','kennzahl serie','2026-01-01')").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm, monitored) VALUES(?,?,?,?,NULL)", (sid, "en", "Kennzahl", "kennzahlen")).lastrowid
    c.execute("INSERT INTO book(edition_id, lang, title, owned) VALUES(?,?,?,1)", (eid, "en", "Kennzahl 1"))
    c.execute("INSERT INTO book(edition_id, lang, title, owned, release_date) VALUES(?,?,?,0,'2020-01-01')", (eid, "en", "Kennzahl 2"))
    assert metrics.collect()["missing_monitored"] == before + 1
    c.execute("UPDATE edition SET monitored=0 WHERE id=?", (eid,))
    assert metrics.collect()["missing_monitored"] == before


def test_hoerzeit_im_mcp_nur_eigenes_konto():
    db.init()
    c = db.conn()
    today = date.today().isoformat()
    c.execute("DELETE FROM listen_session")
    for i, (who, secs) in enumerate((("abs-a", 3600), ("abs-b", 7200))):
        c.execute("INSERT INTO listen_session(id, abs_user_id, day, started, updated, seconds) VALUES(?,?,?,?,?,?)",
                  (f"hoer-{i}", who, today, today, today, secs))
    c.execute("INSERT OR REPLACE INTO user(id, name, hash, role, created, abs_user_id) VALUES(901,'hoer-mitglied','x','user','2026-01-01','abs-a')")
    c.execute("INSERT OR REPLACE INTO user(id, name, hash, role, created) VALUES(902,'hoer-ohne','x','user','2026-01-01')")
    stats = lambda uid, role: mcp.call("library_stats", {}, {"id": uid, "role": role}, lambda u: {}, lambda: [])
    assert metrics.collect()["listening_hours_week"] == 3.0
    # Fork: MCP hours stay on the authenticated linked account. Admins use listening_overview for the aggregate.
    assert stats(1, "admin")["listening_hours_week"] == 0
    assert stats(901, "user")["listening_hours_week"] == 1.0
    assert stats(902, "user")["listening_hours_week"] == 0
    admin_own = mcp.call("library_stats", {}, {"id": 1, "role": "admin", "abs_user_id": "abs-b"}, lambda u: {}, lambda: [])
    assert admin_own["listening_hours_week"] == 2.0
    c.execute("DELETE FROM user WHERE id IN (901, 902)")
    c.execute("DELETE FROM listen_session")


def test_kapitel_aus_dem_eingestellten_store(monkeypatch):
    seen = []

    class _R:
        status_code = 404

    monkeypatch.setattr(chapters.httpx, "get", lambda url, params, timeout: seen.append(params["region"]) or _R())
    monkeypatch.setattr(config, "AUDIBLE_REGION_EN", "ca", raising=False)
    assert chapters.fetch("B000000001", "en") is None
    monkeypatch.setattr(config, "AUDIBLE_REGION_EN", "", raising=False)
    chapters.fetch("B000000001", "en")
    assert seen == ["ca", "us"]
