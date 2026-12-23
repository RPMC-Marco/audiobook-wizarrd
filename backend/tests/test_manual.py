"""Handimport: Buchordner finden, Bücher vorschlagen, Ordner kopieren und als Download eintragen."""
import time
from pathlib import Path

from abw import config, db, manual


def _audio(p: Path, name="01.mp3"):
    p.mkdir(parents=True, exist_ok=True)
    (p / name).write_bytes(b"\0" * 100)


def test_folders_suggest_and_start(tmp_path, monkeypatch):
    db.init()
    c = db.conn()
    imp, usenet = tmp_path / "import", tmp_path / "usenet"
    _audio(imp / "Audiobooks" / "Brandon Sanderson - Hand Import Test 2")
    _audio(imp / "Audiobooks" / "Mehrteilig Handtest" / "CD1")
    _audio(imp / "Audiobooks" / "Mehrteilig Handtest" / "CD2")
    _audio(imp / ".abw-intern" / "nicht zeigen")
    usenet.mkdir()
    monkeypatch.setattr(config, "IMPORT_ROOT", imp, raising=False)
    monkeypatch.setattr(config, "USENET_COMPLETE_ROOT", usenet)
    monkeypatch.setattr(config, "TORRENT_COMPLETE_ROOT", tmp_path / "fehlt")
    sid = c.execute("INSERT INTO series(name, norm) VALUES('Hand Import Test', 'handimporttest')").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?, 'en', 'Hand Import Test', 'handimporttesten')", (sid,)).lastrowid
    b1 = c.execute("INSERT INTO book(edition_id, lang, title, author, sequence, owned) VALUES(?, 'en', 'Hand Import Test', 'Brandon Sanderson', '1', 0)", (eid,)).lastrowid
    b2 = c.execute("INSERT INTO book(edition_id, lang, title, author, sequence, owned) VALUES(?, 'en', 'Hand Import Test 2', 'Brandon Sanderson', '2', 0)", (eid,)).lastrowid
    try:
        items = {x["name"]: x for x in manual.folders(refresh=True)}
        assert set(items) == {"Brandon Sanderson - Hand Import Test 2", "Mehrteilig Handtest"}
        assert items["Brandon Sanderson - Hand Import Test 2"]["suggestions"][0]["book_id"] == b2
        job = manual.start(items["Brandon Sanderson - Hand Import Test 2"]["path"], b2)
        for _ in range(50):
            if not manual._jobs[items["Brandon Sanderson - Hand Import Test 2"]["path"]]["running"]:
                break
            time.sleep(0.05)
        row = c.execute("SELECT * FROM download WHERE book_id=?", (b2,)).fetchone()
        assert row["state"] == "arrived" and row["indexer"] == "Handimport" and row["replaces"] is None
        assert (usenet / row["marker"] / "01.mp3").is_file()
        assert job is not None
        manual.hide(items["Mehrteilig Handtest"]["path"])
        assert [x["name"] for x in manual.folders()] == ["Brandon Sanderson - Hand Import Test 2"]
        try:
            manual.start(str(tmp_path), b1)
            raise AssertionError("Ordner ausserhalb der Wurzeln darf nicht gehen")
        except ValueError:
            pass
    finally:
        c.execute("DELETE FROM download WHERE book_id IN (?,?)", (b1, b2))
        c.execute("DELETE FROM book WHERE id IN (?,?)", (b1, b2))
        c.execute("DELETE FROM manual_hidden")


def test_ohne_usenet_ziel_in_eigenen_zwischenordner(tmp_path, monkeypatch):
    """Nur Torrent eingerichtet: der Handimport kopiert in den Zwischenordner im Datenordner (GitHub #30)."""
    from abw import importer
    db.init()
    c = db.conn()
    torrent, staging = tmp_path / "torrent", tmp_path / "data" / "handimport"
    _audio(torrent / "Fremder Download")
    monkeypatch.setattr(config, "IMPORT_ROOT", tmp_path / "fehlt", raising=False)
    monkeypatch.setattr(config, "USENET_COMPLETE_ROOT", tmp_path / "kein-usenet")
    monkeypatch.setattr(config, "TORRENT_COMPLETE_ROOT", torrent)
    monkeypatch.setattr(config, "MANUAL_STAGING_ROOT", staging)
    bid = c.execute("INSERT INTO book(lang, title, author, owned) VALUES('en', 'Zwischenordner Test', 'A', 0)").lastrowid
    try:
        manual.start(str(torrent / "Fremder Download"), bid)
        for _ in range(50):
            if not manual._jobs[str(torrent / "Fremder Download")]["running"]:
                break
            time.sleep(0.05)
        row = c.execute("SELECT * FROM download WHERE book_id=?", (bid,)).fetchone()
        assert row["state"] == "arrived" and row["source"] == "manual"
        assert (importer.source_dir(dict(row)) / "01.mp3").is_file() and importer.source_dir(dict(row)).parent == staging
        assert (torrent / "Fremder Download" / "01.mp3").is_file()  # Quelle bleibt
    finally:
        c.execute("DELETE FROM download WHERE book_id=?", (bid,))
        c.execute("DELETE FROM book WHERE id=?", (bid,))


def test_asin_im_ordnernamen_geht_vor():
    books = [{"id": 1, "title": "Other Book", "author": "X", "sequence": None, "lang": "en", "owned": 0, "asin": "B0EXAMPLE1",
              "series": None, "series_id": None, "_t": {"other"}, "_s": set(), "_a": set()},
             {"id": 2, "title": "The Well of Ascension", "author": "Brandon Sanderson", "sequence": "2", "lang": "en", "owned": 0,
              "asin": "B0EXAMPLE2", "series": "Mistborn", "series_id": 1, "_t": {"well", "ascension"}, "_s": {"mistborn"}, "_a": {"sanderson"}}]
    # Libation legt «<title short> [<asin>]» ab: die ASIN entscheidet, auch wenn der Titel zu einem anderen Buch passt
    assert manual.suggest("The Well of Ascension [B0EXAMPLE1]", books)[0]["book_id"] == 1
    assert manual.suggest("The Well of Ascension", books)[0]["book_id"] == 2


def _book(i, title, seq, owned=0, files=None, size=None, narrator=None, series="S"):
    return {"id": i, "title": title, "author": "A", "narrator": narrator, "sequence": seq, "lang": "de", "owned": owned, "asin": None,
            "num_files": files, "size": size, "runtime_min": None, "series": series, "series_id": 1,
            "_t": manual.scoring.significant(title), "_s": manual.scoring.significant(series), "_a": set()}


def test_band_mit_v_vor_der_nummer():
    books = [_book(i, f"Dungeon Girls Vol. {i}", str(i)) for i in (7, 9, 11, 17)]
    assert manual.suggest("Dungeon Girls v09 (Audiobook) [Troglodyte]", books)[0]["book_id"] == 9


def test_kopie_des_bestands_wird_erkannt():
    books = [_book(1, "Harry Potter und der Stein der Weisen", "1", 1, 18, 570_000_000, "Rufus Beck", "Harry Potter - Rufus Beck"),
             _book(2, "Harry Potter und der Stein der Weisen", "1", 1, 109, 619_000_000, "Felix von Manteuffel", "Harry Potter")]
    found = manual.suggest("Harry_Potter_1-Harry_Potter_und_der_Stein_der_Weisen", books, n=12)
    assert {s["narrator"] for s in found} == {"Rufus Beck", "Felix von Manteuffel"}
    assert manual.twin(619_500_000, 109, found)["book_id"] == 2
    assert manual.twin(619_500_000, 106, found) is None  # andere Dateien: keine Kopie
    assert manual.twin(700_000_000, 109, found) is None


def test_kopie_im_unterordner_ueber_den_elternordner():
    books = [_book(5, "Harry Potter and the Sorcerer's Stone, Book 1", "1", 1, 17, 1_200_000_000, "Jim Dale", "Harry Potter")]
    assert manual.suggest("1. The Sorcerer's Stone", books, n=12) == []
    text = "Harry.Potter.by.J.K.Rowling.(Immersive.SFX.Audio).read.by.Jim.Dale 1. The Sorcerer's Stone"
    assert manual.twin(1_200_100_000, 17, [], books, text)["book_id"] == 5
    assert manual.twin(1_200_100_000, 17, [], books, "1. Ganz anderes Buch") is None


def test_anderes_buch_gleicher_groesse_ist_keine_kopie():
    books = [{**_book(7, "The Girl Who Was Taken", None, 1, 1, 300_000_000, "Nina Alvamar", ""), "_a": {"charlie", "donlea"}}]
    name = "David Lagercrantz - The Girl Who Takes an Eye for an Eye (Simon Vance)"
    assert manual.twin(301_000_000, 1, manual.suggest(name, books, n=12), books, name) is None
    # zwei von drei Titelwörtern reichen ohne den Autor auch nicht, mit ihm schon
    books = [{**_book(8, "The Girl Who Lived", None, 1, 1, 300_000_000, None, ""), "_a": {"christopher", "greyson"}}]
    assert manual.twin(301_000_000, 1, manual.suggest(name, books, n=12), books, name) is None
    assert manual.twin(301_000_000, 1, [], books, "Christopher Greyson - Girl Lived")["book_id"] == 8


def test_uebernommene_ordner_und_ebooks_gelten_als_vorhanden(tmp_path, monkeypatch):
    db.init()
    c = db.conn()
    entry, lib = tmp_path / "eingang", tmp_path / "lib"
    _audio(entry / "Uebernommen Test Eins")
    (entry / "Uebernommen Test Zwei").mkdir()
    (entry / "Uebernommen Test Zwei" / "x.epub").write_bytes(b"e" * 321)
    (lib / "Zwei").mkdir(parents=True)
    (lib / "Zwei" / "Zwei.epub").write_bytes(b"e" * 321)
    monkeypatch.setattr(manual, "roots", lambda: [("Eingang", entry)])
    from abw import libraries
    monkeypatch.setattr(libraries, "root", lambda b: lib)
    one = c.execute("INSERT INTO book(lang, title, author, owned, rel_path, num_files, size) VALUES('en','Uebernommen Test Eins','A',1,'Eins',1,5)").lastrowid
    two = c.execute("INSERT INTO book(lang, title, author, owned, rel_path, epub) VALUES('en','Uebernommen Test Zwei','A',1,'Zwei',1)").lastrowid
    src = entry / "Uebernommen Test Eins"
    c.execute("INSERT INTO download(book_id, source, indexer, release_title, marker, state, created, updated, origin, origin_sig)"
              " VALUES(?,'manual','Handimport','R','abw-taken-test','done','2026','2026',?,?)", (one, str(src), manual.signature(src)))
    try:
        got = {x["name"]: x["twin"] for x in manual.folders(refresh=True)}
        assert got["Uebernommen Test Eins"]["book_id"] == one and got["Uebernommen Test Eins"]["taken"]
        assert got["Uebernommen Test Zwei"]["book_id"] == two
        # Neue Datei im Ordner, anderes EPUB: beide stehen wieder zur Wahl
        (src / "02.mp3").write_bytes(b"neu")
        (entry / "Uebernommen Test Zwei" / "x.epub").write_bytes(b"e" * 400)
        assert [x["twin"] for x in manual.folders(refresh=True)] == [None, None]
    finally:
        c.execute("DELETE FROM download WHERE marker='abw-taken-test'")
        c.execute("DELETE FROM book WHERE id IN (?,?)", (one, two))
        manual._cache.update(at=0.0, items=[])


def test_aenderungsverlauf_wird_uebersetzt():
    from abw import api
    assert api.TRANSLATE.match("/api/journal") and api.TRANSLATE.match("/api/journal/3")
