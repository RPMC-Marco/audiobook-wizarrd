"""Administrator MCP reads. Synthetic accounts only. No persistent user switch."""
import json
import threading

import pytest

from abw import db, mcp
from abw_ext import access, admin, intelligence
from extensions.tests.fixtures import build, drop

ADMIN_TOOLS = {"list_users", "user_listening", "listening_overview"}


def _handle(name, args, user):
    r = mcp.handle(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}},
        user, lambda uid: {}, lambda: [])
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
    _, direct = None, None
    try:
        admin.user_listening({"user": "zz-bea"}, member)
    except PermissionError as exc:
        direct = str(exc)
    assert direct and "Administratoren" in direct


def test_client_user_id_does_not_bypass_member(lib):
    data, err = _handle("user_listening", {"user_id": lib["bea"]}, lib["user"])
    assert data is None and "Unbekanntes Werkzeug" in err


def test_personal_tools_stay_on_caller(lib):
    adm = _admin(lib)
    mine = access.my_progress({"status": "finished"}, lib["user"])
    bea = access.my_progress({"status": "finished"}, lib["bea_user"])
    assert lib["bea_book"] not in {b["id"] for b in mine["books"]}
    assert lib["bea_book"] in {b["id"] for b in bea["books"]}
    other = admin.user_listening({"user": "zz-bea", "include": ["progress", "taste"]}, adm)
    assert other["subject"]["name"] == "zz-bea"
    assert lib["bea_book"] in {b["id"] for b in other["progress"]["books"]}
    after = access.my_progress({"status": "finished"}, lib["user"])
    assert {b["id"] for b in after["books"]} == {b["id"] for b in mine["books"]}
    overview = admin.listening_overview({"scope": "all"}, adm)
    assert overview["scope"] == "all"
    again = access.my_progress({"status": "finished"}, lib["user"])
    assert lib["bea_book"] not in {b["id"] for b in again["books"]}
    ada_taste = intelligence.taste({}, lib["user"])
    bea_taste = other["taste"]
    assert any(a["name"] == "Ada Ext" for a in ada_taste["authors"])
    assert all(a["name"] != "Ada Ext" for a in bea_taste["authors"])
    assert any(a["name"] == "Bea" for a in bea_taste["authors"])
    assert all(a["name"] != "Bea" for a in ada_taste["authors"])


def test_explicit_target_and_unknown_and_ambiguous(lib):
    adm = _admin(lib)
    try:
        admin.user_listening({}, adm)
        raise AssertionError("missing target must fail")
    except ValueError as exc:
        assert "user oder user_id" in str(exc)
    try:
        admin.listening_overview({}, adm)
        raise AssertionError("missing scope must fail")
    except ValueError as exc:
        assert "scope=all" in str(exc)
    try:
        admin.user_listening({"user": "zz-nobody"}, adm)
        raise AssertionError("unknown must fail")
    except ValueError as exc:
        assert "Unbekannter" in str(exc)
    c = db.conn()
    a = b = None
    try:
        a = c.execute(
            "INSERT INTO user(name, hash, role, created, abs_user_id, abs_name, abs_active) VALUES(?,?,?,?,?,?,1)",
            ("zz-dup-a", "x", "user", "2020-01-01", "ext-dup-a", "TwinAbs")).lastrowid
        b = c.execute(
            "INSERT INTO user(name, hash, role, created, abs_user_id, abs_name, abs_active) VALUES(?,?,?,?,?,?,1)",
            ("zz-dup-b", "x", "user", "2020-01-01", "ext-dup-b", "TwinAbs")).lastrowid
        try:
            admin.user_listening({"user": "TwinAbs"}, adm)
            raise AssertionError("ambiguous must fail")
        except ValueError as exc:
            assert "Mehrere" in str(exc) and "zz-dup-a" in str(exc)
        try:
            admin.user_listening({"user": "zz-ada", "user_id": lib["bea"], "include": ["stats"]}, adm)
            raise AssertionError("mismatched identifiers must fail")
        except ValueError as exc:
            assert "verschiedene" in str(exc)
        named = admin.user_listening({"user": "zz-bea", "include": ["stats"]}, adm)
        numbered = admin.user_listening({"user_id": lib["bea"], "include": ["stats"]}, adm)
        assert named["subject"]["id"] == numbered["subject"]["id"] == lib["bea"]
        listed = admin.list_users({}, adm)
        text = json.dumps(listed)
        assert "hash" not in text and "password" not in text and "token" not in text
        assert {u["name"] for u in listed["users"]} >= {"zz-ada", "zz-bea"}
    finally:
        if a is not None and b is not None:
            c.execute("DELETE FROM user WHERE id IN (?,?)", (a, b))


def test_admin_reports_do_not_write_and_do_not_share_scope(lib):
    adm = _admin(lib)
    before = db.conn().execute("SELECT COUNT(*) FROM wishlist_item").fetchone()[0]
    admin.user_listening({"user": "zz-bea"}, adm)
    admin.listening_overview({"scope": "all"}, adm)
    admin.list_users({"query": "zz-"}, adm)
    assert db.conn().execute("SELECT COUNT(*) FROM wishlist_item").fetchone()[0] == before
    src = (admin.__file__ and open(admin.__file__, encoding="utf-8").read())
    assert "INSERT " not in src and "UPDATE " not in src and "DELETE " not in src
    got = {}

    def run(key, name):
        got[key] = admin.user_listening({"user": name, "include": ["progress"]}, adm)["subject"]["name"]

    t1 = threading.Thread(target=run, args=("a", "zz-ada"))
    t2 = threading.Thread(target=run, args=("b", "zz-bea"))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert got == {"a": "zz-ada", "b": "zz-bea"}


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
        page = admin.user_listening(
            {"user": "zz-bea", "include": ["progress"], "status": "finished", "limit": 50, "offset": 0}, adm)
        assert page["progress"]["total"] >= 120
        assert page["progress"]["count"] == 50
        assert page["progress"]["truncated"] is True
        rest = admin.user_listening(
            {"user": "zz-bea", "include": ["progress"], "status": "finished", "limit": 500, "offset": 0}, adm)
        assert rest["progress"]["truncated"] is False
        assert rest["progress"]["count"] == rest["progress"]["total"] >= 120
        personal = access.my_progress({"status": "finished"}, lib["user"])
        assert personal["count"] >= 1 and len(personal["books"]) <= 100
        series = admin.user_listening({"user": "zz-bea", "include": ["series"]}, adm)
        page_series = [s for s in series["series"]["items"] if s["name"] == "ZZExt Page"]
        assert page_series and page_series[0]["finished_count"] >= 120
        gap = admin.user_listening({"user": "zz-ada", "include": ["series"]}, adm)
        g = next(s for s in gap["series"]["items"] if s["series_id"] == lib["gap"])
        assert g["missing_released"] and g["urgency"] in {"listening_gap", "next_missing", "released_gap"}
    finally:
        for bid in ids:
            c.execute("DELETE FROM user_progress WHERE book_id=?", (bid,))
            c.execute("DELETE FROM book WHERE id=?", (bid,))
        c.execute("DELETE FROM edition WHERE id=?", (eid,))
        c.execute("DELETE FROM series WHERE id=?", (sid,))


def test_overview_names_listeners_and_shared_gaps(lib):
    adm = _admin(lib)
    out = admin.listening_overview({"scope": "all"}, adm)
    names = {u["name"] for u in out["users"]}
    assert "zz-ada" in names and "zz-bea" in names
    assert out["missing_for_active"]["total"] >= 1
    titles = {i["title"] for i in out["missing_for_active"]["items"]}
    assert "Gap 3" in titles or "Binge Missing" in titles
    assert all("isolation" in blob for blob in (out, admin.list_users({}, adm)))


@pytest.fixture
def lib():
    ids = build()
    yield ids
    drop(ids)
