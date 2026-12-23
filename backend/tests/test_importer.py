from abw import importer
from abw.importer import clean, metadata


def test_metadata_carries_series_number_and_asin():
    m = metadata(dict(title="Mockingjay", subtitle=None, author="Suzanne Collins", narrator="Carolyn McCormick, Second Voice",
                      series="The Hunger Games", sequence="3", release_date="2010-08-24", asin="B003YVPV2O", lang="en"))
    assert m["series"] == ["The Hunger Games #3"] and m["asin"] == "B003YVPV2O"
    assert m["authors"] == ["Suzanne Collins"] and len(m["narrators"]) == 2
    assert m["publishedYear"] == "2010" and m["language"] == "English"


def test_folder_names_have_no_path_separators():
    assert "/" not in clean("Book 3 - A/B: C?") and clean(" x . ") == "x"


def test_series_field_with_several_series_uses_the_first():
    from abw.abs import split_series
    assert split_series("Star Wars #53, Star Wars: The Last Jedi") == ("Star Wars", "53")
    assert split_series("Syl #1") == ("Syl", "1")
    assert split_series("First Law World") == ("First Law World", None)
    assert split_series("Me, Myself #3") == ("Me, Myself", "3")


def test_leftover_part_folder_goes_to_trash(tmp_path, monkeypatch):
    from abw import config, importer
    lib, trash = tmp_path / "lib", tmp_path / "trash"
    monkeypatch.setitem(config.LIBRARY_ROOT, "en", lib)
    monkeypatch.setattr(config, "LIBRARY_TRASH", trash)
    target = lib / "Dual Class" / "Book 3 - Dual Class 3"
    stale = target.with_name("." + target.name + ".abw-teil")
    stale.mkdir(parents=True)
    (stale / "half.m4b").write_bytes(b"x" * 10)  # Kopieren durch Neustart abgebrochen

    @importer._frees_teil
    def attempt(fail):
        tmp = importer.teil_dir(target, "en")
        if fail:
            raise IOError("Kopie unvollständig")
        with __import__("pytest").raises(ValueError, match="läuft gerade"):
            importer.teil_dir(target, "en")  # derselbe Band zweimal gleichzeitig
        tmp.rename(target)

    with __import__("pytest").raises(IOError):
        attempt(True)
    attempt(False)  # der Rest des Fehlversuchs blockiert nicht
    assert target.is_dir() and not stale.exists()
    kept = sorted(p.name for p in trash.rglob("half.m4b"))
    assert len(kept) == 1  # der erste Rest liegt im Papierkorb, nichts gelöscht
    assert len(list(trash.rglob("*.abw-teil-*"))) == 2


def test_gleiche_dateinamen_in_cd_ordnern():
    names = importer.flat_names(["Buch CD 1/01 Track 1.mp3", "Buch CD 1/02 Track 2.mp3", "Buch CD 2/01 Track 1.mp3", "cover.jpg"])
    assert names == {"Buch CD 1/01 Track 1.mp3": "01 - 01 Track 1.mp3", "Buch CD 1/02 Track 2.mp3": "01 - 02 Track 2.mp3",
                     "Buch CD 2/01 Track 1.mp3": "02 - 01 Track 1.mp3", "cover.jpg": "cover.jpg"}
    assert importer.flat_names(["a/x.mp3", "b/y.mp3"]) == {"a/x.mp3": "x.mp3", "b/y.mp3": "y.mp3"}  # ohne Doppel bleibt alles
    # Eindeutige Namen, die flach durcheinander kämen (CD 3 vor CD 1): Ordnernummer voran
    cds = importer.flat_names(["1/01-19-Buch.mp3", "1/02-19-Buch.mp3", "3/01-16-Buch.mp3", "cover.jpg"])
    assert cds == {"1/01-19-Buch.mp3": "01 - 01-19-Buch.mp3", "1/02-19-Buch.mp3": "01 - 02-19-Buch.mp3", "3/01-16-Buch.mp3": "03 - 01-16-Buch.mp3", "cover.jpg": "cover.jpg"}


def test_teile_in_ordnern_mit_bandnummer_im_namen():
    # Die 2 ist die Bandnummer, der Ordner ohne Zusatz ist Teil 1; zehn Teile mit gleichem Dateinamen
    base = "Serie 2 -  Buch"
    dirs = [base] + [f"{base}_{i}" for i in range(1, 11)]
    names = importer.flat_names([f"{d}/{base}.m4b" for d in reversed(dirs)])
    assert [names[f"{d}/{base}.m4b"] for d in dirs] == [f"{i:02d} - {base}.m4b" for i in range(1, 12)]
    # ohne Bandnummer und mit Klammern: auch hier zuerst der Ordner ohne Zusatz
    assert importer.flat_names(["Buch (1)/a.mp3", "Buch/a.mp3", "cover.jpg"]) == {"Buch/a.mp3": "01 - a.mp3", "Buch (1)/a.mp3": "02 - a.mp3", "cover.jpg": "cover.jpg"}
    # gleiche CD-Ordner unter zwei Teilen
    two = importer.flat_names(["Teil A/CD 1/01.mp3", "Teil A/CD 2/01.mp3", "Teil B/CD 1/01.mp3"])
    assert [two[k] for k in sorted(two)] == ["01 - 01.mp3", "02 - 01.mp3", "03 - 01.mp3"]
