"""Lesende MCP-Werkzeuge: Fortschritt, Statistik und Geschmack immer für das angemeldete Konto, andere Mitglieder nur für Administratoren."""
import json
from datetime import date, timedelta

import pytest

from abw import db, i18n, mcp
from abw.api import load


@pytest.fixture(autouse=True)
def _ohne_reste():
    """Die Konten wieder entfernen: mit weiteren Konten verlangt ABW in späteren Tests eine Anmeldung."""
    yield
    db.conn().execute("DELETE FROM user WHERE id IN (501, 502)")


def _call(name, args, user):
    r = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}, user, load, lambda: [], "en")
    if "error" in r:
        return None, r["error"]["message"]
    text = r["result"]["content"][0]["text"]
    return (None, text) if r["result"]["isError"] else (json.loads(text), None)


def _library():
    """Serie «Kettenmond» mit vier Bänden: 1 und 2 gehört von Bea, 3 halb, 4 fehlt (erschienen). Kurt hat nichts gehört."""
    db.init()
    c = db.conn()
    c.execute("DELETE FROM user WHERE id IN (501, 502)")
    c.execute("DELETE FROM user_progress WHERE user_id IN (501, 502)")
    for e in c.execute("SELECT id, series_id FROM edition WHERE norm='kettenmond'").fetchall():  # aus dem vorigen Test
        c.execute("DELETE FROM book WHERE edition_id=?", (e["id"],))
        c.execute("DELETE FROM edition WHERE id=?", (e["id"],))
        c.execute("DELETE FROM series WHERE id=?", (e["series_id"],))
    c.execute("INSERT INTO user(id, name, hash, role, created, abs_user_id, abs_name, abs_active) VALUES"
              "(501,'Bea','','user','x','abs-bea','Bea ABS',1),(502,'Kurt','','user','x',NULL,NULL,NULL)")
    sid = c.execute("INSERT INTO series(name, norm, added_at) VALUES('Kettenmond', 'kettenmond', datetime('now'))").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm, audible_asin, monitored) VALUES(?, 'en', 'Kettenmond', 'kettenmond', 'B0KETTE', 1)",
                    (sid,)).lastrowid
    old = (date.today() - timedelta(days=400)).isoformat()
    ids = [c.execute("INSERT INTO book(edition_id, lang, title, author, narrator, sequence, seq, owned, runtime_min, release_date)"
                     " VALUES(?, 'en', ?, 'Ida Quell', 'Rob Sprecher', ?, ?, ?, 600, ?)", (eid, f"Kettenmond {n}", str(n), n, int(n < 4), old)).lastrowid
           for n in range(1, 5)]
    stale = (date.today() - timedelta(days=90)).isoformat() + "T10:00:00+00:00"
    c.execute("INSERT INTO user_progress(user_id, book_id, progress, finished, updated) VALUES(501,?,1,1,?),(501,?,1,1,?),(501,?,0.5,0,?)",
              (ids[0], stale, ids[1], stale, ids[2], stale))
    c.execute("DELETE FROM listen_session WHERE abs_user_id='abs-bea'")
    c.execute("INSERT INTO listen_session(id, abs_user_id, title, day, started, updated, seconds) VALUES('mcp-read-1','abs-bea','Kettenmond 3',?,?,?,7200)",
              (date.today().isoformat(), date.today().isoformat(), date.today().isoformat()))
    return sid, ids


def test_persoenliche_werkzeuge_gelten_fuer_das_eigene_konto():
    sid, ids = _library()
    bea, kurt = {"id": 501, "name": "Bea", "role": "user"}, {"id": 502, "name": "Kurt", "role": "user"}
    prog = _call("my_progress", {"status": "finished"}, bea)[0]
    assert {b["id"] for b in prog["books"]} == {ids[0], ids[1]}
    assert _call("my_progress", {}, kurt)[0]["total"] == 0
    assert _call("my_stats", {}, bea)[0]["hours_7"] == 2.0
    assert _call("my_stats", {}, kurt)[0] == {"linked": False, "hours_7": 0, "hours_30": 0, "hours_365": 0, "hours_all": 0}
    assert _call("my_sessions", {}, bea)[0]["sessions"][0]["title"] == "Kettenmond 3"
    assert _call("server_info", {}, bea)[0]["linked_name"] == "Bea ABS"

    hits = _call("search_library", {"author": "ida quell"}, bea)[0]
    assert hits["count"] == 4 and next(b for b in hits["books"] if b["id"] == ids[2])["progress"] == 0.5
    assert _call("search_library", {}, bea)[1] == "Give a title, author, series or narrator"
    detail = _call("series_detail", {"series_id": sid}, bea)[0]
    assert [b["state"] for b in detail["editions"][0]["books"]][:3] == ["owned"] * 3
    owned = _call("check_owned", {"queries": [{"title": "Kettenmond 2"}, {"title": "kettenmond"}, {"title": "Gibts nicht"}]}, bea)[0]["results"]
    assert [r["confidence"] for r in owned] == ["exact", "series", "none"] and owned[0]["book_id"] == ids[1]

    taste = _call("taste", {}, bea)[0]
    assert taste["authors"][0] == {"name": "Ida Quell", "finished": 2, "hours": 20.0}
    gaps = _call("series_gaps", {}, bea)[0]["series"]
    assert any(r["series_id"] == sid and r["missing"] == 1 for r in gaps)
    stalled = _call("stalled_report", {}, bea)[0]
    assert [b["book_id"] for b in stalled["paused"]] == [ids[2]]
    assert _call("binge_ready", {"binge_unheard": 1}, bea)[0]["series"][0]["unfinished_owned"] == 1
    assert _call("my_progress", {"status": "bald"}, bea)[1] == "status must be finished, in_progress or all"
    assert _call("my_progress", {"limit": "viele"}, bea)[1] == "limit must be a number"


def test_andere_mitglieder_nur_fuer_administratoren():
    _library()
    admin, bea = {"id": 1, "name": "A", "role": "admin"}, {"id": 501, "name": "Bea", "role": "user"}
    member_tools = {t["name"] for t in mcp.tool_list(bea)}
    assert {"my_progress", "taste"} <= member_tools and not {"list_users", "user_listening", "listening_overview"} & member_tools
    assert _call("user_listening", {"user": "Bea"}, bea)[1] == "Unknown tool: user_listening"

    assert any(u["name"] == "Bea" and u["linked"] for u in _call("list_users", {"query": "be"}, admin)[0]["users"])
    other = _call("user_listening", {"user": "bea abs", "include": ["progress", "stats"]}, admin)[0]
    assert other["user"]["id"] == 501 and other["progress"]["total"] == 3 and other["stats"]["hours_7"] == 2.0 and "taste" not in other
    assert _call("user_listening", {}, admin)[1] == "Name a user (user or user_id)"
    assert _call("user_listening", {"user": "Bea", "user_id": 502}, admin)[1] == "user and user_id point to different accounts"
    assert _call("user_listening", {"user_id": 501, "include": ["passwort"]}, admin)[1].startswith("include only accepts")
    # Danach gilt das persönliche Werkzeug wieder für das eigene Konto
    assert _call("my_progress", {}, admin)[0]["total"] == 0

    assert _call("listening_overview", {}, admin)[1] and "scope=all" in _call("listening_overview", {}, admin)[1]
    overview = _call("listening_overview", {"scope": "all"}, admin)[0]
    assert next(u for u in overview["users"] if u["name"] == "Bea")["finished"] == 2
    assert any(s["name"] == "Kettenmond" and s["listeners"] == ["Bea"] for s in overview["popular_series"])
    assert any(m["title"] == "Kettenmond 4" for m in overview["missing_for_listeners"])


def test_beschreibungen_und_fehler_uebersetzt():
    for name in mcp_read_names():
        spec = mcp.TOOLS[name]
        assert i18n.tr(spec["description"], "en") != spec["description"], name
        assert i18n.tr(spec["description"], "fr") != spec["description"], name
        for prop in spec["schema"]["properties"].values():
            if "description" in prop:
                assert i18n.tr(prop["description"], "en") != prop["description"]


def mcp_read_names():
    from abw import mcp_read
    return list(mcp_read.TOOLS)


def test_erweiterung_ueberschreibt_nichts():
    """Eine Erweiterung darf Werkzeuge ergänzen; einen Namen, den ABW hat, überspringt sie, Schreibrechte bekommt sie nie."""
    from abw import plugins
    assert plugins.add_mcp_tool("taste", {"description": "x", "schema": {"type": "object", "properties": {}}}, lambda a, u: {}) is False
    try:
        assert plugins.add_mcp_tool("ext_echo", {"description": "Echo", "schema": {"type": "object", "properties": {}}, "write": "mcp_write"},
                                 lambda a, u: {"who": u["id"]})
        assert "write" not in mcp.TOOLS["ext_echo"]
        assert _call("ext_echo", {}, {"id": 7, "name": "X", "role": "user"})[0] == {"who": 7}
    finally:
        mcp.TOOLS.pop("ext_echo", None)
        mcp._EXTRA.pop("ext_echo", None)
