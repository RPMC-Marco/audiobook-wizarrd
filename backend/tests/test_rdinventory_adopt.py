"""RD Inventory adopt lock: skip reuse vs active/filed/rejected torrents."""
from __future__ import annotations

import threading

import pytest

from abw import db
from test_rdinventory_plugin import _audio_file  # noqa: F401

pytest_plugins = ["test_rdinventory_plugin"]


def _book(title="Ice World", seq="16"):
    return db.conn().execute(
        "INSERT INTO book(lang, title, author, sequence, owned) VALUES('en',?, 'B.V. Larson', ?, 0)",
        (title, seq),
    ).lastrowid


def _dl(book_id, guid, state, *, client_id=None, bundle=None, parent_id=None, error=None, checks=None, source="rdinventory"):
    tid = (guid or "").removeprefix("rd:") if client_id is None and state in ("queued", "downloading", "split") else client_id
    c = db.conn()
    return c.execute(
        "INSERT INTO download(book_id, source, release_title, guid, client_id, marker, state, progress, auto, created, updated, bundle, parent_id, error, checks)"
        " VALUES(?,?,?,?,?,?,?,?,0,'2026','2026',?,?,?,?)",
        (
            book_id,
            source,
            "Ice World Undying Mercenaries, Book 16",
            guid,
            tid,
            f"abw-{book_id}-deadbeef",
            state,
            1 if state in ("split", "done", "rejected", "failed") else 0,
            bundle,
            parent_id,
            error,
            checks,
        ),
    ).lastrowid


@pytest.fixture
def adopt(rd):
    src, backend, mod, tmp = rd
    db.init()
    c = db.conn()
    c.execute("DELETE FROM download")
    c.execute("DELETE FROM book")
    mod.reset_state()
    guid = "rd:CDLXWATA7GLOE"
    backend.add(
        "CDLXWATA7GLOE",
        {
            "status": "downloaded",
            "filename": "Ice World Undying Mercenaries, Book 16",
            "files": [_audio_file("Ice World.m4b")],
            "links": ["ice"],
            "hash": "abc",
        },
    )
    src.refresh(guid)
    return src, mod, guid


def test_ice_world_skipped_split_child_may_adopt(adopt):
    src, mod, guid = adopt
    rebel = _book("Rebel World", "22")
    ice = _book("Ice World", "16")
    owned = _book("Green World", "15")
    parent = _dl(rebel, guid, "split", client_id="CDLXWATA7GLOE", bundle="[12, 26]")
    _dl(owned, guid, "rejected", parent_id=parent, error="Nicht besser als das Buch im Bestand")
    assert mod._adopt_block_reason("CDLXWATA7GLOE", guid, ice) is None
    assert src.submit(guid, f"abw-{ice}-abcd1234") == "CDLXWATA7GLOE"
    hit = {"guid": guid, "verdict": "unsicher", "score": 65, "reasons": [{"points": 40, "text": "Titel passt"}]}
    src.mark_hit(ice, hit)
    assert hit["verdict"] == "unsicher" and hit["score"] == 65
    assert not hit.get("adopt_blocked")


def test_partial_collection_blocks_filed_child_allows_skip(adopt):
    src, mod, guid = adopt
    host = _book("Steel World", "1")
    filed = _book("Machine World", "4")
    skipped = _book("Dust World", "2")
    parent = _dl(host, guid, "split", client_id="CDLXWATA7GLOE", bundle="[1, 21]")
    _dl(filed, guid, "done", parent_id=parent)
    assert "abgelegt" in (mod._adopt_block_reason("CDLXWATA7GLOE", guid, filed) or "")
    with pytest.raises(ValueError, match="abgelegt"):
        src.submit(guid, f"abw-{filed}-abcd1234")
    assert mod._adopt_block_reason("CDLXWATA7GLOE", guid, skipped) is None
    src.submit(guid, f"abw-{skipped}-abcd1234")


def test_rejected_child_stays_blocked(adopt):
    src, mod, guid = adopt
    host = _book("Steel World", "1")
    ice = _book("Ice World", "16")
    parent = _dl(host, guid, "split", client_id="CDLXWATA7GLOE", bundle="[1, 21]")
    _dl(ice, guid, "rejected", parent_id=parent, error="Von Hand verworfen")
    why = mod._adopt_block_reason("CDLXWATA7GLOE", guid, ice)
    assert why and "verworfen" in why
    with pytest.raises(ValueError, match="verworfen"):
        src.submit(guid, f"abw-{ice}-abcd1234")
    hit = {"guid": guid, "verdict": "unsicher", "score": 65, "reasons": []}
    src.mark_hit(ice, hit)
    assert hit["verdict"] == "verworfen" and hit.get("adopt_blocked")


def test_active_download_blocks_other_books(adopt):
    src, mod, guid = adopt
    a = _book("A", "1")
    b = _book("B", "2")
    _dl(a, guid, "downloading", client_id="CDLXWATA7GLOE")
    assert mod._adopt_block_reason("CDLXWATA7GLOE", guid, b)
    with pytest.raises(ValueError, match="verwendet"):
        src.submit(guid, f"abw-{b}-abcd1234")


def test_concurrent_reservation_blocks_second_marker(adopt):
    src, mod, guid = adopt
    a = _book("A", "1")
    b = _book("B", "2")
    src.submit(guid, f"abw-{a}-aaaa1111")
    with pytest.raises(ValueError, match="reserviert"):
        src.submit(guid, f"abw-{b}-bbbb2222")


def test_successful_single_import_blocks_other_books(adopt):
    src, mod, guid = adopt
    owned = _book("Ice World", "16")
    other = _book("Rebel World", "22")
    _dl(owned, guid, "done", client_id="CDLXWATA7GLOE")
    why = mod._adopt_block_reason("CDLXWATA7GLOE", guid, other)
    assert why and "verwendet" in why
    with pytest.raises(ValueError, match="verwendet"):
        src.submit(guid, f"abw-{other}-abcd1234")
    assert "abgelegt" in (mod._adopt_block_reason("CDLXWATA7GLOE", guid, owned) or "")


def test_technical_failure_allows_manual_retry(adopt):
    src, mod, guid = adopt
    ice = _book("Ice World", "16")
    _dl(ice, guid, "failed", client_id="CDLXWATA7GLOE", error="Real-Debrid Inventory: Verbindung fehlgeschlagen", checks=None)
    assert mod._adopt_block_reason("CDLXWATA7GLOE", guid, ice) is None
    assert src.submit(guid, f"abw-{ice}-abcd1234") == "CDLXWATA7GLOE"


def test_verification_failure_does_not_count_as_technical(adopt):
    src, mod, guid = adopt
    ice = _book("Ice World", "16")
    _dl(
        ice,
        guid,
        "failed",
        client_id="CDLXWATA7GLOE",
        error="Laufzeit passt nicht",
        checks='[{"name":"Laufzeit","status":"fail"}]',
    )
    assert "verworfen" in (mod._adopt_block_reason("CDLXWATA7GLOE", guid, ice) or "")
    with pytest.raises(ValueError, match="verworfen"):
        src.submit(guid, f"abw-{ice}-abcd1234")


def test_concurrent_threads_one_winner(adopt):
    src, mod, guid = adopt
    a = _book("A", "1")
    b = _book("B", "2")
    errors = []

    def go(bid):
        try:
            src.submit(guid, f"abw-{bid}-abcd1234")
        except ValueError as exc:
            errors.append(str(exc))

    t1 = threading.Thread(target=go, args=(a,))
    t2 = threading.Thread(target=go, args=(b,))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert len(errors) == 1
