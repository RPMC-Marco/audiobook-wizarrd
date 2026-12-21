"""Real-Debrid Inventory plugin: mocked API, acquisition flow, safety boundaries."""
from __future__ import annotations

import time
from pathlib import Path

import httpx
import pytest

from abw import config, db, dlclients, importer, plugins, search, torrent, usenet

REPO = Path(__file__).resolve().parents[2]
PLUGIN_DIR = REPO / "plugins"


class RdBackend:
    def __init__(self):
        self.torrents: dict[str, dict] = {}
        self.list_rows: list[dict] = []
        self.calls: list[tuple[str, str]] = []
        self.list_params: list[dict] = []
        self.fail_user = False
        self.fail_list_401 = False
        self.fail_list_429 = False
        self.fail_list_bad_json = False
        self.fail_list_wrong_shape = False

    def add(self, tid: str, info: dict) -> None:
        info = {**info, "id": tid}
        self.torrents[tid] = info
        self.list_rows.append(
            {
                "id": tid,
                "filename": info.get("filename") or info.get("original_filename"),
                "original_filename": info.get("original_filename") or info.get("filename"),
                "status": info.get("status", "downloaded"),
                "bytes": info.get("bytes", 0),
            }
        )

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/rest/1.0"):
            path = path[len("/rest/1.0") :] or "/"
        self.calls.append((request.method, path))
        if path == "/user":
            if self.fail_user:
                return httpx.Response(401)
            return httpx.Response(200, json={"id": 1, "username": "u"})
        if path == "/torrents":
            self.list_params.append(dict(request.url.params))
            if self.fail_list_429:
                return httpx.Response(429)
            if self.fail_list_401:
                return httpx.Response(401)
            if self.fail_list_bad_json:
                return httpx.Response(200, content=b"not-json", headers={"X-Total-Count": "0"})
            if self.fail_list_wrong_shape:
                return httpx.Response(200, json={"torrents": []}, headers={"X-Total-Count": "0"})
            if "offset" in request.url.params:
                return httpx.Response(204)
            limit = int(request.url.params.get("limit", 100))
            page_no = int(request.url.params.get("page", 1))
            start = (page_no - 1) * limit
            chunk = self.list_rows[start : start + limit]
            total = len(self.list_rows)
            if not chunk:
                return httpx.Response(204, headers={"X-Total-Count": str(total)})
            return httpx.Response(200, json=chunk, headers={"X-Total-Count": str(total)})
        if path.startswith("/torrents/info/"):
            tid = path.rsplit("/", 1)[-1]
            info = self.torrents.get(tid)
            if not info:
                return httpx.Response(404)
            return httpx.Response(200, json=info)
        if path == "/unrestrict/link":
            link = request.read().decode() if request.content else ""
            if "link=" in link:
                link = link.split("link=", 1)[1]
            name = "datei.mp3"
            for info in self.torrents.values():
                selected = [f for f in info.get("files") or [] if f.get("selected")]
                paths = [f.get("path") for f in selected]
                lks = info.get("links") or []
                if lks and len(lks) == len(selected):
                    for i, lnk in enumerate(lks):
                        if lnk == link and i < len(paths) and paths[i]:
                            name = Path(paths[i]).name
                            break
                else:
                    audio_i = 0
                    for f in selected:
                        p = f.get("path") or ""
                        if Path(p).suffix.lower() not in {
                            ".m4b",
                            ".m4a",
                            ".mp3",
                            ".flac",
                            ".ogg",
                            ".opus",
                            ".aac",
                            ".wma",
                            ".mp4",
                        }:
                            continue
                        if audio_i < len(lks) and lks[audio_i] == link:
                            name = Path(p).name
                            break
                        audio_i += 1
            return httpx.Response(200, json={"download": f"https://cdn.example/{link[-8:]}/file.mp3", "filename": name})
        if path.startswith("/torrents/add") or "selectFiles" in path or path.startswith("/torrents/delete"):
            pytest.fail(f"forbidden RD call {request.method} {path}")
        return httpx.Response(404)


@pytest.fixture
def rd(monkeypatch, tmp_path):
    import rdinventory

    backend = RdBackend()
    monkeypatch.delenv("ABW_RD_INVENTORY", raising=False)
    monkeypatch.setenv("ABW_RD_INVENTORY", "1")
    monkeypatch.setenv("ABW_RD_INVENTORY_CACHE_SEC", "0")
    monkeypatch.setattr(config, "TORRENT_COMPLETE_ROOT", tmp_path)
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

    plugins.reset()
    plugins.load(str(PLUGIN_DIR))
    rdinventory.reset_state()
    src = plugins.get("rdinventory")
    assert src
    yield src, backend, rdinventory, tmp_path
    rdinventory.reset_state()
    plugins.reset()


def _audio_file(path: str, nbytes: int = 50_000_000) -> dict:
    return {"path": path, "selected": 1, "bytes": nbytes}


def test_disabled_without_env(monkeypatch, tmp_path):
    monkeypatch.delenv("ABW_RD_INVENTORY", raising=False)
    monkeypatch.setattr(config, "secret", lambda n: "k" if n == "DEBRID_API_KEY" else "")
    monkeypatch.setattr(dlclients, "torrent_client", lambda: "realdebrid")
    plugins.reset()
    plugins.load(str(PLUGIN_DIR))
    src = plugins.get("rdinventory")
    assert src and not src.configured()


def test_registration_and_diagnose(rd):
    src, backend, mod, _ = rd
    assert src.key == "rdinventory" and src.name == "Real-Debrid Inventory"
    assert mod._enabled() is True
    row = src.diagnose()[0]
    assert row[0] == "Real-Debrid Inventory" and row[1] is True


def test_can_start_and_plugin_only_scheduler(rd, monkeypatch):
    src, backend, _, _ = rd
    assert src.can_start() is True
    monkeypatch.setattr(usenet, "configured", lambda: False)
    monkeypatch.setattr(torrent, "configured", lambda: False)
    assert search.can_start() is True


def test_search_skips_incomplete_and_non_audio(rd):
    src, backend, _, _ = rd
    backend.add(
        "1",
        {
            "status": "downloading",
            "filename": "Half a King Joe Abercrombie",
            "files": [_audio_file("a.m4b")],
            "links": ["l1"],
        },
    )
    backend.add(
        "2",
        {
            "status": "downloaded",
            "filename": "Some Movie",
            "files": [{"path": "m.mkv", "selected": 1, "bytes": 1}],
            "links": ["l2"],
        },
    )
    backend.add(
        "3",
        {
            "status": "downloaded",
            "filename": "Joe Abercrombie - Half a King",
            "original_filename": "Joe Abercrombie - Half a King",
            "files": [_audio_file("Half a King.m4b")],
            "links": ["link-audio"],
            "bytes": 50_000_000,
        },
    )
    hits, errs = src.search(["Half a King", "Abercrombie"])
    assert not errs
    assert len(hits) == 1
    assert hits[0]["guid"] == "rd:3"
    assert hits[0]["source"] == "rdinventory"
    assert hits[0]["indexer"] == "Real-Debrid"
    assert "seeders" not in hits[0]


def test_pagination_and_cap(rd, monkeypatch):
    src, backend, mod, _ = rd
    monkeypatch.setenv("ABW_RD_INVENTORY_MAX", "150")
    monkeypatch.setenv("ABW_RD_INVENTORY_PAGE_LIMIT", "50")
    mod.reset_state()
    for i in range(200):
        backend.add(
            str(i),
            {
                "status": "downloaded",
                "filename": f"Book Series {i} Test Author",
                "files": [_audio_file(f"{i}.m4b", 1_000)],
                "links": [f"lnk{i}"],
            },
        )
    hits, errs = src.search(["Book Series"])
    assert errs and any("ersten" in e for e in errs)
    assert hits


def test_list_detail_schema_mismatch_filtered(rd):
    src, backend, _, _ = rd
    backend.list_rows.append(
        {"id": "9", "filename": "Joe Abercrombie Broken Empire", "original_filename": "Broken Empire", "status": "downloaded"}
    )
    backend.torrents["9"] = {
        "id": "9",
        "status": "downloaded",
        "filename": "Joe Abercrombie Broken Empire",
        "files": [_audio_file("a.m4b"), _audio_file("b.m4b")],
        "links": ["one", "two", "three"],
    }
    hits, errs = src.search(["Broken Empire"])
    assert len(hits) == 1 and hits[0]["guid"] == "rd:9"
    assert any("Abruf unsicher" in e for e in errs)


def test_api_errors(rd):
    src, backend, _, _ = rd
    backend.fail_list_429 = True
    _, errs = src.search(["anything"])
    assert any("Limit" in e for e in errs)


def test_cache_reuse(rd, monkeypatch):
    src, backend, mod, _ = rd
    monkeypatch.setenv("ABW_RD_INVENTORY_CACHE_SEC", "60")
    mod.reset_state()
    backend.add(
        "7",
        {"status": "downloaded", "filename": "Cache Test Title", "files": [_audio_file("c.m4b")], "links": ["l"]},
    )
    src.search(["Cache Test"])
    n1 = sum(1 for m, p in backend.calls if p == "/torrents")
    src.search(["Other Query"])
    n2 = sum(1 for m, p in backend.calls if p == "/torrents")
    assert n2 == n1


def test_guided_grab_and_track(rd, monkeypatch, tmp_path):
    src, backend, mod, root = rd
    db.init()
    monkeypatch.setattr(usenet, "configured", lambda: False)
    monkeypatch.setattr(torrent, "configured", lambda: False)
    bid = db.conn().execute(
        "INSERT INTO book(lang, title, author, owned) VALUES('en','Half a King','Joe Abercrombie',0)"
    ).lastrowid
    backend.add(
        "42",
        {
            "status": "downloaded",
            "filename": "Joe Abercrombie - Half a King",
            "files": [_audio_file("Half.m4b")],
            "links": ["lnk42"],
            "bytes": 40_000_000,
        },
    )

    def dl_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 5000)

    real_client = httpx.Client

    def client_factory(*args, **kwargs):
        base = kwargs.get("base_url") or ""
        if isinstance(base, str) and base.startswith("https://api.real-debrid.com"):
            kw = {k: v for k, v in kwargs.items() if k != "transport"}
            return real_client(transport=httpx.MockTransport(backend.handler), **kw)
        return real_client(transport=httpx.MockTransport(dl_handler), timeout=kwargs.get("timeout"), follow_redirects=True)

    monkeypatch.setattr(mod.httpx, "Client", client_factory)

    res = search.guided(bid, fresh=True)
    assert any(s["key"] == "rdinventory" and s["active"] for s in res["sources"])
    hit = next(r for r in res["results"] if r["source"] == "rdinventory")
    did = search.grab(bid, hit)
    row = db.conn().execute("SELECT source, client_id, guid FROM download WHERE id=?", (did,)).fetchone()
    assert row["source"] == "rdinventory" and row["client_id"] == "42" and row["guid"] == "rd:42"

    dup_bid = db.conn().execute(
        "INSERT INTO book(lang, title, author, owned) VALUES('en','Half a King dup','Joe Abercrombie',0)"
    ).lastrowid
    with pytest.raises(ValueError, match="schon"):
        search.grab(dup_bid, hit)

    dl_row = db.conn().execute("SELECT marker FROM download WHERE id=?", (did,)).fetchone()
    st = src.status([{"id": did, "client_id": "42", "marker": dl_row["marker"]}])
    for _ in range(80):
        if st[did].get("state") == "arrived":
            break
        time.sleep(0.05)
        st = src.status([{"id": did, "client_id": "42", "marker": dl_row["marker"]}])
    assert (root / dl_row["marker"] / ".abw-fertig").is_file()
    assert importer.source_root("rdinventory") == config.TORRENT_COMPLETE_ROOT


def test_submit_rejects_existing_download_row(rd):
    src, backend, mod, _ = rd
    backend.add(
        "99",
        {"status": "downloaded", "filename": "Race Book", "files": [_audio_file("r.m4b")], "links": ["lk"]},
    )
    guid = "rd:99"
    src.refresh(guid)
    assert src.submit(guid, "abw-race") == "99"
    db.init()
    bid = db.conn().execute("INSERT INTO book(lang, title, author, owned) VALUES('en','x','y',0)").lastrowid
    db.conn().execute(
        "INSERT INTO download(book_id, source, release_title, guid, client_id, marker, state, progress, auto, created, updated)"
        " VALUES(?,'rdinventory','Race Book',?,?,?,'downloading',0,0,0,0)",
        (bid, guid, "99", "abw-race"),
    )
    with pytest.raises(ValueError, match="schon"):
        src.submit(guid, "abw-other")


def test_unsafe_paths_on_fetch(rd, monkeypatch, tmp_path):
    src, backend, mod, root = rd
    marker = "abw-safe"
    pairs = [("../evil.mp3", "https://cdn/x"), ("deep/sub/a.mp3", "https://cdn/y")]

    def dl_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"abc")

    real_client = httpx.Client

    def client_factory(*args, **kwargs):
        base = kwargs.get("base_url") or ""
        if isinstance(base, str) and base.startswith("https://api.real-debrid.com"):
            kw = {k: v for k, v in kwargs.items() if k != "transport"}
            return real_client(transport=httpx.MockTransport(backend.handler), **kw)
        return real_client(transport=httpx.MockTransport(dl_handler), timeout=kwargs.get("timeout"), follow_redirects=True)

    monkeypatch.setattr(mod.httpx, "Client", client_factory)
    mod._local(root, marker, pairs, sum(len(p[1]) for p in pairs) or 1)
    for _ in range(60):
        if (root / marker / ".abw-fertig").is_file():
            break
        time.sleep(0.05)
    assert (root / marker / "evil.mp3").is_file()
    assert (root / marker / "deep" / "sub" / "a.mp3").is_file()
    assert not (root / "evil.mp3").exists()


def test_no_mutating_rd_endpoints(rd):
    src, backend, _, _ = rd
    backend.add(
        "55",
        {"status": "downloaded", "filename": "Mutate Check Book", "files": [_audio_file("m.m4b")], "links": ["l55"]},
    )
    src.search(["Mutate Check"])
    src.refresh("rd:55")
    src.submit("rd:55", "abw-55")
    for _method, path in backend.calls:
        assert "addMagnet" not in path and "selectFiles" not in path and "/delete" not in path


def test_inventory_search_and_grab_are_admin_api_paths():
    from abw import api

    assert not api.USER_READ.match("/api/books/1/search")
    assert not api.USER_WRITE.match("/api/books/1/grab")


def test_missing_credentials(monkeypatch, tmp_path):
    monkeypatch.setenv("ABW_RD_INVENTORY", "1")
    monkeypatch.setattr(config, "secret", lambda n: "")
    monkeypatch.setattr(dlclients, "torrent_client", lambda: "realdebrid")
    plugins.reset()
    plugins.load(str(PLUGIN_DIR))
    src = plugins.get("rdinventory")
    assert src and not src.configured()
    plugins.reset()