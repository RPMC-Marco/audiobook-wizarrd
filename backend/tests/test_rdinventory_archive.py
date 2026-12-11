"""RD Inventory: RAR/ZIP extraction, path safety, size checks, cleanup."""
from __future__ import annotations

import io
import shutil
import struct
import zipfile
import zlib
from pathlib import Path

import pytest

from abw import config, dlclients, plugins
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
    yield src, backend, rdinventory, tmp_path
    rdinventory.reset_state()
    plugins.reset()


def _audio(path: str, nbytes: int) -> dict:
    return {"path": path, "selected": 1, "bytes": nbytes}


def _extra(path: str, nbytes: int = 100) -> dict:
    return {"path": path, "selected": 1, "bytes": nbytes}


def _rar4_store(members: dict[str, bytes]) -> bytes:
    """Minimal RAR 2.0/4 stored archive for unar/lsar tests (not a general RAR writer)."""
    def hdr_crc(payload: bytes) -> bytes:
        return struct.pack("<H", zlib.crc32(payload) & 0xFFFF)

    out = bytearray(b"Rar!\x1a\x07\x00")
    main = struct.pack("<BHH", 0x73, 0, 13) + b"\x00" * 6
    out += hdr_crc(main) + main
    for name, data in members.items():
        name_b = name.replace("\\", "/").encode("utf-8")
        body = struct.pack(
            "<BHHI I B I I B B H I",
            0x74,
            0x8000,
            32 + len(name_b),
            len(data),
            len(data),
            2,
            zlib.crc32(data) & 0xFFFFFFFF,
            0,
            20,
            0x30,
            len(name_b),
            0x20,
        ) + name_b
        out += hdr_crc(body) + body + data
    end = struct.pack("<BHH", 0x7B, 0, 7)
    out += hdr_crc(end) + end
    return bytes(out)


def _zip_bytes(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_pair_files_archive_when_rar_size_matches(rd):
    _, _, rdi, _ = rd
    m4b = 1_000_000
    jpg = 50_000

    class Api:
        def unrestrict_link(self, link: str) -> dict:
            return {
                "download": "https://cdn.example/pack.rar",
                "filename": "Book 6 [ABB].rar",
                "filesize": m4b + jpg + 200,
            }

    info = {
        "files": [_audio("Book 6.m4b", m4b), _extra("cover.jpg", jpg)],
        "links": ["l1"],
        "filename": "Book 6 [ABB]",
    }
    triples = rdi._pair_files(info, Api())
    assert triples[0][-1] == "archive"
    assert triples[0][0].endswith(".rar")


def test_pair_files_multi_audio_single_archive_link(rd):
    _, _, rdi, _ = rd
    a, b, art = 4000, 5000, 80

    class Api:
        def unrestrict_link(self, link: str) -> dict:
            return {
                "download": "https://cdn.example/box.zip",
                "filename": "Saga 1-2.zip",
                "filesize": a + b + art + 40,
            }

    info = {
        "files": [_audio("Disc/01.mp3", a), _audio("Disc/02.mp3", b), _extra("cover.jpg", art)],
        "links": ["only"],
    }
    triples = rdi._pair_files(info, Api())
    assert len(triples) == 1 and triples[0][-1] == "archive"


def test_direct_m4b_not_treated_as_archive(rd):
    _, _, rdi, _ = rd

    class Api:
        def unrestrict_link(self, link: str) -> dict:
            return {"download": "https://cdn.example/a.m4b", "filename": "Solo.m4b", "filesize": 10}

    info = {"files": [_audio("Solo.m4b", 10)], "links": ["l"]}
    triples = rdi._pair_files(info, Api())
    assert triples[0][-1] == "direct"


def test_zip_extracts_audio_keeps_layout_drops_jpg(rd, tmp_path):
    _, _, rdi, _ = rd
    audio = b"A" * 4000
    cover = b"J" * 200
    packed = _zip_bytes({"Book/Chapter.mp3": audio, "Book/cover.jpg": cover})
    part = tmp_path / "part"
    part.mkdir()
    archive = part / "pack.zip"
    archive.write_bytes(packed)
    info = {
        "files": [_audio("Book/Chapter.mp3", len(audio)), _extra("Book/cover.jpg", len(cover))],
        "links": ["l"],
    }
    rdi._extract_downloaded_archive(archive, part, info, len(packed))
    dest = part / "Book" / "Chapter.mp3"
    assert dest.is_file() and dest.stat().st_size == len(audio)
    assert not (part / "Book" / "cover.jpg").exists()
    assert not archive.exists()
    assert not (part / ".extract").exists()


def test_zip_multi_audio_collection(rd, tmp_path):
    _, _, rdi, _ = rd
    files = {f"Saga Book {i}.m4b": bytes([i]) * 3000 for i in range(1, 4)}
    packed = _zip_bytes(files)
    part = tmp_path / "part"
    part.mkdir()
    archive = part / "box.zip"
    archive.write_bytes(packed)
    info = {
        "files": [_audio(n, len(b)) for n, b in files.items()],
        "links": ["l"],
        "filename": "Saga Books 1-3",
    }
    rdi._extract_downloaded_archive(archive, part, info, len(packed))
    for n in files:
        assert (part / n).is_file()


def test_corrupt_zip(rd, tmp_path):
    _, _, rdi, _ = rd
    part = tmp_path / "p"
    part.mkdir()
    archive = part / "bad.zip"
    archive.write_bytes(b"not-a-zip")
    info = {"files": [_audio("a.m4b", 10)], "links": ["l"]}
    with pytest.raises(RuntimeError, match="nicht geöffnet"):
        rdi._extract_downloaded_archive(archive, part, info, 9)


def test_password_zip(rd, tmp_path, monkeypatch):
    _, _, rdi, _ = rd
    monkeypatch.setattr(rdi, "_list_zip_members", lambda p: (_ for _ in ()).throw(RuntimeError("Real-Debrid Inventory: Archiv ist passwortgeschützt")))
    part = tmp_path / "p2"
    part.mkdir()
    archive = part / "enc.zip"
    archive.write_bytes(_zip_bytes({"a.m4b": b"x" * 20}))
    torrent = {"files": [_audio("a.m4b", 20)], "links": ["l"]}
    with pytest.raises(RuntimeError, match="passwort"):
        rdi._extract_downloaded_archive(archive, part, torrent, archive.stat().st_size)


def test_duplicate_member_names_rejected(rd, tmp_path):
    _, _, rdi, _ = rd
    packed = _zip_bytes({"Book/a.m4b": b"A" * 100, "book/a.m4b": b"B" * 100})
    part = tmp_path / "p"
    part.mkdir()
    archive = part / "dup.zip"
    archive.write_bytes(packed)
    info = {"files": [_audio("Book/a.m4b", 100)], "links": ["l"]}
    with pytest.raises(RuntimeError, match="doppelter Dateiname"):
        rdi._extract_downloaded_archive(archive, part, info, len(packed))


def test_symlink_member_rejected(rd, tmp_path):
    import stat
    import zipfile

    _, _, rdi, _ = rd
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        info = zipfile.ZipInfo("wanted.m4b")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "/tmp/evil")
    part = tmp_path / "p"
    part.mkdir()
    archive = part / "link.zip"
    archive.write_bytes(buf.getvalue())
    torrent = {"files": [_audio("wanted.m4b", 9)], "links": ["l"]}
    with pytest.raises(RuntimeError, match="symbolische Verknüpfung"):
        rdi._extract_downloaded_archive(archive, part, torrent, archive.stat().st_size)


def test_ambiguous_basename_not_used(rd, tmp_path):
    _, _, rdi, _ = rd
    packed = _zip_bytes({"ch.mp3": b"x" * 80})
    part = tmp_path / "p"
    part.mkdir()
    archive = part / "amb.zip"
    archive.write_bytes(packed)
    info = {
        "files": [_audio("Vol1/ch.mp3", 80), _audio("Vol2/ch.mp3", 80)],
        "links": ["l"],
    }
    with pytest.raises(RuntimeError, match="mehrdeutig"):
        rdi._extract_downloaded_archive(archive, part, info, len(packed))


def test_unique_basename_matches_when_archive_is_flat(rd, tmp_path):
    _, _, rdi, _ = rd
    audio = b"Q" * 120
    packed = _zip_bytes({"wanted.m4b": audio, "cover.jpg": b"j" * 10})
    part = tmp_path / "p"
    part.mkdir()
    archive = part / "flat.zip"
    archive.write_bytes(packed)
    info = {
        "files": [_audio("Book/wanted.m4b", len(audio)), _extra("Book/cover.jpg", 10)],
        "links": ["l"],
    }
    rdi._extract_downloaded_archive(archive, part, info, len(packed))
    assert (part / "Book" / "wanted.m4b").read_bytes() == audio


def test_same_basename_in_two_folders_matches_path(rd, tmp_path):
    _, _, rdi, _ = rd
    one, two = b"1" * 90, b"2" * 91
    packed = _zip_bytes({"Vol1/ch.mp3": one, "Vol2/ch.mp3": two})
    part = tmp_path / "p"
    part.mkdir()
    archive = part / "ok.zip"
    archive.write_bytes(packed)
    info = {
        "files": [_audio("Vol1/ch.mp3", len(one)), _audio("Vol2/ch.mp3", len(two))],
        "links": ["l"],
    }
    rdi._extract_downloaded_archive(archive, part, info, len(packed))
    assert (part / "Vol1" / "ch.mp3").read_bytes() == one
    assert (part / "Vol2" / "ch.mp3").read_bytes() == two


def test_malicious_path(rd, tmp_path):
    _, _, rdi, _ = rd
    with pytest.raises(RuntimeError, match="unsicherer Pfad"):
        rdi._member_rel("../etc/passwd")
    with pytest.raises(RuntimeError, match="unsicherer Pfad"):
        rdi._member_rel("/tmp/x.m4b")


def test_wrong_extracted_size(rd, tmp_path):
    _, _, rdi, _ = rd
    packed = _zip_bytes({"a.m4b": b"short"})
    part = tmp_path / "p"
    part.mkdir()
    archive = part / "s.zip"
    archive.write_bytes(packed)
    info = {"files": [_audio("a.m4b", 50_000)], "links": ["l"]}
    with pytest.raises(RuntimeError, match="Dateigrösse"):
        rdi._extract_downloaded_archive(archive, part, info, len(packed))


def test_missing_audio_in_archive(rd, tmp_path):
    _, _, rdi, _ = rd
    packed = _zip_bytes({"cover.jpg": b"j" * 50})
    part = tmp_path / "p"
    part.mkdir()
    archive = part / "c.zip"
    archive.write_bytes(packed)
    info = {"files": [_audio("wanted.m4b", 50), _extra("cover.jpg", 50)], "links": ["l"]}
    with pytest.raises(RuntimeError, match="fehlt im Archiv"):
        rdi._extract_downloaded_archive(archive, part, info, len(packed))


def test_disk_space(rd, tmp_path, monkeypatch):
    _, _, rdi, _ = rd
    packed = _zip_bytes({"a.m4b": b"z" * 100})
    part = tmp_path / "p"
    part.mkdir()
    archive = part / "d.zip"
    archive.write_bytes(packed)
    monkeypatch.setattr(rdi, "_disk_free", lambda p: 10)
    info = {"files": [_audio("a.m4b", 100)], "links": ["l"]}
    with pytest.raises(RuntimeError, match="Speicherplatz"):
        rdi._extract_downloaded_archive(archive, part, info, len(packed))


def test_fetch_zip_archive_arrives_without_archive_file(rd, monkeypatch, tmp_path):
    import time

    import httpx

    src, backend, rdi, root = rd
    from abw import db, search, torrent, usenet

    db.init()
    audio = b"M" * 5000
    packed = _zip_bytes({"Wanted.m4b": audio, "art.jpg": b"j" * 80})
    backend.add(
        "zip1",
        {
            "status": "downloaded",
            "filename": "Wanted [ABB]",
            "files": [_audio("Wanted.m4b", len(audio)), _extra("art.jpg", 80)],
            "links": ["lnk-zip"],
            "bytes": len(packed),
        },
    )

    class Api:
        def unrestrict_link(self, link: str) -> dict:
            return {
                "download": "https://cdn.example/pack.zip",
                "filename": "Wanted [ABB].zip",
                "filesize": len(packed),
            }

    monkeypatch.setattr(rdi._RdApi, "unrestrict_link", Api.unrestrict_link)

    def dl_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=packed, headers={"Content-Length": str(len(packed))})

    real_client = httpx.Client

    def client_factory(*args, **kwargs):
        base = kwargs.get("base_url") or ""
        if isinstance(base, str) and base.startswith("https://api.real-debrid.com"):
            kw = {k: v for k, v in kwargs.items() if k != "transport"}
            return real_client(transport=httpx.MockTransport(backend.handler), **kw)
        return real_client(transport=httpx.MockTransport(dl_handler), timeout=kwargs.get("timeout"), follow_redirects=True)

    monkeypatch.setattr(rdi.httpx, "Client", client_factory)
    monkeypatch.setattr(usenet, "configured", lambda: False)
    monkeypatch.setattr(torrent, "configured", lambda: False)
    bid = db.conn().execute(
        "INSERT INTO book(lang, title, author, owned, runtime_min) VALUES('en','Wanted','Auth',0,1)"
    ).lastrowid
    res = search.guided(bid, fresh=True)
    hit = next(r for r in res["results"] if r["source"] == "rdinventory")
    did = search.grab(bid, hit)
    marker = db.conn().execute("SELECT marker FROM download WHERE id=?", (did,)).fetchone()["marker"]
    for _ in range(80):
        search.track()
        st = db.conn().execute("SELECT state, error FROM download WHERE id=?", (did,)).fetchone()
        if st["state"] in ("arrived", "failed"):
            break
        time.sleep(0.05)
    assert st["state"] == "arrived", st["error"]
    assert (root / marker / "Wanted.m4b").is_file()
    assert not list((root / marker).glob("*.zip"))
    assert (root / marker / ".abw-fertig").is_file()


def test_plugin_archive_errors_have_english_text():
    from abw import i18n

    assert "password-protected" in i18n.tr("Real-Debrid Inventory: Archiv ist passwortgeschützt", "en")
    assert "missing from the archive" in i18n.tr(
        "Real-Debrid Inventory: erwartete Audio-Datei fehlt im Archiv («Book.m4b»)", "en"
    )
    assert "insufficient space" in i18n.tr(
        "Real-Debrid Inventory: zu wenig Speicherplatz zum Entpacken (benötigt etwa 10 MB, frei 1 MB)", "en"
    )


def test_fetch_zip_multi_audio_single_link(rd, monkeypatch, tmp_path):
    import time

    import httpx

    src, backend, rdi, root = rd
    from abw import db, search, torrent, usenet

    db.init()
    a, b = b"A" * 3000, b"B" * 4000
    packed = _zip_bytes({"Disc/01.mp3": a, "Disc/02.mp3": b, "art.jpg": b"j" * 40})
    backend.add(
        "mp3s",
        {
            "status": "downloaded",
            "filename": "Disc",
            "files": [_audio("Disc/01.mp3", len(a)), _audio("Disc/02.mp3", len(b)), _extra("art.jpg", 40)],
            "links": ["lnk-zip"],
            "bytes": len(packed),
        },
    )

    class Api:
        def unrestrict_link(self, link: str) -> dict:
            return {
                "download": "https://cdn.example/disc.zip",
                "filename": "Disc.zip",
                "filesize": len(packed),
            }

    monkeypatch.setattr(rdi._RdApi, "unrestrict_link", Api.unrestrict_link)

    def dl_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=packed, headers={"Content-Length": str(len(packed))})

    real_client = httpx.Client

    def client_factory(*args, **kwargs):
        base = kwargs.get("base_url") or ""
        if isinstance(base, str) and base.startswith("https://api.real-debrid.com"):
            kw = {k: v for k, v in kwargs.items() if k != "transport"}
            return real_client(transport=httpx.MockTransport(backend.handler), **kw)
        return real_client(transport=httpx.MockTransport(dl_handler), timeout=kwargs.get("timeout"), follow_redirects=True)

    monkeypatch.setattr(rdi.httpx, "Client", client_factory)
    monkeypatch.setattr(usenet, "configured", lambda: False)
    monkeypatch.setattr(torrent, "configured", lambda: False)
    bid = db.conn().execute(
        "INSERT INTO book(lang, title, author, owned, runtime_min) VALUES('en','Disc','Auth',0,1)"
    ).lastrowid
    res = search.guided(bid, fresh=True)
    hit = next(r for r in res["results"] if r["source"] == "rdinventory")
    did = search.grab(bid, hit)
    marker = db.conn().execute("SELECT marker FROM download WHERE id=?", (did,)).fetchone()["marker"]
    for _ in range(80):
        search.track()
        st = db.conn().execute("SELECT state, error FROM download WHERE id=?", (did,)).fetchone()
        if st["state"] in ("arrived", "failed"):
            break
        time.sleep(0.05)
    assert st["state"] == "arrived", st["error"]
    assert (root / marker / "Disc" / "01.mp3").read_bytes() == a
    assert (root / marker / "Disc" / "02.mp3").read_bytes() == b
    assert not (root / marker / "art.jpg").exists()
    assert not list((root / marker).glob("*.zip"))


def test_lsar_encrypted_zero_is_not_password(rd, tmp_path, monkeypatch):
    import json
    import subprocess

    _, _, rdi, _ = rd
    payload = {
        "lsarContents": [
            {"XADFileName": "Synth Book.m4b", "XADFileSize": 4096, "Encrypted": 0},
            {"XADFileName": "cover.jpg", "XADFileSize": 128, "Encrypted": 0},
        ]
    }

    class Fake:
        returncode = 0
        stdout = json.dumps(payload)
        stderr = "File NSCalendarDate.m: invalid month given - 0\n"

    monkeypatch.setattr(rdi.shutil, "which", lambda n: "/usr/bin/" + n)
    monkeypatch.setattr(rdi.subprocess, "run", lambda *a, **k: Fake())
    rows = rdi._list_rar_members(tmp_path / "x.rar")
    assert [n for n, _s, _k in rows] == ["Synth Book.m4b", "cover.jpg"]


@pytest.mark.skipif(shutil.which("unar") is None or shutil.which("lsar") is None, reason="unar/lsar not installed")
def test_real_unar_rar_with_artwork(rd, tmp_path):
    _, _, rdi, _ = rd
    audio, cover = b"A" * 4096, b"J" * 128
    packed = _rar4_store({"Synth Book.m4b": audio, "cover.jpg": cover})
    part = tmp_path / "rarpart"
    part.mkdir()
    archive = part / "synth.rar"
    archive.write_bytes(packed)
    info = {
        "files": [_audio("Synth Book.m4b", len(audio)), _extra("cover.jpg", len(cover))],
        "links": ["l"],
    }
    rdi._extract_downloaded_archive(archive, part, info, len(packed))
    dest = part / "Synth Book.m4b"
    assert dest.is_file() and dest.read_bytes() == audio
    assert not (part / "cover.jpg").exists()
    assert not archive.exists()
    assert not (part / ".extract").exists()


@pytest.mark.skipif(shutil.which("unar") is None or shutil.which("lsar") is None, reason="unar/lsar not installed")
def test_real_unar_rar_multi_audio(rd, tmp_path):
    _, _, rdi, _ = rd
    one, two = b"1" * 2048, b"2" * 3072
    packed = _rar4_store({"Disc/01.mp3": one, "Disc/02.mp3": two})
    part = tmp_path / "rarmulti"
    part.mkdir()
    archive = part / "disc.rar"
    archive.write_bytes(packed)
    info = {
        "files": [_audio("Disc/01.mp3", len(one)), _audio("Disc/02.mp3", len(two))],
        "links": ["l"],
    }
    rdi._extract_downloaded_archive(archive, part, info, len(packed))
    assert (part / "Disc" / "01.mp3").read_bytes() == one
    assert (part / "Disc" / "02.mp3").read_bytes() == two


def test_rar_without_unrar(rd, tmp_path, monkeypatch):
    _, _, rdi, _ = rd
    monkeypatch.setattr(rdi, "_unar_available", lambda: False)
    part = tmp_path / "p"
    part.mkdir()
    archive = part / "x.rar"
    archive.write_bytes(b"Rar!\x1a")
    info = {"files": [_audio("a.m4b", 10)], "links": ["l"]}
    with pytest.raises(RuntimeError, match="unar fehlt"):
        rdi._extract_downloaded_archive(archive, part, info, 10)