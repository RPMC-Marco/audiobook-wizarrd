"""Upstream metrics: null monitoring counts like the library page; personal hours stay personal."""
from datetime import date, timedelta

from abw import db, mcp, metrics


def _clean(ids):
    c = db.conn()
    for bid in ids:
        c.execute("DELETE FROM book WHERE id=?", (bid,))
    c.execute("DELETE FROM listen_session WHERE id LIKE 'metric-scope-%'")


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
        _clean([owned, missing])
        c.execute("DELETE FROM edition WHERE id=?", (eid,))
        c.execute("DELETE FROM series WHERE id=?", (sid,))


def test_personal_hours_do_not_replace_the_aggregate():
    db.init()
    c = db.conn()
    day = (date.today() - timedelta(days=1)).isoformat()
    c.execute("DELETE FROM listen_session WHERE id LIKE 'metric-scope-%'")
    c.execute("INSERT INTO listen_session(id, abs_user_id, day, started, updated, seconds) VALUES(?,?,?,?,?,?)",
              ("metric-scope-a", "metric-user-a", day, day + "T00:00:00+00:00", day + "T02:00:00+00:00", 7200))
    c.execute("INSERT INTO listen_session(id, abs_user_id, day, started, updated, seconds) VALUES(?,?,?,?,?,?)",
              ("metric-scope-b", "metric-user-b", day, day + "T00:00:00+00:00", day + "T05:00:00+00:00", 18000))
    try:
        personal = metrics.collect("metric-user-a", personal=True)
        aggregate = metrics.collect()
        assert personal["listening_hours_week"] == 2.0
        assert personal["listening_hours_scope"] == "user"
        assert aggregate["listening_hours_scope"] == "all"
        assert aggregate["listening_hours_week"] >= 7.0
        assert personal["listening_hours_week"] != aggregate["listening_hours_week"]
        via_mcp = mcp.call("library_stats", {}, {"id": 1, "abs_user_id": "metric-user-a"}, lambda uid: {}, lambda uid: [])
        assert via_mcp["listening_hours_week"] == 2.0
        assert via_mcp["listening_hours_scope"] == "user"
        unlinked = mcp.call("library_stats", {}, {"id": 1, "abs_user_id": None}, lambda uid: {}, lambda uid: [])
        assert unlinked["listening_hours_week"] == 0
    finally:
        c.execute("DELETE FROM listen_session WHERE id LIKE 'metric-scope-%'")
