"""RD Inventory: Real-Debrid list pagination (page/limit, HTTP 204) and compact filename filters."""
from __future__ import annotations

import json

import httpx
import pytest

from abw import config, dlclients, plugins
from test_rdinventory_plugin import PLUGIN_DIR, RdBackend


@pytest.fixture
def rd_api(monkeypatch, tmp_path):
    import rdinventory

    backend = RdBackend()
    monkeypatch.setenv("ABW_RD_INVENTORY", "1")
    monkeypatch.setenv("ABW_RD_INVENTORY_CACHE_SEC", "0")
    monkeypatch.setattr(config, "secret", lambda name: "rd-key" if name == "DEBRID_API_KEY" else "")
    monkeypatch.setattr(dlclients, "torrent_client", lambda: "realdebrid")

    real_client = httpx.Client

    def client_factory(*args, **kwargs):
        base = kwargs.get("base_url") or ""
        if isinstance(base, str) and base.startswith("https://api.real-debrid.com"):
            kw = {k: v for k, v in kwargs.items() if k != "transport"}
            return real_client(transport=httpx.MockTransport(backend.handler), **kw)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(rdinventory.httpx, "Client", client_factory)
    rdinventory.reset_state()
    yield rdinventory, backend
    rdinventory.reset_state()


def _row(tid: str, name: str) -> dict:
    return {"id": tid, "filename": name, "original_filename": name, "status": "downloaded", "bytes": 1}


def test_list_torrents_page_one_200(rd_api):
    rd, backend = rd_api
    backend.list_rows = [_row("1", "a.m4b")]
    with rd._RdApi("k") as api:
        rows, total = api.list_torrents(0, 100)
    assert len(rows) == 1
    assert total == 1
    assert ("GET", "/torrents") in backend.calls


def test_list_torrents_uses_page_not_offset(rd_api):
    rd, backend = rd_api
    backend.list_rows = [_row("1", "a.m4b")]
    with rd._RdApi("k") as api:
        api.list_torrents(0, 100)
    assert backend.list_params
    assert "offset" not in backend.list_params[0]
    assert backend.list_params[0].get("page") == "1"


def test_list_torrents_initial_204_empty(rd_api):
    rd, backend = rd_api
    backend.list_rows = []
    with rd._RdApi("k") as api:
        rows, total = api.list_torrents(0, 100)
    assert rows == []
    assert total in (0, None)


def test_list_torrents_end_of_pagination_204(rd_api):
    rd, backend = rd_api
    backend.list_rows = [_row("1", "only.m4b")]
    with rd._RdApi("k") as api:
        rows, total = api.list_torrents(100, 100)
    assert rows == []


def test_inventory_rows_multiple_pages(rd_api, monkeypatch):
    rd, backend = rd_api
    monkeypatch.setenv("ABW_RD_INVENTORY_PAGE_LIMIT", "2")
    backend.list_rows = [_row(str(i), f"b{i}.m4b") for i in range(1, 6)]
    with rd._RdApi("k") as api:
        rows, truncated = rd._inventory_rows(api)
    assert len(rows) == 5
    assert truncated is False


def test_inventory_cap_truncation(rd_api, monkeypatch):
    rd, backend = rd_api
    monkeypatch.setenv("ABW_RD_INVENTORY_MAX", "3")
    monkeypatch.setenv("ABW_RD_INVENTORY_PAGE_LIMIT", "2")
    backend.list_rows = [_row(str(i), f"t{i}.m4b") for i in range(1, 8)]
    with rd._RdApi("k") as api:
        rows, truncated = rd._inventory_rows(api)
    assert len(rows) == 3
    assert truncated is True


def test_list_malformed_json_raises(rd_api):
    rd, backend = rd_api
    backend.fail_list_bad_json = True
    with rd._RdApi("k") as api:
        with pytest.raises(RuntimeError, match="ungültiges JSON"):
            api.list_torrents(0, 100)


def test_list_non_list_json_raises(rd_api):
    rd, backend = rd_api
    backend.fail_list_wrong_shape = True
    with rd._RdApi("k") as api:
        with pytest.raises(RuntimeError, match="unerwartetes Format"):
            api.list_torrents(0, 100)


def test_list_401_and_429(rd_api):
    rd, backend = rd_api
    backend.fail_list_401 = True
    with rd._RdApi("k") as api:
        with pytest.raises(RuntimeError, match="ungültig"):
            api.list_torrents(0, 100)
    backend.fail_list_401 = False
    backend.fail_list_429 = True
    with rd._RdApi("k") as api:
        with pytest.raises(RuntimeError, match="API-Limit"):
            api.list_torrents(0, 100)


@pytest.mark.parametrize(
    "filename,queries,expect",
    [
        ("Example Series 15.m4b", ["Example Series 15"], True),
        ("ExampleSeries15.m4b", ["Example Series 15"], True),
        ("Example.Series.15.m4b", ["Example Series 15"], True),
        ("Example_Series_15.m4b", ["Example Series 15"], True),
        ("ExampleSeriesBook15.m4b", ["Example Series 15"], True),
        ("ExampleSeries015.m4b", ["Example Series 15"], True),
        ("ThePrimalHunter15.m4b", ["The Primal Hunter 15"], True),
        ("TotallyDifferentTale.m4b", ["Example Series 15"], False),
        ("ExampleSeries14.m4b", ["Example Series 15"], False),
        ("PrimalHunter16.m4b", ["The Primal Hunter 15"], False),
    ],
)
def test_compact_filename_summary_filter(filename, queries, expect):
    import rdinventory

    row = {"status": "downloaded", "filename": filename, "original_filename": filename}
    assert rdinventory._matches_summary_for_test(row, queries) is expect