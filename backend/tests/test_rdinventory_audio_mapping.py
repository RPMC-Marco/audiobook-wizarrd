"""RD Inventory: audio/link mapping, supplementary files, collections, and search titles."""
from __future__ import annotations

from pathlib import Path

import pytest

from abw import config, db, dlclients, plugins, scoring, search, torrent, usenet
from test_rdinventory_plugin import PLUGIN_DIR, RdBackend


@pytest.fixture
def rd(monkeypatch, tmp_path):
    import rdinventory

    backend = RdBackend()
    monkeypatch.setenv("ABW_RD_INVENTORY", "1")
    monkeypatch.setenv("ABW_RD_INVENTORY_CACHE_SEC", "0")
    monkeypatch.setattr(config, "TORRENT_COMPLETE_ROOT", tmp_path)
    monkeypatch.setattr(config, "secret", lambda name: "rd-key" if name == "DEBRID_API_KEY" else "")
    monkeypatch.setattr(dlclients, "torrent_client", lambda: "realdebrid")

    import httpx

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
    yield src, backend, rdinventory
    rdinventory.reset_state()
    plugins.reset()


def _audio(path: str, nbytes: int = 10_000_000) -> dict:
    return {"path": path, "selected": 1, "bytes": nbytes}


def _extra(path: str) -> dict:
    return {"path": path, "selected": 1, "bytes": 50_000}


def test_map_single_m4b(rd):
    _, _, rdi = rd
    info = {"files": [_audio("Book.m4b")], "links": ["l1"]}
    pairs, err = rdi._map_audio_links_for_test(info)
    assert err is None and len(pairs) == 1


def test_map_m4b_with_cover_one_link(rd):
    _, _, rdi = rd
    info = {
        "files": [_audio("Beware of Chicken 06.m4b"), _extra("cover.jpg")],
        "links": ["l1"],
    }
    pairs, err = rdi._map_audio_links_for_test(info)
    assert err is None
    assert len(pairs) == 1
    assert pairs[0][0]["path"].endswith(".m4b")


def test_map_m4b_with_equal_links_skips_cover_in_pairs(rd):
    _, _, rdi = rd
    info = {
        "files": [_audio("a.m4b"), _extra("readme.txt"), _extra("cover.jpg")],
        "links": ["l1", "l2", "l3"],
    }
    pairs, err = rdi._map_audio_links_for_test(info)
    assert err is None and len(pairs) == 1


def test_map_multi_mp3_one_book(rd):
    _, _, rdi = rd
    info = {
        "files": [_audio("01.mp3"), _audio("02.mp3"), _audio("03.mp3")],
        "links": ["a", "b", "c"],
    }
    pairs, err = rdi._map_audio_links_for_test(info)
    assert err is None and len(pairs) == 3


def test_map_eight_book_collection(rd):
    _, _, rdi = rd
    files = [_audio(f"Fantasy Series Book {i}.m4b") for i in range(1, 9)]
    info = {
        "filename": "Fantasy Series Books 1-8",
        "original_filename": "Fantasy Series Books 1-8",
        "files": files,
        "links": [f"l{i}" for i in range(1, 9)],
    }
    pairs, err = rdi._map_audio_links_for_test(info)
    assert err is None and len(pairs) == 8


def test_map_multi_audio_one_link_is_archive_candidate(rd):
    _, _, rdi = rd
    info = {"files": [_audio("1.m4b"), _audio("2.m4b")], "links": ["only"]}
    pairs, err = rdi._map_audio_links_for_test(info)
    assert err is None and len(pairs) == 1


def test_map_three_audio_two_links_still_unclear(rd):
    _, _, rdi = rd
    info = {"files": [_audio("1.m4b"), _audio("2.m4b"), _audio("3.m4b")], "links": ["a", "b"]}
    pairs, err = rdi._map_audio_links_for_test(info)
    assert not pairs and err and "fehlender Link" in err


def test_map_extra_link(rd):
    _, _, rdi = rd
    info = {"files": [_audio("solo.m4b")], "links": ["l1", "l2"]}
    pairs, err = rdi._map_audio_links_for_test(info)
    assert not pairs and err and "zusätzliche Links" in err


def test_search_m4b_plus_jpg_hit(rd):
    src, backend, _ = rd
    backend.add(
        "boc6",
        {
            "id": "boc6",
            "status": "downloaded",
            "filename": "Beware of Chicken 6",
            "original_filename": "Beware of Chicken 6",
            "files": [_audio("Beware of Chicken 06.m4b"), _extra("Folder.jpg")],
            "links": ["lnk-audio"],
        },
    )
    hits, errs = src.search(["Beware of Chicken 6"])
    assert not errs or not any("Dateizuordnung" in e for e in errs)
    assert len(hits) == 1
    assert "chicken" in scoring.plain(hits[0]["title"])


def test_search_internal_audio_filename_only(rd):
    src, backend, _ = rd
    backend.add(
        "inner",
        {
            "id": "inner",
            "status": "downloaded",
            "filename": "xyz",
            "original_filename": "xyz",
            "files": [_audio("The Commander Unabridged.m4b")],
            "links": ["lc"],
        },
    )
    hits, _ = src.search(["Commander", "Unabridged"])
    assert len(hits) == 1
    assert "commander" in scoring.plain(hits[0]["title"])


def test_collection_keeps_parent_title(rd):
    src, backend, rdi = rd
    parent = "Awesome Saga Books 1-8 Complete"
    files = [_audio(f"Awesome Saga Book {i}.m4b") for i in range(1, 9)]
    backend.add(
        "box",
        {
            "id": "box",
            "status": "downloaded",
            "filename": parent,
            "original_filename": parent,
            "files": files,
            "links": [f"x{i}" for i in range(8)],
        },
    )
    hits, _ = src.search(["Awesome Saga"])
    assert len(hits) == 1
    assert hits[0]["title"] == parent
    book = {
        "title": "Awesome Saga 3",
        "author": "Author Name",
        "series": "Awesome Saga",
        "sequence": "3",
        "lang": "english",
        "runtime_min": 600,
    }
    scored = scoring.score(book, hits[0], ["Awesome Saga 1", "Awesome Saga 2"])
    assert scored.get("bundle") == [1, 8]


def test_ambiguous_pair_files_error(rd):
    _, _, rdi = rd

    class StubApi:
        def unrestrict_link(self, link: str) -> dict:
            return {"download": f"https://cdn.example/{link}.mp3", "filename": "ok.mp3"}

    info = {"files": [_audio("a.m4b"), _audio("b.m4b")], "links": ["one"]}
    with pytest.raises(RuntimeError, match="keine passende Archivdatei"):
        rdi._pair_files(info, StubApi())


def test_pair_files_m4b_jpg(rd):
    _, _, rdi = rd

    class StubApi:
        def unrestrict_link(self, link: str) -> dict:
            return {
                "download": "https://cdn.example/x.m4b",
                "filename": "Beware of Chicken 06.m4b",
            }

    info = {
        "files": [_audio("Beware of Chicken 06.m4b"), _extra("cover.jpg")],
        "links": ["l1"],
    }
    triples = rdi._pair_files(info, StubApi())
    assert len(triples) == 1
    assert triples[0][0].endswith(".m4b")
    assert triples[0][-1] == "direct"


def test_search_multi_audio_one_link_is_not_mapping_error(rd):
    src, backend, _ = rd
    backend.add(
        "pack",
        {
            "id": "pack",
            "status": "downloaded",
            "filename": "Saga Books 1-2",
            "files": [_audio("Saga 1.m4b"), _audio("Saga 2.m4b")],
            "links": ["one-rar"],
        },
    )
    hits, errs = src.search(["Saga Books"])
    assert len(hits) == 1
    assert not any("Abruf unsicher" in e for e in errs)


def test_search_reports_mapping_error_not_silent(rd):
    src, backend, _ = rd
    backend.add(
        "bad",
        {
            "id": "bad",
            "status": "downloaded",
            "filename": "Two Audio Broken",
            "files": [_audio("1.m4b"), _audio("2.m4b")],
            "links": ["one", "two", "three"],
        },
    )
    hits, errs = src.search(["Two Audio"])
    assert len(hits) == 1
    assert hits[0]["guid"] == "rd:bad"
    assert any("Abruf unsicher" in e and "zusätzliche Links" in e for e in errs)


def test_unsafe_mapping_still_scored_in_guided(rd, monkeypatch):
    _, backend, _ = rd
    db.init()
    bid = db.conn().execute(
        "INSERT INTO book(lang, title, author, owned, runtime_min, sequence) VALUES('en','Two Audio','Author',0,600,'1')"
    ).lastrowid
    backend.add(
        "bad2",
        {
            "status": "downloaded",
            "filename": "Two Audio Broken",
            "files": [_audio("1.m4b"), _audio("2.m4b")],
            "links": ["one", "two", "three"],
        },
    )
    monkeypatch.setattr(usenet, "configured", lambda: False)
    monkeypatch.setattr(torrent, "configured", lambda: False)
    res = search.guided(bid, fresh=True)
    hit = next((r for r in res["results"] if r["source"] == "rdinventory"), None)
    assert hit is not None and "score" in hit
    assert any("Abruf unsicher" in e for e in res["errors"])


def test_duplicate_protection_unchanged(rd):
    src, backend, _ = rd
    db.init()
    bid = db.conn().execute(
        "INSERT INTO book(lang, title, author, owned, runtime_min) VALUES('en','Dup Book','Author',0,600)"
    ).lastrowid
    backend.add(
        "dup",
        {
            "status": "downloaded",
            "filename": "Dup Book",
            "files": [_audio("d.m4b")],
            "links": ["ld"],
        },
    )
    db.conn().execute(
        "INSERT INTO download(book_id, source, release_title, guid, client_id, marker, state, progress, auto, created, updated)"
        " VALUES (?,?,?,?,?,?,?,?,0,0,0)",
        (bid, "rdinventory", "Dup Book", "rd:dup", "dup", "m1", "downloading", 0),
    )
    hits, _ = src.search(["Dup Book"])
    assert len(hits) == 1
    with pytest.raises(ValueError, match="schon"):
        src.submit("rd:dup", "m2")