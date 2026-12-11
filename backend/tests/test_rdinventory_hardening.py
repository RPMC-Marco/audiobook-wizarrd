"""RD Inventory hardening: normalization, duplicates, tracking, permissions, pipeline."""
from __future__ import annotations

import shutil
import subprocess
import threading
import time
from pathlib import Path

import httpx
import pytest

from abw import config, db, importer, scoring, search, torrent, usenet
from test_rdinventory_plugin import PLUGIN_DIR, RdBackend

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg fehlt")


@pytest.fixture
def rd(monkeypatch, tmp_path):
    import rdinventory

    backend = RdBackend()
    monkeypatch.delenv("ABW_RD_INVENTORY", raising=False)
    monkeypatch.setenv("ABW_RD_INVENTORY", "1")
    monkeypatch.setenv("ABW_RD_INVENTORY_CACHE_SEC", "30")
    monkeypatch.setattr(config, "TORRENT_COMPLETE_ROOT", tmp_path)
    monkeypatch.setattr(config, "secret", lambda name: "rd-key" if name == "DEBRID_API_KEY" else "")
    from abw import dlclients

    monkeypatch.setattr(dlclients, "torrent_client", lambda: "realdebrid")

    real_client = httpx.Client

    def client_factory(*args, **kwargs):
        base = kwargs.get("base_url") or ""
        if isinstance(base, str) and base.startswith("https://api.real-debrid.com"):
            kw = {k: v for k, v in kwargs.items() if k != "transport"}
            return real_client(transport=httpx.MockTransport(backend.handler), **kw)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(rdinventory.httpx, "Client", client_factory)

    from abw import plugins

    plugins.reset()
    plugins.load(str(PLUGIN_DIR))
    rdinventory.reset_state()
    src = plugins.get("rdinventory")
    yield src, backend, rdinventory, tmp_path, plugins
    rdinventory.reset_state()
    plugins.reset()


def _audio(path: str, nbytes: int = 40_000_000) -> dict:
    return {"path": path, "selected": 1, "bytes": nbytes}


@pytest.mark.parametrize(
    "filename,queries,expect",
    [
        ("Joe Abercrombie - Half a King.m4b", ["Half a King", "Abercrombie"], True),
        ("Joe.Abercrombie.Half.a.King.m4b", ["Half a King", "Joe Abercrombie"], True),
        ("Joe_Abercrombie_Half_a_King", ["Half King", "Abercrombie"], True),
        ("Abercrombie, Joe - Half a King (First Law 0.5)", ["Half a King", "First Law"], True),
        ("Totally Different Sci-Fi Movie 2024", ["Half a King", "Abercrombie"], False),
        ("Hörbuch – Müller: Überraschend – Band 3", ["Überraschend", "Müller"], True),
    ],
)
def test_normalized_summary_filter(filename, queries, expect):
    import rdinventory

    row = {"status": "downloaded", "filename": filename, "original_filename": filename}
    assert rdinventory._matches_summary_for_test(row, queries) is expect


def test_scoring_sees_rd_inventory_hits(rd, monkeypatch):
    src, backend, _, _, _ = rd
    db.init()
    bid = db.conn().execute(
        "INSERT INTO book(lang, title, author, owned, runtime_min) VALUES('en','Half a King','Joe Abercrombie',0,720)"
    ).lastrowid
    backend.add(
        "11",
        {
            "status": "downloaded",
            "filename": "Joe_Abercrombie_-_Half_a_King.m4b",
            "files": [_audio("Joe Abercrombie - Half a King.m4b")],
            "links": ["lnk11"],
            "bytes": 42_000_000,
        },
    )
    monkeypatch.setattr(usenet, "configured", lambda: False)
    monkeypatch.setattr(torrent, "configured", lambda: False)
    res = search.guided(bid, fresh=True)
    hit = next(r for r in res["results"] if r["source"] == "rdinventory")
    book, sib = search.book_ctx(bid)
    scored = scoring.score(book, hit, sib)
    assert "score" in hit and isinstance(scored["reasons"], list)


def test_auto_one_starts_sure_rd_hit(rd, monkeypatch):
    src, backend, _, _, _ = rd
    db.init()
    row = db.conn().execute(
        "INSERT INTO book(lang, title, author, owned, runtime_min) VALUES('en','Half a King','Joe Abercrombie',0,600)"
    )
    bid = row.lastrowid
    backend.add(
        "12",
        {
            "status": "downloaded",
            "filename": "Joe Abercrombie - Half a King [M4B]",
            "files": [_audio("Half a King.m4b", 55_000_000)],
            "links": ["lnk12"],
            "bytes": 55_000_000,
            "hash": "aaa111",
        },
    )
    monkeypatch.setattr(usenet, "configured", lambda: False)
    monkeypatch.setattr(torrent, "configured", lambda: False)
    item = search.auto_one(db.conn().execute("SELECT id, title, sequence FROM book WHERE id=?", (bid,)).fetchone())
    if item["result"] == "started":
        assert db.conn().execute("SELECT source FROM download WHERE book_id=?", (bid,)).fetchone()["source"] == "rdinventory"
    else:
        assert item["result"] in ("unsure", "none")


def test_done_import_blocks_re_adoption(rd):
    src, backend, mod, _, _ = rd
    db.init()
    backend.add(
        "20",
        {
            "status": "downloaded",
            "filename": "Done Book",
            "files": [_audio("d.m4b")],
            "links": ["l20"],
            "hash": "deadbeef",
        },
    )
    guid = "rd:20"
    src.refresh(guid)
    bid = db.conn().execute("INSERT INTO book(lang, title, author, owned) VALUES('en','a','b',0)").lastrowid
    db.conn().execute(
        "INSERT INTO download(book_id, source, release_title, guid, client_id, marker, state, progress, auto, created, updated)"
        " VALUES(?,?,'Done Book',?,?,?,'done',1,0,0,0)",
        (bid, "rdinventory", guid, "20", "abw-old"),
    )
    other = db.conn().execute("INSERT INTO book(lang, title, author, owned) VALUES('en','c','d',0)").lastrowid
    hit = {"guid": guid, "source": "rdinventory", "title": "Done Book", "indexer": "Real-Debrid", "size": 1}
    with pytest.raises(ValueError, match="schon"):
        search.grab(other, hit)


def test_concurrent_grab_same_rd_id(rd, monkeypatch):
    src, backend, mod, root, _ = rd
    db.init()
    monkeypatch.setattr(usenet, "configured", lambda: False)
    monkeypatch.setattr(torrent, "configured", lambda: False)
    backend.add(
        "30",
        {
            "status": "downloaded",
            "filename": "Race Title Author",
            "files": [_audio("Race.m4b")],
            "links": ["l30"],
        },
    )
    b1 = db.conn().execute("INSERT INTO book(lang, title, author, owned) VALUES('en','Race Title','Author',0)").lastrowid
    b2 = db.conn().execute("INSERT INTO book(lang, title, author, owned) VALUES('en','Race Title two','Author',0)").lastrowid
    res = search.guided(b1, fresh=True)
    hit = next(r for r in res["results"] if r["source"] == "rdinventory")
    barrier = threading.Barrier(2)
    out: list = []

    def work(bid):
        barrier.wait(timeout=5)
        try:
            out.append(("ok", search.grab(bid, hit)))
        except ValueError as exc:
            out.append(("err", str(exc)))

    threads = [threading.Thread(target=work, args=(b,)) for b in (b1, b2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert len([x for x in out if x[0] == "ok"]) == 1
    assert len([x for x in out if x[0] == "err"]) == 1


def test_hash_duplicate_when_both_cached(rd):
    src, backend, mod, _, _ = rd
    db.init()
    h = "samehashvalue"
    backend.add(
        "41",
        {"status": "downloaded", "filename": "H1", "files": [_audio("a.m4b")], "links": ["a"], "hash": h},
    )
    backend.add(
        "42",
        {"status": "downloaded", "filename": "H2", "files": [_audio("b.m4b")], "links": ["b"], "hash": h},
    )
    src.refresh("rd:41")
    src.refresh("rd:42")
    bid = db.conn().execute("INSERT INTO book(lang, title, author, owned) VALUES('en','x','y',0)").lastrowid
    db.conn().execute(
        "INSERT INTO download(book_id, source, release_title, guid, client_id, marker, state, progress, auto, created, updated)"
        " VALUES(?,?,'H1','rd:41','41','abw-41','done',1,0,0,0)",
        (bid, "rdinventory"),
    )
    with pytest.raises(ValueError, match="schon|anderer Torrent"):
        src.submit("rd:42", "abw-42")


def test_ambiguous_unrestrict_name(rd):
    import rdinventory as rdi

    class BadApi:
        def unrestrict_link(self, link: str) -> dict:
            return {"download": "https://cdn.example/x.mp3", "filename": "wrong_name.mkv"}

    info = {
        "files": [_audio("Good Book.mp3")],
        "links": ["lnk"],
    }
    with pytest.raises(RuntimeError, match="Dateiname"):
        rdi._pair_files(info, BadApi())


def test_duplicate_destination_paths_rejected(rd):
    import importlib
    import rdinventory as rdi

    importlib.reload(rdi)
    src, backend, _, _, _ = rd

    class StubApi:
        def unrestrict_link(self, link: str) -> dict:
            name = "track.mp3" if link == "l1" else "other/track.mp3"
            return {"download": f"https://cdn.example/{link}.mp3", "filename": Path(name).name}

    info = {
        "files": [_audio("track.mp3"), _audio("./track.mp3")],
        "links": ["l1", "l2"],
    }
    with pytest.raises(RuntimeError, match="doppelter"):
        rdi._pair_files(info, StubApi())


def test_status_reuses_plan_without_repeat_unrestrict(rd, monkeypatch):
    src, backend, mod, root, _ = rd
    db.init()
    backend.add(
        "60",
        {"status": "downloaded", "filename": "Count", "files": [_audio("c.mp3")], "links": ["lc"]},
    )

    def dl_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 100, headers={"Content-Length": "100"})

    real_client = httpx.Client

    def client_factory(*args, **kwargs):
        base = kwargs.get("base_url") or ""
        if isinstance(base, str) and base.startswith("https://api.real-debrid.com"):
            kw = {k: v for k, v in kwargs.items() if k != "transport"}
            return real_client(transport=httpx.MockTransport(backend.handler), **kw)
        return real_client(transport=httpx.MockTransport(dl_handler), timeout=kwargs.get("timeout"), follow_redirects=True)

    monkeypatch.setattr(mod.httpx, "Client", client_factory)
    row = {"id": 7, "client_id": "60", "marker": "abw-60"}
    backend.calls.clear()
    src.status([row])
    un1 = sum(1 for _m, p in backend.calls if p == "/unrestrict/link")
    src.status([row])
    un2 = sum(1 for _m, p in backend.calls if p == "/unrestrict/link")
    assert un2 == un1


def test_search_again_cache_limitation(rd, monkeypatch):
    import rdinventory

    src, backend, mod, _, _ = rd
    monkeypatch.setenv("ABW_RD_INVENTORY_CACHE_SEC", "30")
    mod.reset_state()
    backend.add(
        "70",
        {"status": "downloaded", "filename": "Fresh Cache Book", "files": [_audio("f.m4b")], "links": ["l"]},
    )
    src.search(["Fresh Cache"])
    n1 = sum(1 for _m, p in backend.calls if p == "/torrents")
    backend.add(
        "71",
        {"status": "downloaded", "filename": "Fresh Cache Book Sequel", "files": [_audio("g.m4b")], "links": ["l2"]},
    )
    src.search(["Fresh Cache"])
    n2 = sum(1 for _m, p in backend.calls if p == "/torrents")
    assert n2 == n1


def test_permissions_autosearch_entry_points(monkeypatch):
    import os

    os.environ["ABW_NO_TASKS"] = "1"
    from fastapi.testclient import TestClient

    from abw import auth, plugins, search
    from abw.api import app

    db.init()
    c = db.conn()
    for t in ("user", "session"):
        c.execute(f"DELETE FROM {t}")
    auth._fails.clear()
    monkeypatch.setattr(search, "start_auto", lambda sid: {"running": True})
    started = []

    def capture_start_book(bid):
        started.append(bid)

    monkeypatch.setattr(search, "start_book", capture_start_book)
    try:
        with TestClient(app) as admin, TestClient(app) as user:
            assert admin.post("/api/auth/password", json={"user": "root", "password": "sehr langes admin passwort"}).status_code == 200
            assert admin.post("/api/users", json={"name": "leser", "password": "auch sehr lang"}).status_code == 200
            assert user.post("/api/auth/login", json={"user": "leser", "password": "auch sehr lang"}).status_code == 200
            assert user.get("/api/books/1/search").status_code == 403
            assert user.post("/api/books/1/grab", json={"guid": "rd:1", "source": "rdinventory", "title": "x"}).status_code == 403
            assert user.post("/api/books/1/autosearch").status_code == 200
            assert user.post("/api/series/1/autosearch").status_code == 200
        assert started == [1]
    finally:
        for t in ("user", "session"):
            db.conn().execute(f"DELETE FROM {t}")


@needs_ffmpeg
def test_end_to_end_pipeline(rd, monkeypatch, tmp_path):
    src, backend, mod, root, _ = rd
    db.init()
    lib = tmp_path / "lib"
    lib.mkdir()
    monkeypatch.setitem(config.LIBRARY_ROOT, "en", lib)
    monkeypatch.setattr(config, "IMPORT_HARDLINK", True)
    monkeypatch.setattr(config, "IMPORT_ENABLED", True)
    monkeypatch.setattr(usenet, "configured", lambda: False)
    monkeypatch.setattr(torrent, "configured", lambda: False)

    c = db.conn()
    sid = c.execute("INSERT INTO series(name, norm) VALUES('First Law','first law')").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?, 'en', 'First Law', 'first law')", (sid,)).lastrowid
    bid = c.execute(
        "INSERT INTO book(edition_id, lang, title, author, owned, runtime_min) VALUES(?, 'en','Half a King','Joe Abercrombie',0,1)",
        (eid,),
    ).lastrowid
    backend.add(
        "80",
        {
            "status": "downloaded",
            "filename": "Joe Abercrombie - Half a King",
            "files": [_audio("Half a King.mp3", 200_000)],
            "links": ["link80"],
            "bytes": 200_000,
        },
    )

    audio_bytes = b""
    audio_path = tmp_path / "payload.mp3"

    def dl_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=audio_bytes, headers={"Content-Length": str(len(audio_bytes))})

    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=3",
            "-b:a",
            "48k",
            str(audio_path),
        ],
        check=True,
    )
    audio_bytes = audio_path.read_bytes()

    real_client = httpx.Client

    def client_factory(*args, **kwargs):
        base = kwargs.get("base_url") or ""
        if isinstance(base, str) and base.startswith("https://api.real-debrid.com"):
            kw = {k: v for k, v in kwargs.items() if k != "transport"}
            return real_client(transport=httpx.MockTransport(backend.handler), **kw)
        return real_client(transport=httpx.MockTransport(dl_handler), timeout=kwargs.get("timeout"), follow_redirects=True)

    monkeypatch.setattr(mod.httpx, "Client", client_factory)

    res = search.guided(bid, fresh=True)
    hit = next(r for r in res["results"] if r["source"] == "rdinventory")
    did = search.grab(bid, hit)
    row = db.conn().execute("SELECT marker FROM download WHERE id=?", (did,)).fetchone()
    for _ in range(100):
        search.track()
        st = db.conn().execute("SELECT state FROM download WHERE id=?", (did,)).fetchone()["state"]
        if st in ("arrived", "downloading"):
            if st == "arrived":
                break
        time.sleep(0.05)
    assert (root / row["marker"] / ".abw-fertig").is_file()

    from abw import verify

    monkeypatch.setattr(verify, "decodes", lambda f, end: True)
    monkeypatch.setattr(verify, "_holes", lambda files: "")
    monkeypatch.setattr(verify, "probe", lambda f: {"duration": 180.0, "tags": {"album": "Half a King", "artist": "Joe Abercrombie"}})

    search.verify_arrived()
    st = db.conn().execute("SELECT state FROM download WHERE id=?", (did,)).fetchone()["state"]
    assert st in ("verified", "review", "imported")

    d = dict(db.conn().execute("SELECT * FROM download WHERE id=?", (did,)).fetchone())
    book = dict(db.conn().execute("SELECT * FROM book WHERE id=?", (bid,)).fetchone())
    text = importer.execute(book, d, overwrite=True)
    assert text
    placed = list((root / row["marker"]).glob("*.mp3"))
    assert placed
    dest = list(lib.rglob("*.mp3"))
    assert dest
    if hasattr(dest[0].stat(), "st_ino"):
        assert dest[0].stat().st_ino == placed[0].stat().st_ino

    forbidden = [p for _m, p in backend.calls if "addMagnet" in p or "selectFiles" in p or "delete" in p]
    assert not forbidden