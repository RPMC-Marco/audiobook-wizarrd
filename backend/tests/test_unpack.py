"""Archive in Torrent- und Hoster-Downloads: entpacken, Archiv weg, Fehler melden statt abbrechen."""
import shutil
import zipfile

import pytest

from abw import unpack

pytestmark = pytest.mark.skipif(not shutil.which("bsdtar"), reason="bsdtar fehlt (im Image über libarchive-tools)")


def test_zip_wird_entpackt_und_geloescht(tmp_path):
    with zipfile.ZipFile(tmp_path / "Dragon Emperor 1-3.zip", "w") as z:
        z.writestr("Dragon Emperor/Chapter 01.mp3", b"ID3")
        z.writestr("Dragon Emperor 2/Chapter 01.mp3", b"ID3")
    assert unpack.unpack(tmp_path) == []
    assert (tmp_path / "Dragon Emperor" / "Chapter 01.mp3").is_file() and (tmp_path / "Dragon Emperor 2" / "Chapter 01.mp3").is_file()
    assert not list(tmp_path.glob("*.zip")) and not (tmp_path / unpack.WORK).exists()


def test_kaputtes_archiv_bleibt_liegen(tmp_path):
    (tmp_path / "kaputt.rar").write_bytes(b"Rar!\x1a\x07\x00 nicht vollstaendig")
    errors = unpack.unpack(tmp_path)
    assert len(errors) == 1 and errors[0].startswith("kaputt.rar liess sich nicht entpacken")
    assert (tmp_path / "kaputt.rar").exists() and not (tmp_path / unpack.WORK).exists()


def test_vorhandene_datei_wird_nicht_ueberschrieben(tmp_path):
    (tmp_path / "Band.mp3").write_bytes(b"alt")
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as z:
        z.writestr("Band.mp3", b"neu")
    assert unpack.unpack(tmp_path)
    assert (tmp_path / "Band.mp3").read_bytes() == b"alt" and (tmp_path / "a.zip").exists()


def test_folgeteile_zaehlen_nicht_als_eigenes_archiv(tmp_path):
    for n in ("Buch.part1.rar", "Buch.part2.rar", "Buch.r00", "Hoerbuch.7z.002"):
        (tmp_path / n).write_bytes(b"x")
    assert [p.name for p in unpack.archives(tmp_path)] == ["Buch.part1.rar"]
