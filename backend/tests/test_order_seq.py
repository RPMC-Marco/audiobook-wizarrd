"""Sortierung von Einzelbänden und Sammelbänden in Serien."""
from abw import api, db


def _edition_books(c, eid):
    return [b["sequence"] for b in c.execute(
        f"SELECT sequence FROM book WHERE edition_id=? ORDER BY {db.BOOK_ORDER}, title", (eid,))]


def _series_book_sequences(sid, user_id=1):
    s = api.public(api.load(user_id)[sid], True, user_id)
    return [b["sequence"] for e in s["editions"] for b in e["books"]]


def test_order_seq_helpers():
    assert db.parse_seq("1-2") is None
    assert db.order_seq("1-2", None) == 1.0
    assert db.order_seq("13-14", None) == 13.0
    assert db.order_seq("3", 3.0) == 3.0
    assert db.order_seq("0.5", 0.5) == 0.5
    assert db.order_seq("", None) is None
    assert db.order_seq("Prolog", None) is None


def test_nova_terra_mixed_volumes():
    """Einzelbände und «1-2» am Anfang, nicht am Ende."""
    db.init()
    c = db.conn()
    sid = c.execute("INSERT INTO series(name, norm) VALUES(?,?)", ("Nova Terra", "novaterra-order")).lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,?,?,?)",
                    (sid, "en", "Nova Terra", "novaterra-order-e")).lastrowid
    rows = [
        ("3", 3.0, 0), ("4", 4.0, 0), ("5", 5.0, 0), ("6", 6.0, 0), ("7", 7.0, 0),
        ("8", 8.0, 0), ("9", 9.0, 0), ("10", 10.0, 0), ("1-2", None, 1),
    ]
    for seq, n, owned in rows:
        c.execute("INSERT INTO book(edition_id, lang, title, sequence, seq, owned) VALUES(?,?,?,?,?,?)",
                  (eid, "en", f"Vol {seq}", seq, n, owned))
    assert _edition_books(c, eid) == ["1-2", "3", "4", "5", "6", "7", "8", "9", "10"]
    assert _series_book_sequences(sid) == ["1-2", "3", "4", "5", "6", "7", "8", "9", "10"]


def test_legend_arch_magus_omnibus_and_single():
    db.init()
    c = db.conn()
    sid = c.execute("INSERT INTO series(name, norm) VALUES(?,?)", ("Legend Arch", "legendarch-order")).lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,?,?,?)",
                    (sid, "en", "Legend of the Arch Magus", "legendarch-order-e")).lastrowid
    rows = [
        ("15", 15.0, 1), ("1-2", None, 1), ("3-4", None, 1), ("5-6", None, 0),
        ("7-8", None, 0), ("9-10", None, 0), ("11-12", None, 0), ("13-14", None, 0),
    ]
    for seq, n, owned in rows:
        c.execute("INSERT INTO book(edition_id, lang, title, sequence, seq, owned) VALUES(?,?,?,?,?,?)",
                  (eid, "en", f"Vol {seq}", seq, n, owned))
    want = ["1-2", "3-4", "5-6", "7-8", "9-10", "11-12", "13-14", "15"]
    assert _edition_books(c, eid) == want
    assert _series_book_sequences(sid) == want


def test_decimal_and_unnumbered():
    db.init()
    c = db.conn()
    sid = c.execute("INSERT INTO series(name, norm) VALUES(?,?)", ("Decimals", "decimals-order")).lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,?,?,?)",
                    (sid, "en", "Decimals", "decimals-order-e")).lastrowid
    for title, seq, n in [("One", "1", 1.0), ("Half", "0.5", 0.5), ("Two", "2", 2.0), ("Extra", "", None), ("Bonus", "Bonus", None)]:
        c.execute("INSERT INTO book(edition_id, lang, title, sequence, seq, owned) VALUES(?,?,?,?,?,1)",
                  (eid, "en", title, seq or None, n))
    assert _edition_books(c, eid)[:3] == ["0.5", "1", "2"]
    tail = _edition_books(c, eid)[3:]
    assert tail[0] == "Bonus" and tail[1] is None  # ohne Bandnummer, nach Titel


def test_nach_dem_sammelband_kommt_der_naechste_neue_band():
    """Nach «1-2» folgt Band 3, nicht der einzelne Band 2; nach Band 2 folgt «3-4»."""
    from abw import player
    db.init()
    c = db.conn()
    sid = c.execute("INSERT INTO series(name, norm) VALUES(?,?)", ("Queue", "queue-order")).lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,?,?,?)", (sid, "en", "Queue", "queue-order-e")).lastrowid
    ids = {}
    for seq, n in [("1", 1.0), ("2", 2.0), ("1-2", None), ("3-4", None), ("5", 5.0), ("All", None)]:
        ids[seq] = c.execute("INSERT INTO book(edition_id, lang, title, sequence, seq, owned, abs_item_id) VALUES(?,?,?,?,?,1,?)",
                             (eid, "en", f"Vol {seq}", seq, n, f"queue-{seq}")).lastrowid

    def after(seq):
        return [x["book"]["sequence"] for x in player.queue(1, ids[seq]) if x["key"].startswith("b") and not x.get("next_series")]
    assert after("1-2") == ["3-4", "5"]
    assert after("2") == ["3-4", "5"]
    assert after("3-4") == ["5"]
