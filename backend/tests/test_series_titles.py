"""Serienliste: Suche nach einem Buchtitel findet die Serie, auch wenn sie anders heisst."""
from abw import api, db


def test_buchtitel_findet_serie():
    db.init()
    c = db.conn()
    sid = c.execute("INSERT INTO series(name, norm) VALUES('D.S.O. Cops','dsocops-titel')").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,?,?,?)", (sid, "de", "D.S.O. Cops", f"dsocops{sid}")).lastrowid
    c.execute("INSERT INTO book(edition_id, lang, title) VALUES(?,?,?)", (eid, "de", "Manhattan 2058"))
    assert sid in api.series_by_title("manhattan 20")["series"]
    assert api.series_by_title("ma")["series"] == []  # zu kurz
