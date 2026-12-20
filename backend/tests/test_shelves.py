"""Eigene Regale nach Regeln auf «Hören»."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from abw import api, db, shelves


@pytest.fixture
def c():
    db.init()
    c = db.conn()
    for t in ("book", "edition", "series", "user_progress", "shelf", "user"):
        c.execute(f"DELETE FROM {t}")
    c.execute("INSERT INTO user(id, name, hash, created) VALUES(1,'max','x','2026')")
    yield c
    c.execute("DELETE FROM user")  # sonst verlangen spätere Tests eine Anmeldung


def _ago(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def test_regeln_alle_und_eine(c):
    add = lambda **kw: c.execute(f"INSERT INTO book({', '.join(kw)}) VALUES({', '.join('?' * len(kw))})", tuple(kw.values())).lastrowid
    kurz = add(lang="de", title="Kurz", runtime_min=200, owned=1, abs_item_id="k", narrator="Andreas Fröhlich", added_at=_ago(1))
    lang_ = add(lang="de", title="Lang", runtime_min=900, owned=1, abs_item_id="l", added_at=_ago(5))
    alt = add(lang="en", title="Alt angefangen", runtime_min=300, owned=1, abs_item_id="a", added_at=_ago(9))
    c.execute("INSERT INTO user_progress(user_id, book_id, progress, updated) VALUES(1,?,0.3,?)", (alt, _ago(40)))
    books = shelves._books(1)
    rule = lambda f, op, v: {"field": f, "op": op, "value": v}
    unterwegs = [rule("runtime", "lt", 6), rule("state", "is", "unstarted"), rule("lang", "is", "de")]
    assert [b["id"] for b in shelves.apply(books, unterwegs, "all", "added")] == [kurz]
    assert [b["id"] for b in shelves.apply(books, [rule("state", "is", "started"), rule("heard_days", "gt", 30)], "all", "added")] == [alt]
    assert [b["id"] for b in shelves.apply(books, [rule("narrator", "has", "fröhlich")], "all", "added")] == [kurz]
    assert {b["id"] for b in shelves.apply(books, [rule("runtime", "gt", 10), rule("lang", "is", "en")], "any", "long")} == {lang_, alt}


def test_naechster_ungehoerter_band_einer_hoerspielserie(c):
    sid = c.execute("INSERT INTO series(name, norm) VALUES('Die drei ???','dd')").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm, drama) VALUES(?,?,?,?,1)", (sid, "de", "Die drei ???", "dd")).lastrowid
    ids = [c.execute("INSERT INTO book(edition_id, lang, title, seq, owned, abs_item_id) VALUES(?,?,?,?,1,?)", (eid, "de", f"F{i}", i, f"f{i}")).lastrowid
           for i in (1, 2, 3)]
    c.execute("INSERT INTO user_progress(user_id, book_id, progress, finished) VALUES(1,?,1,1)", (ids[0],))
    got = shelves.apply(shelves._books(1), [{"field": "drama", "op": "is", "value": True}, {"field": "next", "op": "is", "value": True}], "all", "title")
    assert [b["id"] for b in got] == [ids[1]]


def test_api_anlegen_pruefen_loeschen(c):
    c.execute("DELETE FROM user")  # ohne Benutzer ohne Anmeldung
    client = TestClient(api.app)
    assert client.post("/api/shelves", json={"name": "", "rules": []}).status_code == 400
    assert client.post("/api/shelves", json={"name": "X", "rules": [{"field": "foo", "op": "is", "value": 1}]}).status_code == 400
    c.execute("INSERT INTO book(lang, title, runtime_min, owned, abs_item_id) VALUES('de','Kurz',100,1,'k')")
    r = client.post("/api/shelves", json={"name": "Kurz für unterwegs", "rules": [{"field": "runtime", "op": "lt", "value": "6"}]}).json()
    assert r[0]["name"] == "Kurz für unterwegs" and r[0]["total"] == 1 and r[0]["books"][0]["title"] == "Kurz"
    assert client.post("/api/shelves/preview", json={"rules": [{"field": "runtime", "op": "gt", "value": 6}]}).json()["total"] == 0
    assert client.delete(f"/api/shelves/{r[0]['id']}").json() == []
