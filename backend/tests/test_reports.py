"""Problem an einem Buch melden: Mitglied meldet, Administrator erledigt oder verwirft, Ersetzen schliesst die Meldung."""
import pytest
from fastapi.testclient import TestClient

from abw import api, db, reports


def _setup():
    db.init()
    c = db.conn()
    c.execute("DELETE FROM book_report")
    c.execute("DELETE FROM notification WHERE kind='report'")
    admin = c.execute("SELECT id FROM user WHERE name='rp-admin'").fetchone()
    admin = admin[0] if admin else c.execute("INSERT INTO user(name, hash, role, created) VALUES('rp-admin', 'x', 'admin', 'x')").lastrowid
    member = c.execute("SELECT id FROM user WHERE name='rp-mitglied'").fetchone()
    member = member[0] if member else c.execute("INSERT INTO user(name, hash, role, created) VALUES('rp-mitglied', 'x', 'user', 'x')").lastrowid
    c.execute("DELETE FROM book WHERE abs_item_id='rp-item'")
    bid = c.execute("INSERT INTO book(lang, title, owned, abs_item_id) VALUES('de', 'Meldebuch', 1, 'rp-item')").lastrowid
    return c, admin, member, bid


def test_melden_erledigen_und_benachrichtigen():
    c, admin, member, bid = _setup()
    reports.create(member, bid, "audio", "bei 2 h Stille", 7200)
    # Neue Meldung ersetzt die eigene offene
    rid2 = reports.create(member, bid, "chapters", "", 10)
    assert reports.count() == 1 and reports.mine(member, bid) == {**reports.mine(member, bid), "id": rid2, "reason": "chapters"}
    n = c.execute("SELECT title, body, link FROM notification WHERE user_id=? AND kind='report' ORDER BY id DESC", (admin,)).fetchone()
    assert n["title"] == "Problem gemeldet" and "Kapitel falsch" in n["body"] and "rp-mitglied" in n["body"]
    item = reports.listing()[0]
    assert item["reason_text"] == "Kapitel falsch" and item["user_name"] == "rp-mitglied" and item["cover"] == "/api/cover/rp-item"
    reports.resolve(rid2, "done", admin, "Kapitel neu gesetzt")
    assert reports.count() == 0 and reports.listing("closed")[0]["answer"] == "Kapitel neu gesetzt"
    m = c.execute("SELECT title, body FROM notification WHERE user_id=? AND kind='report'", (member,)).fetchone()
    assert m["title"] == "Gemeldetes Problem behoben" and m["body"].endswith("Kapitel neu gesetzt")


def test_ungueltige_meldungen():
    c, admin, member, bid = _setup()
    with pytest.raises(ValueError):
        reports.create(member, bid, "unsinn")
    with pytest.raises(ValueError):
        reports.create(member, bid, "other", "  ")
    with pytest.raises(LookupError):
        reports.create(member, 999999, "audio")
    with pytest.raises(ValueError):
        reports.resolve(reports.create(member, bid, "audio"), "offen", admin)


def test_ersetzen_schliesst_meldungen():
    c, admin, member, bid = _setup()
    reports.create(member, bid, "audio")
    assert reports.close_for_book(bid, "ersetzt") == 1 and reports.count() == 0


def test_schnittstelle():
    c, admin, member, bid = _setup()
    client = TestClient(api.app)
    from abw import auth
    client.cookies.set("abw_session", auth.open_session(admin))
    r = client.get(f"/api/books/{bid}/report").json()
    assert r["report"] is None and r["reasons"][0]["key"] == "audio"
    assert client.post(f"/api/books/{bid}/report", json={"reason": "meta", "note": "Cover falsch", "position": 12.5}).status_code == 200
    data = client.get("/api/reports").json()
    assert data["count"] == 1 and data["items"][0]["position"] == 12.5
    rid = data["items"][0]["id"]
    assert client.post(f"/api/reports/{rid}", json={"state": "rejected"}).json()["count"] == 0
    assert client.post(f"/api/books/{bid}/report", json={"reason": "x"}).status_code == 400
    # Mitglieder dürfen melden, aber die Liste nicht sehen
    assert api.USER_WRITE.match(f"/api/books/{bid}/report") and api.USER_READ.match(f"/api/books/{bid}/report")
    assert not api.USER_READ.match("/api/reports") and not api.USER_WRITE.match(f"/api/reports/{rid}")
