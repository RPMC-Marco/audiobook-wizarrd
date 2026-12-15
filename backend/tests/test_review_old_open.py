"""Ältere offene Downloads erscheinen unter «Entscheiden», auch wenn viele neuere erledigte folgen."""
import os

os.environ["ABW_NO_TASKS"] = "1"

from abw import api, db, search


def test_alte_offene_faelle_fallen_nicht_aus_der_liste(monkeypatch):
    db.init()
    c = db.conn()
    monkeypatch.setattr(search, "auto_overview", lambda: {"unsure": []})
    monkeypatch.setattr(api.libsplit, "overview", lambda: [])
    bid = c.execute("INSERT INTO book(lang, asin, title, owned) VALUES('en', 'B000000001', 'Alt', 0)").lastrowid
    ins = ("INSERT INTO download(book_id, source, release_title, marker, state, created, updated)"
           " VALUES(?, 'usenet', 'x', ?, ?, datetime('now'), datetime('now'))")
    old = c.execute(ins, (bid, "abw-alt", "review")).lastrowid
    moving = c.execute(ins, (bid, "abw-unterwegs", "downloading")).lastrowid
    for i in range(305):
        c.execute(ins, (bid, f"abw-{i}", "done"))
    try:
        r = api.review()
        assert old in {d["id"] for d in r["decide"]} and moving in {d["id"] for d in r["active"]}
        assert r["counts"]["decide"] == api.review_count()["decide"]
        assert len(search.downloads(10)) == 10
    finally:
        c.execute("DELETE FROM download WHERE book_id=?", (bid,))
        c.execute("DELETE FROM book WHERE id=?", (bid,))
