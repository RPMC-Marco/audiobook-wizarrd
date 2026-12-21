import importlib
import json
from pathlib import Path

import pytest

from abw import db, mcp, mcp_read
from abw.api import load
from abw_ext import access, intelligence
from extensions.tests.fixtures import build, drop

NATIVE = {
    "find_series", "series_missing", "upcoming", "notifications", "library_stats", "search_audible",
    "unsure_books", "book_hits", "pick_history", "server_info", "search_library", "get_item",
    "series_detail", "my_progress", "my_sessions", "my_stats", "reading_queue", "my_ratings",
    "check_owned", "taste", "series_gaps", "binge_ready", "stalled_report", "start_next",
    "list_users", "user_listening", "listening_overview", "open_reports",
}
REMAINING = {"list_series", "catalogue_status", "maintain_queue", "maintain_report",
             "series_audit", "maintain_preview", "chapter_preview"}


@pytest.fixture
def lib():
    ids = build()
    yield ids
    drop(ids)


def test_extension_off_keeps_upstream_tools(monkeypatch):
    db.init()
    monkeypatch.setenv("ABW_EXT", "0")
    importlib.reload(mcp)
    try:
        names = {t["name"] for t in mcp.tool_list({"id": 1, "role": "admin"})}
        assert NATIVE <= names
        assert REMAINING.isdisjoint(names)
    finally:
        monkeypatch.setenv("ABW_EXT", "1")
        importlib.reload(mcp)


def test_registered_tools_stay_read_only():
    db.init()
    names = {t["name"] for t in mcp.tool_list({"id": 1, "role": "admin"})}
    assert NATIVE <= names
    assert REMAINING <= names
    assert "add_wish" not in names and "maintain_apply" not in names
    assert mcp.register_tool("find_series", {"schema": {}}, lambda a, u: {}) is False
    assert mcp.register_tool("taste", {"schema": {}}, lambda a, u: {}) is False


def test_sources_do_not_call_writers():
    root = Path(__file__).resolve().parents[1] / "abw_ext"
    intel = (root / "intelligence.py").read_text(encoding="utf-8")
    maintain = (root / "maintain.py").read_text(encoding="utf-8") + (root / "match.py").read_text(encoding="utf-8")
    assert "foryou.suggestions" not in intel and "goodreads" not in intel
    assert "quickmatch" not in maintain.casefold() and "/match" not in maintain


def test_native_progress_and_stats_stay_on_caller(lib):
    finished = mcp_read.my_progress({"status": "finished"}, mcp_read.subject(lib["ada"]), load)
    ids = {b["id"] for b in finished["books"]}
    assert lib["bea_book"] not in ids
    assert finished["total"] >= 1
    stats = mcp_read.my_stats({}, mcp_read.subject(lib["ada"]), load)
    assert stats["linked"] is True and stats["hours_7"] == 2.0
    other = mcp_read.my_stats({}, mcp_read.subject(lib["bea"]), load)
    assert other["hours_7"] == 5.0
    unlinked = mcp_read.my_sessions({}, {"id": lib["ada"], "name": "zz-ada", "role": "user", "abs": None, "abs_name": None}, load)
    assert unlinked["linked"] is False
    looked_up = mcp_read.my_stats({}, mcp_read.subject(lib["ada"]), load)
    assert looked_up["linked"] is True and looked_up["hours_7"] == 2.0
    assert mcp_read.server_info({}, mcp_read.subject(lib["ada"]), load)["linked_name"] == "Ada"


def test_series_detail_counts_null_monitor_as_the_library_does(lib):
    raw = db.conn().execute("SELECT monitored FROM edition WHERE id=?", (lib["gap_edition"],)).fetchone()[0]
    assert raw is None
    detail = mcp_read.series_detail({"series_id": lib["gap"]}, mcp_read.subject(lib["ada"]), load)
    assert detail["editions"][0]["missing"] == 1


def test_check_owned_matches_title_or_edition(lib):
    got = {r["title"]: r for r in mcp_read.check_owned(
        {"queries": [{"title": "ZZ Unsouled"}, {"title": "ZZExt Cradle"}, {"title": "Nopezz"}]},
        mcp_read.subject(lib["ada"]), load)["results"]}
    assert got["ZZ Unsouled"]["confidence"] == "exact" and got["ZZ Unsouled"]["owned"]
    assert got["ZZExt Cradle"]["confidence"] == "series" and got["ZZExt Cradle"]["owned"]
    assert got["Nopezz"]["confidence"] == "none"


def test_search_and_queue(lib):
    found = mcp_read.search_library({"title": "ZZ Unsouled"}, mcp_read.subject(lib["ada"]), load)
    assert found["count"] == 1
    queue = mcp_read.reading_queue({}, mcp_read.subject(lib["ada"]), load)
    assert any(item["series_id"] == lib["shelf"] for item in queue["items"])
    ratings = mcp_read.my_ratings({}, mcp_read.subject(lib["ada"]), load)
    assert any(r["stars"] == 5 for r in ratings["ratings"])
    listed = access.list_series({"query": "ZZExt"}, lib["user"])
    assert listed["total"] >= 1


def test_native_intelligence_and_remaining_catalogue_status(lib):
    user = mcp_read.subject(lib["ada"])
    gaps = [r for r in mcp_read.series_gaps({}, user, load)["series"] if r["name"].startswith("ZZExt")]
    assert gaps[0]["series_id"] == lib["gap"] and gaps[0]["shelf_empty"]
    binge = [r for r in mcp_read.binge_ready({}, user, load)["series"] if r["name"].startswith("ZZExt")]
    assert binge[0]["series_id"] == lib["binge"]
    stalled = mcp_read.stalled_report({}, user, load)
    assert any(b["book_id"] == lib["barely_book"] for b in stalled["barely_started"])
    nxt = mcp_read.start_next({}, user, load)
    ours = [r for r in nxt["unstarted"] if r["name"].startswith("ZZExt")]
    assert ours[0]["series_id"] == lib["shelf"]
    for sid, status in ((lib["finished"], "caught_up"), (lib["gap"], "gap"), (lib["unmatched"], "unmatched"), (lib["later"], "upcoming")):
        body = intelligence.catalogue_status({"series_id": sid}, lib["user"])
        assert body["catalogue_status"] == status
        assert "story_complete" not in json.dumps(body)
    before = db.conn().execute("SELECT COUNT(*) FROM wishlist_item").fetchone()[0]
    mcp_read.taste({}, user, load)
    assert db.conn().execute("SELECT COUNT(*) FROM wishlist_item").fetchone()[0] == before


def test_maintenance_preview_does_not_write(lib, monkeypatch):
    from abw_ext import maintain
    queued = maintain.maintain_queue({}, lib["user"])
    assert any(b["reasons"] for b in queued["books"] if "missing_asin" in b["reasons"])
    audit = maintain.series_audit({"series_id": lib["audit"]}, lib["user"])
    kinds = {i["issue"] for i in audit["issues"]}
    assert {"fractional_sequence", "omnibus", "narrator_disagreement", "sequence_gap"} <= kinds
    monkeypatch.setattr("abw_ext.match.catalogue", lambda book: [])
    preview = maintain.maintain_preview({"book_id": lib["unsouled"]}, lib["user"])
    assert preview["apply"] is False and preview["mode"] == "preview"
    assert "maintain_apply" not in {t["name"] for t in mcp.tool_list({"role": "admin", "id": 1})}


def test_preview_plugin_can_register_remaining_tools(monkeypatch):
    import sys
    plugins_dir = Path(__file__).resolve().parents[3] / "plugins"
    monkeypatch.syspath_prepend(str(plugins_dir))
    import abw_preview
    registered = []

    class Collector:
        def add_mcp_tool(self, name, spec, handler):
            registered.append(name)
            return True

    monkeypatch.setenv("ABW_EXT", "1")
    abw_preview.register(Collector())
    assert REMAINING <= set(registered)
    registered.clear()
    monkeypatch.setenv("ABW_EXT", "0")
    abw_preview.register(Collector())
    assert registered == []
    sys.modules.pop("abw_preview", None)
