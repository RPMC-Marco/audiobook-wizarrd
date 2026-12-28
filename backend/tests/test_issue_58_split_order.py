"""Issue #58: flattening a split pack must keep episode order and not reject the second volume (GitHub #58)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from abw import bundle, config, convert, db, importer, scoring, verify

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg fehlt")

EPISODES = (
    (1, "S01E01", "Harbour"),
    (1, "S01E02", "Beacon"),
    (2, "S02E01", "Lantern"),
    (2, "S02E02", "Quay"),
)
PARTS = 3
SEC = 11  # convert verweigert unter 60 s; 6 × 11 s = 66 s


def tone(path: Path, seconds: float, hz: int, title: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={hz}:duration={seconds}",
         "-metadata", f"title={title}", "-id3v2_version", "3", "-b:a", "48k", str(path)],
        check=True,
    )


def _freq(vol: int, ep: int, part: int) -> int:
    return 200 + vol * 400 + ep * 80 + part * 15


def make_pack(root: Path) -> list[dict]:
    planned = []
    for vol, code, title in EPISODES:
        folder = root / f"Example.Saga.{code}.-.{title}"
        for part in range(1, PARTS + 1):
            n = f"{part:02d}"
            name = f"{n}. {title} - Part {n}.mp3"
            path = folder / name
            tag = f"{title} - Part {n}"
            tone(path, SEC, _freq(vol, int(code[-1]), part), tag)
            planned.append({"vol": vol, "episode": title, "part": part, "path": path, "tag": tag})
    return planned


def series_two():
    """Eigene Bandtitel, damit Ordnernamen nicht als der andere Band gelten (Origin/Inferno-Schutz)."""
    db.init()
    c = db.conn()
    sid = c.execute("INSERT INTO series(name, norm) VALUES('Example Saga',?)", (f"examplesaga{sid_nonce()}",)).lastrowid
    name = f"Example Saga {sid}"
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,?,?,?)",
                    (sid, "en", name, f"examplesaga{sid}")).lastrowid
    titles = {1: "Winter Cycle", 2: "Summer Cycle"}
    ids = []
    for n in (1, 2):
        ids.append(c.execute(
            "INSERT INTO book(edition_id, lang, title, author, sequence, seq, runtime_min, owned) VALUES(?,?,?,?,?,?,?,0)",
            (eid, "en", titles[n], "A Author", str(n), n, 1)).lastrowid)
    return [dict(c.execute("SELECT b.*, e.name series FROM book b JOIN edition e ON e.id=b.edition_id WHERE b.id=?", (i,)).fetchone())
            for i in ids]


_nonce = 0


def sid_nonce() -> int:
    global _nonce
    _nonce += 1
    return _nonce


def labels(names: list[str], planned: list[dict]) -> list[str]:
    by_name = {p["path"].name: p for p in planned}
    out = []
    for n in names:
        base = n.split(" - ", 1)[-1] if re.match(r"^\d+ - ", n) else n
        p = by_name.get(base) or by_name.get(n)
        out.append(f"{p['episode']} P{p['part']:02d}" if p else n)
    return out


def split_pack(tmp_path, monkeypatch, marker: str = "pack"):
    monkeypatch.setattr(importer, "source_root", lambda source: tmp_path)
    books = series_two()
    src = tmp_path / marker
    src.mkdir()
    planned = make_pack(src)
    download = {"id": 1, "bundle": "[1, 2]", "marker": marker}
    result = bundle.split(download, books[0], tmp_path)
    kids = {ch["book"]["id"]: (ch["book"], tmp_path / ch["marker"]) for ch in result["children"]}
    return books, planned, kids, result


def test_episode_order_after_splitting_pack(tmp_path, monkeypatch):
    """Moritz #58: nach dem Aufteilen spielen die Dateien in Episodenreihenfolge, nicht nach Tracknummer gruppiert."""
    books, planned, kids, _ = split_pack(tmp_path, monkeypatch)
    vol1 = kids[books[0]["id"]][1]
    want = ["Harbour P01", "Harbour P02", "Harbour P03", "Beacon P01", "Beacon P02", "Beacon P03"]
    plan_files = [f for f, *_ in bundle.plan(tmp_path / "pack", books[:2], 1, 2, books)["parts"][books[0]["id"]]]
    assert labels([f.name for f in plan_files], planned) == want
    assert labels([p.name for p in convert.sources(vol1)], planned) == want
    assert labels([p.name for p in verify.audio_files(vol1)], planned) == want


def test_second_volume_not_rejected_after_split(tmp_path, monkeypatch):
    """Moritz #58: Band 2 wird nicht fälschlich verworfen, weil Part 01 als Bandnummer gelesen wird."""
    books, _, kids, _ = split_pack(tmp_path, monkeypatch, "pack-reject")
    siblings = [b["title"] for b in books]
    v2_book, v2_dir = kids[books[1]["id"]]
    v2 = verify.verify(v2_book, v2_dir, speech=False, siblings=siblings)
    band = [c for c in v2["checks"] if c.get("kind") == "band"]
    assert v2["verdict"] != "rejected", v2["checks"]
    assert not band, v2["checks"]
    files = verify.audio_files(v2_dir)
    assert verify._counts_files(verify.probe(files[0])["tags"].get("title", ""), files) is True


def test_base_folder_stays_before_suffixed_disc_folder(tmp_path, monkeypatch):
    """Harbour/ then Harbour (Disc 2)/: base folder before suffixed disc (issue #58, Opus P1)."""
    monkeypatch.setattr(importer, "source_root", lambda source: tmp_path)
    monkeypatch.setattr(verify, "probe", lambda f: {"duration": 600, "tags": {}, "header_lies": False, "profile": ""})
    db.init()
    c = db.conn()
    sid = c.execute("INSERT INTO series(name, norm) VALUES('Disc Test',?)", (f"disctest{sid_nonce()}",)).lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,?,?,?)", (sid, "en", "Disc Test", f"disctest{sid}")).lastrowid
    bid = c.execute("INSERT INTO book(edition_id, lang, title, author, sequence, seq, runtime_min, owned) VALUES(?,?,?,?,?,?,?,0)",
                     (eid, "en", "One Volume", "A Author", "1", 1, 60)).lastrowid
    book = dict(c.execute("SELECT b.*, e.name series FROM book b JOIN edition e ON e.id=b.edition_id WHERE b.id=?", (bid,)).fetchone())
    marker = "disc-pack"
    src = tmp_path / marker
    for folder, nums in (("Harbour", (1, 2, 3)), ("Harbour (Disc 2)", (4, 5, 6))):
        for n in nums:
            p = src / folder / f"{n:02d} Chapter.mp3"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x")
    bundle.split({"id": 1, "bundle": "[1, 1]", "marker": marker}, book, tmp_path)
    vol_dir = next(tmp_path.glob("abw-*"))
    order = [int(re.match(r"(\d+)", n.split(" - ", 1)[-1]).group(1)) for n in [p.name for p in convert.sources(vol_dir)]]
    assert order == [1, 2, 3, 4, 5, 6]


def test_duplicate_track_names_keep_planned_order(tmp_path, monkeypatch):
    """Wie CD 1/01 Track 1 und CD 2/01 Track 1: Präfixe für alle Dateien, lexical und natural stimmen."""
    monkeypatch.setattr(importer, "source_root", lambda source: tmp_path)
    monkeypatch.setattr(verify, "probe", lambda f: {"duration": 60, "tags": {}, "header_lies": False, "profile": ""})
    db.init()
    c = db.conn()
    sid = c.execute("INSERT INTO series(name, norm) VALUES('CD Test',?)", (f"cdtest{sid_nonce()}",)).lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,?,?,?)", (sid, "en", "CD Test", f"cdtest{sid}")).lastrowid
    bid = c.execute("INSERT INTO book(edition_id, lang, title, author, sequence, seq, runtime_min, owned) VALUES(?,?,?,?,?,?,?,0)",
                     (eid, "en", "CD Pack", "A Author", "1", 1, 4)).lastrowid
    book = dict(c.execute("SELECT b.*, e.name series FROM book b JOIN edition e ON e.id=b.edition_id WHERE b.id=?", (bid,)).fetchone())
    marker = "dup"
    src = tmp_path / marker
    rels = []
    for cd in ("CD 1", "CD 2"):
        for t in ("01 Track 1.mp3", "02 Track 2.mp3"):
            path = src / cd / t
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")
            rels.append(path)
    download = {"id": 1, "bundle": "[1, 1]", "marker": marker}
    bundle.split(download, book, tmp_path)
    vol = next(tmp_path.glob("abw-*"))
    names = [p.name for p in convert.sources(vol)]
    assert len(set(names)) == 4
    assert names == sorted(names, key=lambda n: bundle._natural(Path(n)))
    assert names == sorted(names)


def test_prefix_width_and_part_not_volume_id():
    assert scoring.numbers("1000 - Harbour") == set()
    assert scoring.numbers("001 - Harbour - Part 01") == {"1"}


def test_lexical_sort_triggers_prefix_on_unpadded_names(tmp_path, monkeypatch):
    """Unpadded 1.mp3–12.mp3 in one volume: lexical sort disagrees with numeric order; prefixes required."""
    monkeypatch.setattr(importer, "source_root", lambda source: tmp_path)
    monkeypatch.setattr(verify, "probe", lambda f: {"duration": 600, "tags": {}, "header_lies": False, "profile": ""})
    db.init()
    c = db.conn()
    sid = c.execute("INSERT INTO series(name, norm) VALUES('Lex Test',?)", (f"lextest{sid_nonce()}",)).lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,?,?,?)", (sid, "en", "Lex Test", f"lextest{sid}")).lastrowid
    bid = c.execute("INSERT INTO book(edition_id, lang, title, author, sequence, seq, runtime_min, owned) VALUES(?,?,?,?,?,?,?,0)",
                     (eid, "en", "Flat Pack", "A Author", "1", 1, 120)).lastrowid
    book = dict(c.execute("SELECT b.*, e.name series FROM book b JOIN edition e ON e.id=b.edition_id WHERE b.id=?", (bid,)).fetchone())
    marker = "lex"
    for n in range(1, 13):
        p = tmp_path / marker / f"{n}.mp3"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
    bundle.split({"id": 1, "bundle": "[1, 1]", "marker": marker}, book, tmp_path)
    vol_dir = next(tmp_path.glob("abw-*"))
    names = [p.name for p in convert.sources(vol_dir)]
    assert names[0] == "001 - 1.mp3"
    assert names[1] == "002 - 2.mp3"
    assert names[11] == "012 - 12.mp3"


@pytest.mark.parametrize("count,first_prefix,last_prefix", [(999, "001 - ", "999 - "), (1000, "0001 - ", "1000 - ")])
def test_prefix_width_scales_with_file_count(tmp_path, monkeypatch, count, first_prefix, last_prefix):
    """Width is max(3, len(str(n))): three digits through 999, four from 1000."""
    monkeypatch.setattr(importer, "source_root", lambda source: tmp_path)
    monkeypatch.setattr(verify, "probe", lambda f: {"duration": 600, "tags": {}, "header_lies": False, "profile": ""})
    db.init()
    c = db.conn()
    sid = c.execute("INSERT INTO series(name, norm) VALUES('Width Test',?)", (f"widthtest{sid_nonce()}",)).lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,?,?,?)", (sid, "en", "Width Test", f"widthtest{sid}")).lastrowid
    bid = c.execute("INSERT INTO book(edition_id, lang, title, author, sequence, seq, runtime_min, owned) VALUES(?,?,?,?,?,?,?,0)",
                     (eid, "en", "Big Pack", "A Author", "1", 1, count * 10)).lastrowid
    book = dict(c.execute("SELECT b.*, e.name series FROM book b JOIN edition e ON e.id=b.edition_id WHERE b.id=?", (bid,)).fetchone())
    marker = f"width-{count}"
    for n in range(1, count + 1):
        p = tmp_path / marker / f"{n}.mp3"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
    bundle.split({"id": 1, "bundle": "[1, 1]", "marker": marker}, book, tmp_path)
    vol_dir = next(tmp_path.glob("abw-*"))
    names = [p.name for p in convert.sources(vol_dir)]
    assert names[0].startswith(first_prefix)
    assert names[-1].startswith(last_prefix)


def test_split_import_convert_chain(tmp_path, monkeypatch):
    """End-to-end: split, prüfen, ablegen, M4B-Kapitel in Episodenreihenfolge."""
    monkeypatch.setattr(importer, "source_root", lambda source: tmp_path)
    lib, trash = tmp_path / "lib", tmp_path / "trash"
    lib.mkdir()
    monkeypatch.setattr(config, "LIBRARY_ROOT", {"en": lib, "de": lib})
    monkeypatch.setattr(config, "LIBRARY_TRASH", trash)
    monkeypatch.setattr(config, "IMPORT_ENABLED", True)
    real, ffmpeg = subprocess.Popen, shutil.which("ffmpeg")
    monkeypatch.setattr(convert.subprocess, "Popen", lambda cmd, *a, **k: real(
        [ffmpeg, *cmd[cmd.index("ffmpeg") + 1:]] if cmd and cmd[0] == "nice" else cmd, *a, **k))
    books, planned, kids, _ = split_pack(tmp_path, monkeypatch, "e2e")
    want_tags = ["Harbour - Part 01", "Harbour - Part 02", "Harbour - Part 03",
                 "Beacon - Part 01", "Beacon - Part 02", "Beacon - Part 03"]
    book = kids[books[0]["id"]][0]
    ch = kids[books[0]["id"]][1]
    marker = ch.name
    v = verify.verify(book, ch, speech=False, siblings=[b["title"] for b in books])
    assert v["verdict"] != "rejected"
    target = Path(importer.execute(book, {"source": "usenet", "marker": marker}))
    convert.convert({**book, "rel_path": str(target.relative_to(lib))})
    m4b = next(target.glob("*.m4b"))
    probe = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_chapters", str(m4b)],
                           capture_output=True, text=True, check=True)
    chapters = [c.get("tags", {}).get("title") for c in json.loads(probe.stdout).get("chapters", [])]
    assert chapters == want_tags