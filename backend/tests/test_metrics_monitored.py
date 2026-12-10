"""Null monitoring follows the library page. An explicit zero stays excluded."""
from abw import db, metrics


def test_null_monitored_counts_and_explicit_zero_does_not():
    db.init()
    c = db.conn()
    before = metrics.collect()["missing_monitored"]
    sid = c.execute("INSERT INTO series(name, norm) VALUES('Metric Gap','metricgap')").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm, audible_asin) VALUES(?,?,?,?,?)",
                    (sid, "en", "Metric Gap", "metricgap", "B0METRIC01")).lastrowid
    owned = c.execute("INSERT INTO book(edition_id, lang, title, owned, release_date) VALUES(?,?,?,?,?)",
                      (eid, "en", "Owned", 1, "2020-01-01")).lastrowid
    missing = c.execute("INSERT INTO book(edition_id, lang, title, owned, release_date) VALUES(?,?,?,?,?)",
                        (eid, "en", "Missing", 0, "2020-01-01")).lastrowid
    try:
        assert metrics.collect()["missing_monitored"] == before + 1
        c.execute("UPDATE edition SET monitored=0 WHERE id=?", (eid,))
        assert metrics.collect()["missing_monitored"] == before
        c.execute("UPDATE edition SET monitored=1 WHERE id=?", (eid,))
        assert metrics.collect()["missing_monitored"] == before + 1
    finally:
        c.execute("DELETE FROM book WHERE id IN (?,?)", (owned, missing))
        c.execute("DELETE FROM edition WHERE id=?", (eid,))
        c.execute("DELETE FROM series WHERE id=?", (sid,))
