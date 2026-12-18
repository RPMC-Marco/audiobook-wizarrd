"""GitHub #43: Erscheinungsjahr aus Audiobookshelf als {pubyear}, eigene Ersetzungen vor dem Bereinigen der Namen."""
from abw import config, folders, importer


def test_ersetzungen_vor_dem_bereinigen(monkeypatch):
    monkeypatch.setattr(config, "FOLDER_REPLACE", "???=Fragezeichen\n&=und")
    assert folders.clean("Die drei ??? und der Super-Papagei") == "Die drei Fragezeichen und der Super-Papagei"
    assert folders.clean("Tom & Jerry?") == "Tom und Jerry"


def test_ohne_ersetzungen_wie_bisher(monkeypatch):
    monkeypatch.setattr(config, "FOLDER_REPLACE", "")
    assert folders.clean("Die drei ??? und der Super-Papagei") == "Die drei und der Super-Papagei"


def test_laengste_regel_zuerst():
    assert folders.replacements("?=X; ???=Fragezeichen;kaputt") == [("???", "Fragezeichen"), ("?", "X")]


def test_vorschau_zeigt_ersetzung():
    r = folders.preview("{series}/<Book {seq} - >{title}", "{author}/{title}", True, "???=Fragezeichen")
    assert "Die drei Fragezeichen/Book 1 - Die drei Fragezeichen und der Super-Papagei" in r["examples"]
    assert not any("???" in x for x in folders.preview("{series}/{title}", "{author}/{title}", True, "")["examples"])


def test_pubyear_aus_audiobookshelf_sonst_audible(monkeypatch):
    monkeypatch.setattr(config, "FOLDER_SINGLE", "{author}/{title} ({pubyear})")
    book = {"title": "Relic", "lang": "en", "author": "Douglas Preston, Lincoln Child", "release_date": "2006-05-01", "pub_year": "1995"}
    assert importer.target_rel(book, fit_existing=False) == ("Douglas Preston", "Relic (1995)")
    assert importer.target_rel({**book, "pub_year": None}, fit_existing=False)[1] == "Relic (2006)"
    assert folders.problem("{author}/{title} {pubyear}", single=True) is None
