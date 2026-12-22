"""GitHub #46: Einzeldateien mit dem Auftragsnamen heissen nach dem Buch, die Kopie des Handimports verschwindet nach der Ablage."""
import os

os.environ["ABW_NO_TASKS"] = "1"

import pytest

from abw import abs as abs_mod
from abw import config, db, importer, manual, restructure, search


def test_auftragsname_wird_zum_buchtitel():
    book = {"title": "Project Hail Mary: A Novel"}
    assert importer.unmarked(book, "abw-1207-4d03e94c.m4b") == "Project Hail Mary - A Novel.m4b"
    assert importer.unmarked(book, "ABW-1207-4D03E94C.1.mp3") == "Project Hail Mary - A Novel.1.mp3"
    assert importer.unmarked(book, "Project Hail Mary.m4b") == "Project Hail Mary.m4b"
    assert importer.unmarked(book, "abw-1207-4d03e94cx.m4b") == "abw-1207-4d03e94cx.m4b"  # kein Auftragsname
    assert importer.unmarked({"title": ""}, "abw-1-0000aaaa.m4b") == "Audiobook.m4b"
    assert importer.book_names(book, ["abw-1207-4d03e94c.m4b", "cover.jpg"]) == {
        "abw-1207-4d03e94c.m4b": "Project Hail Mary - A Novel.m4b", "cover.jpg": "cover.jpg"}


@pytest.fixture
def lib(tmp_path, monkeypatch):
    db.init()
    c = db.conn()
    c.execute("DELETE FROM download")
    c.execute("UPDATE book SET owned=0")
    root, src = tmp_path / "lib", tmp_path / "usenet"
    root.mkdir()
    src.mkdir()
    monkeypatch.setattr(config, "LIBRARY_ROOT", {"en": root, "de": root})
    monkeypatch.setattr(config, "LIBS", {})
    monkeypatch.setattr(config, "FOLDER_SINGLE", "{author}/{title}")
    monkeypatch.setattr(config, "IMPORT_ENABLED", True)
    monkeypatch.setattr(config, "IMPORT_HARDLINK", False)
    monkeypatch.setattr(config, "USENET_COMPLETE_ROOT", src)
    return c, root, src


def test_ablage_benennt_die_einzeldatei_nach_dem_buch(lib):
    c, root, src = lib
    bid = c.execute("INSERT INTO book(lang, title, author, owned) VALUES('en', 'Marker Test', 'Ann Author', 0)").lastrowid
    marker = f"abw-{bid}-4d03e94c"
    (src / marker).mkdir()
    (src / marker / f"{marker}.m4b").write_bytes(b"x" * 10)
    target = importer.execute(search.book_ctx(bid)[0], {"source": "usenet", "marker": marker})
    assert sorted(p.name for p in (root / "Ann Author" / "Marker Test").iterdir())[0] == "Marker Test.m4b"
    assert target.endswith("Marker Test")


class FakeAbs:
    def __init__(self):
        self.posted = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def post(self, url, **kw):
        self.posted.append(url)
        return type("R", (), {"raise_for_status": lambda s: s})()


def test_ordnerpruefung_findet_und_benennt_um(lib, monkeypatch):
    c, root, _ = lib
    fake = FakeAbs()
    monkeypatch.setattr(abs_mod, "_client", lambda: fake)
    bid = c.execute("INSERT INTO book(lang, title, author, owned, rel_path, abs_item_id) VALUES('en', 'Alter Fund', 'Ann Author', 1,"
                    " 'Ann Author/Alter Fund', 'li_marker')").lastrowid
    folder = root / "Ann Author" / "Alter Fund"
    folder.mkdir(parents=True)
    (folder / "abw-1207-4d03e94c.m4b").write_bytes(b"x")
    (folder / "cover.jpg").write_bytes(b"x")
    c.execute("INSERT INTO download(book_id, source, release_title, marker, state, imported_to, created, updated)"
              " VALUES(?, 'usenet', 'x', 'abw-1207-4d03e94c', 'done', ?, '2026', '2026')", (bid, str(folder)))
    found = restructure.overview()["files"]
    assert [(f["book_id"], f["files"], f["problems"]) for f in found] == [
        (bid, [{"from": "abw-1207-4d03e94c.m4b", "to": "Alter Fund.m4b"}], [])]
    r = restructure.rename_files(bid)
    assert r["renamed"] == 1 and sorted(p.name for p in folder.iterdir()) == ["Alter Fund.m4b", "cover.jpg"]
    assert fake.posted == ["/api/items/li_marker/scan"]  # Audiobookshelf liest das Buch neu
    assert restructure.overview()["files"] == []


def test_umbenennen_ueberschreibt_nichts(lib):
    c, root, _ = lib
    bid = c.execute("INSERT INTO book(lang, title, author, owned, rel_path, abs_item_id) VALUES('en', 'Doppelt', 'Ann Author', 1,"
                    " 'Ann Author/Doppelt', 'li_doppelt')").lastrowid
    folder = root / "Ann Author" / "Doppelt"
    folder.mkdir(parents=True)
    (folder / "abw-9-0000aaaa.m4b").write_bytes(b"neu")
    (folder / "Doppelt.m4b").write_bytes(b"alt")
    c.execute("INSERT INTO download(book_id, source, release_title, marker, state, imported_to, created, updated)"
              " VALUES(?, 'usenet', 'x', 'abw-9-0000aaaa', 'done', ?, '2026', '2026')", (bid, str(folder)))
    assert restructure.overview()["files"][0]["problems"] == ["Im Ordner liegt schon eine Datei mit dem neuen Namen"]
    with pytest.raises(ValueError):
        restructure.rename_files(bid)
    assert (folder / "Doppelt.m4b").read_bytes() == b"alt"


def test_ohne_ablage_schalter_kein_umbenennen(lib, monkeypatch):
    monkeypatch.setattr(config, "IMPORT_ENABLED", False)
    with pytest.raises(PermissionError):
        restructure.rename_files(1)


def test_kopie_des_handimports_verschwindet_nach_der_ablage(lib):
    c, _, src = lib
    hand = c.execute("INSERT INTO book(lang, title, owned) VALUES('en', 'Von Hand', 1)").lastrowid
    usenet = c.execute("INSERT INTO book(lang, title, owned) VALUES('en', 'Geladen', 1)").lastrowid
    waiting = c.execute("INSERT INTO book(lang, title, owned) VALUES('en', 'Noch nicht in ABS', 0)").lastrowid
    for bid, marker, indexer in ((hand, "abw-1-aaaa0001", manual.INDEXER), (usenet, "abw-2-aaaa0002", "NZBgeek"),
                                 (waiting, "abw-3-aaaa0003", manual.INDEXER)):
        (src / marker).mkdir()
        (src / marker / "a.m4b").write_bytes(b"x")
        c.execute("INSERT INTO download(book_id, source, indexer, release_title, marker, state, imported_to, created, updated)"
                  " VALUES(?, 'usenet', ?, 'x', ?, 'imported', '/lib/x', '2026', '2026')", (bid, indexer, marker))
    copies = manual.finished_copies(c)
    assert [d["marker"] for d in copies] == ["abw-1-aaaa0001"]
    assert manual.drop_copies(copies) == 1
    assert not (src / "abw-1-aaaa0001").exists()
    assert (src / "abw-2-aaaa0002").is_dir()  # gewöhnlicher Download: bleibt für «Aufräumen» (Seeden, Papierkorb)
    assert (src / "abw-3-aaaa0003").is_dir()  # noch nicht in Audiobookshelf: Kopie bleibt


def test_nur_abw_ordner_im_zwischenordner(lib):
    _, _, src = lib
    (src / "fremd").mkdir()
    assert manual.drop_copies([{"source": "usenet", "marker": "fremd"}, {"source": "usenet", "marker": "abw-../x"},
                               {"source": "usenet", "marker": "abw-fehlt"}]) == 0
    assert (src / "fremd").is_dir()
