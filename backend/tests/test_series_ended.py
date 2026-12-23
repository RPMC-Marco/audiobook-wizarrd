"""Serie vom Autor beendet: seltener bei Audible prüfen, Flag «ended», Markierung fällt bei neuem Band weg."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from abw import api, audible, db


def child(asin, seq, date="2024-01-01"):
    return {"asin": asin, "sequence": seq, "title": f"Band {seq}", "subtitle": None, "author": "Autorin A", "narrator": "N",
            "release_date": date, "runtime_min": 500, "cover_url": None, "language": "english", "content_type": "Product", "format_type": "unabridged"}


def setup():
    db.init()
    c = db.conn()
    for t in ("book", "edition", "series", "follow", "notification"):
        c.execute(f"DELETE FROM {t}")
    sid = c.execute("INSERT INTO series(name, norm) VALUES('Zyklus E','zykluse')").lastrowid
    old = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm, audible_asin, monitored, synced_at) VALUES(?,?,?,?,?,1,?)",
                    (sid, "en", "Zyklus E", "zykluse", "SER", old)).lastrowid
    c.execute("INSERT INTO book(edition_id, lang, asin, title, sequence, seq, owned, abs_item_id, author) VALUES(?,?,?,?,?,?,1,'x','Autorin A')",
              (eid, "en", "A1", "Band 1", "1", 1.0))
    return c, sid, eid


def test_beendet_flag_und_schalter():
    c, sid, eid = setup()
    client = TestClient(api.app)
    assert "ended" not in api.load()[sid]["flags"]
    assert client.post(f"/api/series/{sid}/ended", json={"ended": True}).status_code == 200
    s = api.load()[sid]
    assert s["ended"] and s["flags"][0] == "ended" and "complete" in s["flags"]
    assert client.post("/api/series/999999/ended", json={"ended": True}).status_code == 404
    client.post(f"/api/series/{sid}/ended", json={"ended": False})
    assert not api.load()[sid]["ended"]


def test_beendete_serie_seltener_geprueft(monkeypatch):
    c, sid, eid = setup()
    seen = []
    monkeypatch.setattr(audible, "sync_edition", lambda e: seen.append(e) or "ok")
    audible.sync_series()
    assert seen == [eid]  # zehn Tage alt: fällig
    seen.clear()
    c.execute("UPDATE series SET ended='2026-01-01' WHERE id=?", (sid,))
    audible.sync_series()
    assert seen == []  # beendet: erst nach 30 Tagen
    c.execute("UPDATE edition SET synced_at=? WHERE id=?", ((datetime.now(timezone.utc) - timedelta(days=31)).isoformat(), eid))
    audible.sync_series()
    assert seen == [eid]


def test_neuer_band_hebt_beendet_auf():
    c, sid, eid = setup()
    c.execute("UPDATE series SET ended='2026-01-01' WHERE id=?", (sid,))
    ed = c.execute("SELECT * FROM edition WHERE id=?", (eid,)).fetchone()
    audible._merge(c, ed, "SER", [child("A1", "1")])
    assert c.execute("SELECT ended FROM series WHERE id=?", (sid,)).fetchone()[0] == "2026-01-01"
    audible._merge(c, ed, "SER", [child("A1", "1"), child("A2", "2", "2200-01-01")])
    assert c.execute("SELECT ended FROM series WHERE id=?", (sid,)).fetchone()[0] is None


def test_abgleich_stand_fuer_die_serienliste(monkeypatch):
    c, sid, eid = setup()
    monkeypatch.setattr(audible, "sync_edition", lambda e: "ok")
    audible.sync_series()
    assert audible.SYNC == {"done": 1, "total": 1}
    assert api.USER_READ.match("/api/series/sync")  # auch für Benutzer ohne Adminrechte
    st = TestClient(api.app).get("/api/series/sync").json()
    assert not st["running"] and st["done"] == 0 and st["total"] == 0  # Zähler nur während eines Laufs
    assert set(st) == {"running", "queued", "next", "done", "total"}


def test_einzelne_serie_gleich_wie_aus_allen():
    """Die Serienseite lädt nur ihre Serie; das Ergebnis muss dasselbe sein wie aus der vollen Liste."""
    c = db.conn()
    sids = []
    for name in ("Allein Eins", "Allein Zwei"):
        sid = c.execute("INSERT INTO series(name, norm) VALUES(?,?)", (name, db.norm(name))).lastrowid
        eid = c.execute("INSERT INTO edition(series_id, lang, name, norm, audible_asin) VALUES(?,'de',?,?,?)", (sid, name, db.norm(name), f"A{sid}")).lastrowid
        for n, owned in ((1, 1), (2, 0)):
            c.execute("INSERT INTO book(edition_id, lang, title, sequence, seq, owned, release_date) VALUES(?,'de',?,?,?,?,'2020-01-01')", (eid, f"{name} {n}", str(n), n, owned))
        sids.append(sid)
    alle = api.load(1)
    for sid in sids:
        eine = api.load(1, sid)
        assert list(eine) == [sid]
        assert api.public(eine[sid], True, 1) == api.public(alle[sid], True, 1)
    assert api.load(1, 999999) == {}
