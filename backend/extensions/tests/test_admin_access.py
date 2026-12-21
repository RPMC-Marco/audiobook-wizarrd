"""Administrator MCP reads. Synthetic accounts only. No persistent user switch."""
import json

from abw import db, mcp, mcp_read
from abw.api import load
from extensions.tests.fixtures import build, drop

ADMIN_TOOLS = {"list_users", "user_listening", "listening_overview"}


def _handle(name, args, user):
    r = mcp.handle(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}},
        user, load, lambda: [])
    if "error" in r:
        return None, r["error"]["message"]
    text = r["result"]["content"][0]["text"]
    return (None, text) if r["result"]["isError"] else (json.loads(text), None)


def _admin(lib):
    return {**lib["user"], "role": "admin"}


def test_admin_tools_hidden_from_members_and_blocked_on_call(lib):
    member, adm = lib["user"], _admin(lib)
    listed = {t["name"] for t in mcp.tool_list(member)}
    assert ADMIN_TOOLS.isdisjoint(listed)
    assert ADMIN_TOOLS < {t["name"] for t in mcp.tool_list(adm)}
    for name, args in (
        ("list_users", {}),
        ("user_listening", {"user": "zz-bea"}),
        ("listening_overview", {"scope": "all"}),
    ):
        data, err = _handle(name, args, member)
        assert data is None and "Unbekanntes Werkzeug" in err


def test_client_user_id_does_not_bypass_member(lib):
    data, err = _handle("user_listening", {"user_id": lib["bea"]}, lib["user"])
    assert data is None and "Unbekanntes Werkzeug" in err


def test_personal_tools_stay_on_caller(lib):
    adm = _admin(lib)
    mine = mcp_read.my_progress({"status": "finished"}, mcp_read.subject(lib["ada"]), load)
    bea = mcp_read.my_progress({"status": "finished"}, mcp_read.subject(lib["bea"]), load)
    assert lib["bea_book"] not in {b["id"] for b in mine["books"]}
    assert lib["bea_book"] in {b["id"] for b in bea["books"]}
    other, err = _handle("user_listening", {"user": "zz-bea", "include": ["progress", "taste"]}, adm)
    assert err is None
    assert other["user"]["name"] == "zz-bea"
    assert lib["bea_book"] in {b["id"] for b in other["progress"]["books"]}
    after = mcp_read.my_progress({"status": "finished"}, mcp_read.subject(lib["ada"]), load)
    assert {b["id"] for b in after["books"]} == {b["id"] for b in mine["books"]}
    overview, err = _handle("listening_overview", {"scope": "all"}, adm)
    assert err is None
    assert any(u["name"] == "zz-bea" for u in overview["users"])
    again = mcp_read.my_progress({"status": "finished"}, mcp_read.subject(lib["ada"]), load)
    assert lib["bea_book"] not in {b["id"] for b in again["books"]}
    ada_taste = mcp_read.taste({}, mcp_read.subject(lib["ada"]), load)
    bea_taste = other["taste"]
    assert any(a["name"] == "Ada Ext" for a in ada_taste["authors"])
    assert all(a["name"] != "Ada Ext" for a in bea_taste["authors"])
    assert any(a["name"] == "Bea" for a in bea_taste["authors"])
    assert all(a["name"] != "Bea" for a in ada_taste["authors"])


def test_explicit_target_and_unknown_and_ambiguous(lib):
    adm = _admin(lib)
    _, missing = _handle("user_listening", {}, adm)
    assert missing and "user" in missing.casefold()
    _, scope = _handle("listening_overview", {}, adm)
    assert scope and "scope=all" in scope
    _, unknown = _handle("user_listening", {"user": "zz-nobody"}, adm)
    assert unknown and "Unbekannter" in unknown
    c = db.conn()
    a = b = None
    try:
        a = c.execute(
            "INSERT INTO user(name, hash, role, created, abs_user_id, abs_name, abs_active) VALUES(?,?,?,?,?,?,1)",
            ("zz-dup-a", "x", "user", "2020-01-01", "ext-dup-a", "TwinAbs")).lastrowid
        b = c.execute(
            "INSERT INTO user(name, hash, role, created, abs_user_id, abs_name, abs_active) VALUES(?,?,?,?,?,?,1)",
            ("zz-dup-b", "x", "user", "2020-01-01", "ext-dup-b", "TwinAbs")).lastrowid
        _, amb = _handle("user_listening", {"user": "TwinAbs"}, adm)
        assert amb and "Mehrere" in amb and "zz-dup-a" in amb
        _, mismatch = _handle("user_listening", {"user": "zz-ada", "user_id": lib["bea"], "include": ["stats"]}, adm)
        assert mismatch and "verschiedene" in mismatch
        named, err = _handle("user_listening", {"user": "zz-bea", "include": ["stats"]}, adm)
        numbered, err2 = _handle("user_listening", {"user_id": lib["bea"], "include": ["stats"]}, adm)
        assert err is None and err2 is None
        assert named["user"]["id"] == numbered["user"]["id"] == lib["bea"]
        listed, err = _handle("list_users", {}, adm)
        text = json.dumps(listed)
        assert err is None
        assert "hash" not in text and "password" not in text and "token" not in text
        assert {u["name"] for u in listed["users"]} >= {"zz-ada", "zz-bea"}
    finally:
        if a is not None and b is not None:
            c.execute("DELETE FROM user WHERE id IN (?,?)", (a, b))


def test_admin_reports_do_not_write(lib):
    adm = _admin(lib)
    before = db.conn().execute("SELECT COUNT(*) FROM wishlist_item").fetchone()[0]
    _handle("user_listening", {"user": "zz-bea"}, adm)
    _handle("listening_overview", {"scope": "all"}, adm)
    _handle("list_users", {"query": "zz-"}, adm)
    assert db.conn().execute("SELECT COUNT(*) FROM wishlist_item").fetchone()[0] == before
    src = open(mcp_read.__file__, encoding="utf-8").read()
    assert "INSERT " not in src and "UPDATE " not in src and "DELETE " not in src


def test_pagination_does_not_drop_progress_silently(lib):
    adm = _admin(lib)
    c = db.conn()
    sid = c.execute("INSERT INTO series(name, norm) VALUES(?,?)", ("ZZExt Page", "zzext page")).lastrowid
    eid = c.execute(
        "INSERT INTO edition(series_id, lang, name, norm, audible_asin, monitored) VALUES(?,?,?,?,?,?)",
        (sid, "en", "ZZExt Page", "zzext page", "B0PAGE0001", 1)).lastrowid
    ids = []
    for n in range(120):
        bid = c.execute(
            "INSERT INTO book(edition_id, lang, title, author, sequence, seq, owned, runtime_min, release_date, asin) "
            "VALUES(?,?,?,?,?,?,1,10,'2020-01-01',?)",
            (eid, "en", f"Page {n}", "Pager", str(n), float(n), f"B0P{n:05d}X")).lastrowid
        c.execute("INSERT INTO user_progress(user_id, book_id, progress, finished, updated) VALUES(?,?,1,1,?)",
                  (lib["bea"], bid, "2020-01-02T00:00:00+00:00"))
        ids.append(bid)
    try:
        page, err = _handle(
            "user_listening",
            {"user": "zz-bea", "include": ["progress"], "status": "finished", "limit": 50, "offset": 0}, adm)
        assert err is None
        assert page["progress"]["total"] >= 120
        assert len(page["progress"]["books"]) == 50
        assert page["progress"]["truncated"] is True
        rest, err = _handle(
            "user_listening",
            {"user": "zz-bea", "include": ["progress"], "status": "finished", "limit": 500, "offset": 0}, adm)
        assert err is None
        assert rest["progress"]["truncated"] is False
        personal = mcp_read.my_progress({"status": "finished"}, mcp_read.subject(lib["ada"]), load)
        assert personal["total"] >= 1
    finally:
        for bid in ids:
            c.execute("DELETE FROM user_progress WHERE book_id=?", (bid,))
            c.execute("DELETE FROM book WHERE id=?", (bid,))
        c.execute("DELETE FROM edition WHERE id=?", (eid,))
        c.execute("DELETE FROM series WHERE id=?", (sid,))


def test_overview_names_listeners_and_shared_gaps(lib):
    adm = _admin(lib)
    out, err = _handle("listening_overview", {"scope": "all"}, adm)
    assert err is None
    names = {u["name"] for u in out["users"]}
    assert "zz-ada" in names and "zz-bea" in names
    titles = {i["title"] for i in out["missing_for_listeners"]}
    assert "Gap 3" in titles or "Binge Missing" in titles


import pytest


@pytest.fixture
def lib():
    ids = build()
    yield ids
    drop(ids)
