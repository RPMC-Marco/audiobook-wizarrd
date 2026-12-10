import importlib
import json
from pathlib import Path

import pytest

from abw import db, mcp
from abw_ext import access, intelligence
from extensions.tests.fixtures import build, drop

READ = {"find_series", "series_missing", "upcoming", "notifications", "library_stats", "search_audible",
        "unsure_books", "book_hits", "pick_history"}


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
        assert names == READ
    finally:
        monkeypatch.setenv("ABW_EXT", "1")
        importlib.reload(mcp)


def test_registered_tools_stay_read_only():
    db.init()
    names = {t["name"] for t in mcp.tool_list({"id": 1, "role": "admin"})}
    assert READ < names
    assert "server_info" in names and "taste" in names and "maintain_preview" in names
    assert "add_wish" not in names and "maintain_apply" not in names
    with pytest.raises(ValueError):
        mcp.register_tool("find_series", {"schema": {}}, lambda a, u: {})


def test_sources_do_not_call_writers():
    root = Path(__file__).resolve().parents[1] / "abw_ext"
    intel = (root / "intelligence.py").read_text(encoding="utf-8")
    maintain = (root / "maintain.py").read_text(encoding="utf-8") + (root / "match.py").read_text(encoding="utf-8")
    assert "foryou.suggestions" not in intel and "goodreads" not in intel
    assert "quickmatch" not in maintain.casefold() and "/match" not in maintain


def test_progress_is_per_user(lib):
    finished = access.my_progress({"status": "finished"}, lib["user"])
    ids = {b["id"] for b in finished["books"]}
    assert lib["bea_book"] not in ids
    assert finished["count"] >= 1


def test_stats_are_not_the_sum_of_every_account(lib):
    stats = access.my_stats({}, lib["user"])
    assert stats["linked"] is True and stats["hours_7"] == 2.0
    other = access.my_stats({}, lib["bea_user"])
    assert other["hours_7"] == 5.0
    assert access.my_sessions({}, {"id": lib["ada"], "abs_user_id": None})["linked"] is False
    looked_up = access.my_stats({}, {"id": lib["ada"]})
    assert looked_up["linked"] is True and looked_up["hours_7"] == 2.0
    assert access.server_info({}, {"id": lib["ada"]})["linked_name"] == "Ada"


def test_series_detail_counts_null_monitor_as_the_library_does(lib):
    raw = db.conn().execute("SELECT monitored FROM edition WHERE id=?", (lib["gap_edition"],)).fetchone()[0]
    assert raw is None
    detail = access.series_detail({"series_id": lib["gap"]}, lib["user"])
    assert detail["editions"][0]["missing"] == 1


def test_check_owned_matches_title_or_edition(lib):
    got = {r["title"]: r for r in access.check_owned(
        {"queries": [{"title": "ZZ Unsouled"}, {"title": "ZZExt Cradle"}, {"title": "Nopezz"}]}, lib["user"])["results"]}
    assert got["ZZ Unsouled"]["confidence"] == "exact" and got["ZZ Unsouled"]["owned"]
    assert got["ZZExt Cradle"]["confidence"] == "likely" and got["ZZExt Cradle"]["owned"]
    assert got["Nopezz"]["confidence"] == "none"


def test_search_and_queue(lib):
    found = access.search_library({"title": "ZZ Unsouled"}, lib["user"])
    assert found["count"] == 1
    queue = access.reading_queue({}, lib["user"])
    assert any(item["series_id"] == lib["shelf"] for item in queue["items"])
    ratings = access.my_ratings({}, lib["user"])
    assert any(r["stars"] == 5 for r in ratings["ratings"])


def test_intelligence_rules(lib):
    user = lib["user"]
    gaps = [r for r in intelligence.series_gaps({}, user)["series"] if r["name"].startswith("ZZExt")]
    assert gaps[0]["series_id"] == lib["gap"] and gaps[0]["shelf_empty"]
    assert [r["series_id"] for r in gaps].index(lib["binge"]) > 0
    binge = [r for r in intelligence.binge_ready({}, user)["series"] if r["name"].startswith("ZZExt")]
    assert binge[0]["series_id"] == lib["binge"] and binge[0]["nearly_finished"]
    stalled = intelligence.stalled_report({}, user)
    assert any(b["book_id"] == lib["barely_book"] for b in stalled["barely_started"])
    assert any(b["book_id"] == lib["binge_deep"] and b["nearly_finished"] for b in stalled["paused"])
    assert any(w["series_id"] == lib["gap"] for w in stalled["waiting"])
    nxt = intelligence.start_next({}, user)
    ours = [r for r in nxt["unstarted"] if r["name"].startswith("ZZExt")]
    assert ours[0]["series_id"] == lib["shelf"]
    assert all(r["series_id"] != lib["bea_series"] for r in ours)
    for sid, status in ((lib["finished"], "caught_up"), (lib["gap"], "gap"), (lib["unmatched"], "unmatched"), (lib["later"], "upcoming")):
        body = intelligence.catalogue_status({"series_id": sid}, user)
        assert body["catalogue_status"] == status
        assert "story_complete" not in json.dumps(body)
    before = db.conn().execute("SELECT COUNT(*) FROM wishlist_item").fetchone()[0]
    intelligence.taste({}, user)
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
    assert "maintain_apply" not in {t["name"] for t in __import__("abw.mcp", fromlist=["mcp"]).tool_list({"role": "admin", "id": 1})}
