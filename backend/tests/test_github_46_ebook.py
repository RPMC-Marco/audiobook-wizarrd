"""GitHub #46, zweiter Teil: EPUB aus dem Hörbuch-Download, E-Book-Ordner im Handimport, NZB unter dem Buchnamen,
Verlauf im Usenet-Programm leeren, Eingang automatisch übernehmen."""
import os
import time
import zipfile
from pathlib import Path

os.environ["ABW_NO_TASKS"] = "1"

import pytest

from abw import cleanup, config, db, importer, manual, search, usenet


def make_epub(path, title, author="Ann Author", lang="en"):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                                             '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("OEBPS/content.opf", '<package xmlns="http://www.idpf.org/2007/opf"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                                        f"<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator><dc:language>{lang}</dc:language></metadata></package>")
    return path


@pytest.fixture
def lib(tmp_path, monkeypatch):
    db.init()
    c = db.conn()
    for t in ("download", "ebook_job", "manual_auto", "manual_hidden"):
        c.execute(f"DELETE FROM {t}")
    c.execute("UPDATE book SET owned=0")
    root, src, entry = tmp_path / "lib", tmp_path / "usenet", tmp_path / "eingang"
    for p in (root, src, entry):
        p.mkdir()
    monkeypatch.setattr(config, "LIBRARY_ROOT", {"en": root, "de": root})
    monkeypatch.setattr(config, "LIBS", {})
    monkeypatch.setattr(config, "FOLDER_SINGLE", "{author}/{title}")
    monkeypatch.setattr(config, "IMPORT_ENABLED", True)
    monkeypatch.setattr(config, "IMPORT_HARDLINK", False)
    monkeypatch.setattr(config, "USENET_COMPLETE_ROOT", src)
    monkeypatch.setattr(config, "TORRENT_COMPLETE_ROOT", tmp_path / "keintorrent")
    monkeypatch.setattr(config, "IMPORT_ROOT", entry)
    monkeypatch.setattr(config, "LIBRARY_TRASH", tmp_path / "papierkorb")  # sonst der Standard /library-root
    monkeypatch.setattr(manual.plugins, "sources", lambda: [])
    monkeypatch.setattr("abw.abs.scan", lambda *a, **k: None)
    manual._cache["at"] = 0.0
    manual._jobs.clear()
    return c, root, src, entry


def _book(c, title, owned=0, rel=None):
    return c.execute("INSERT INTO book(lang, title, author, owned, rel_path) VALUES('en', ?, 'Ann Author', ?, ?)", (title, owned, rel)).lastrowid


def test_epub_aus_dem_hoerbuch_download_wird_mit_abgelegt(lib):
    c, root, src, _ = lib
    bid = _book(c, "Epub Mit")
    (src / "abw-x-1").mkdir()
    (src / "abw-x-1" / "01.m4b").write_bytes(b"x" * 10)
    make_epub(src / "abw-x-1" / "irgendwas.epub", "Epub Mit")
    book = search.book_ctx(bid)[0]
    assert importer.plan(book, {"source": "usenet", "marker": "abw-x-1"})["ebook"] == "irgendwas.epub"
    importer.execute(book, {"source": "usenet", "marker": "abw-x-1"})
    assert sorted(p.name for p in (root / "Ann Author" / "Epub Mit").iterdir()) == ["01.m4b", "Epub Mit.epub", "metadata.json"]
    assert c.execute("SELECT epub FROM book WHERE id=?", (bid,)).fetchone()[0] == 1


def test_bei_mehreren_epubs_nur_das_passende(lib):
    c, root, src, _ = lib
    bid = _book(c, "Zwei Epubs")
    book = search.book_ctx(bid)[0]
    (src / "abw-x-2" / "eBook").mkdir(parents=True)
    (src / "abw-x-2" / "01.m4b").write_bytes(b"x")
    make_epub(src / "abw-x-2" / "eBook" / "a.epub", "Zwei Epubs")
    make_epub(src / "abw-x-2" / "eBook" / "b.epub", "Ganz Anderes Buch")
    assert importer.download_epub(src / "abw-x-2", book).name == "a.epub"  # Sammel-Release: das passende
    importer.execute(book, {"source": "usenet", "marker": "abw-x-2"})
    assert (root / "Ann Author" / "Zwei Epubs" / "Zwei Epubs.epub").read_bytes() == (src / "abw-x-2" / "eBook" / "a.epub").read_bytes()
    (src / "abw-x-6").mkdir()
    make_epub(src / "abw-x-6" / "a.epub", "Zwei Epubs")
    make_epub(src / "abw-x-6" / "b.epub", "Zwei Epubs", author="Ann Author ")  # zwei passende: lieber keins
    assert importer.download_epub(src / "abw-x-6", book) is None
    for part in ("CD1", "CD2"):  # dieselbe Datei in jedem Teilordner zählt einmal
        (src / "abw-x-7" / part).mkdir(parents=True)
        make_epub(src / "abw-x-7" / part / "same.epub", "Irgendwas")
    assert importer.download_epub(src / "abw-x-7", book).name == "same.epub"
    (src / "abw-x-3").mkdir()
    (src / "abw-x-3" / "kaputt.epub").write_bytes(b"kein zip")
    assert importer.download_epub(src / "abw-x-3", book) is None


def test_vorhandenes_epub_bleibt_beim_dazulegen(lib):
    c, root, src, _ = lib
    bid = _book(c, "Schon Da")
    folder = root / "Ann Author" / "Schon Da"
    folder.mkdir(parents=True)
    (folder / "alt.epub").write_bytes(b"alt")  # vorab geladenes E-Book, noch ohne Hörbuch
    (src / "abw-x-4").mkdir()
    (src / "abw-x-4" / "01.m4b").write_bytes(b"x")
    make_epub(src / "abw-x-4" / "neu.epub", "Schon Da")
    book = search.book_ctx(bid)[0]
    assert importer.plan(book, {"source": "usenet", "marker": "abw-x-4"})["ebook"] is None
    importer.execute(book, {"source": "usenet", "marker": "abw-x-4"})
    assert sorted(p.name for p in folder.iterdir()) == ["01.m4b", "alt.epub", "metadata.json"]


def test_ersetzen_behaelt_das_epub_des_alten_ordners(lib):
    c, root, src, _ = lib
    bid = _book(c, "Ersetzt", owned=1, rel="Ann Author/Ersetzt")
    folder = root / "Ann Author" / "Ersetzt"
    folder.mkdir(parents=True)
    (folder / "alt.m4b").write_bytes(b"alt")
    (folder / "Ersetzt.epub").write_bytes(b"epub")
    (src / "abw-x-5").mkdir()
    (src / "abw-x-5" / "neu.m4b").write_bytes(b"neu")
    importer.replace(search.book_ctx(bid)[0], {"source": "usenet", "marker": "abw-x-5"})
    assert sorted(p.name for p in folder.iterdir()) == ["Ersetzt.epub", "metadata.json", "neu.m4b"]


def test_handimport_zeigt_und_uebernimmt_e_book_ordner(lib):
    c, root, _, entry = lib
    bid = _book(c, "Nur Lesen", owned=1, rel="Ann Author/Nur Lesen")
    (root / "Ann Author" / "Nur Lesen").mkdir(parents=True)
    (root / "Ann Author" / "Nur Lesen" / "a.m4b").write_bytes(b"x")
    (entry / "Nur Lesen (epub)").mkdir()
    make_epub(entry / "Nur Lesen (epub)" / "nur.epub", "Nur Lesen")
    items = [x for x in manual.folders(refresh=True) if x["root"] == "Eingang"]
    assert [(x["kind"], x["files"]) for x in items] == [("ebook", 1)]
    assert items[0]["suggestions"][0]["book_id"] == bid
    job = manual.start(items[0]["path"], bid)
    assert job["text"] == "E-Book abgelegt: Nur Lesen.epub"
    assert (root / "Ann Author" / "Nur Lesen" / "Nur Lesen.epub").is_file()
    assert (entry / "Nur Lesen (epub)" / "nur.epub").is_file()  # Quelle bleibt
    assert c.execute("SELECT epub FROM book WHERE id=?", (bid,)).fetchone()[0] == 1
    assert c.execute("SELECT state, source FROM ebook_job WHERE book_id=?", (bid,)).fetchone()[:] == ("done", "manual")
    with pytest.raises(ValueError, match="schon ein EPUB"):
        manual.start(items[0]["path"], bid)


def test_e_book_ohne_hoerbuch_im_bestand_wird_abgewiesen(lib):
    c, _, _, entry = lib
    bid = _book(c, "Fehlt Noch")
    (entry / "Fehlt Noch").mkdir()
    make_epub(entry / "Fehlt Noch" / "x.epub", "Fehlt Noch")
    with pytest.raises(ValueError, match="nicht im Bestand"):
        manual.start(str(entry / "Fehlt Noch"), bid)


def test_nzb_heisst_nach_dem_buch(monkeypatch):
    sent = {}
    monkeypatch.setattr(usenet, "_sab", lambda mode, files=None, **p: sent.update(files=files, **p) or {"nzo_ids": ["SABnzbd_nzo_1"]})
    monkeypatch.setattr("abw.dlclients.usenet_client", lambda: "sabnzbd")
    assert usenet.submit(b"<nzb/>", "abw-7-aaaa0000", "Project Hail Mary: A Novel") == "SABnzbd_nzo_1"
    assert sent["files"]["name"][0] == "Project Hail Mary - A Novel.nzb" and sent["nzbname"] == "abw-7-aaaa0000"
    assert usenet.nzb_filename(None) == "download.nzb"


def test_verlauf_nur_fuer_abgeschlossene_auftraege_von_abw(lib, monkeypatch):
    c, _, _, _ = lib
    bid = _book(c, "Verlauf")
    for marker, state, nzo in (("abw-v-1", "done", "nzo_done"), ("abw-v-2", "failed", "nzo_failed"), ("abw-v-3", "downloading", "nzo_busy"),
                               ("abw-v-4", "imported", "nzo_imported")):
        c.execute("INSERT INTO download(book_id, source, release_title, marker, client_id, state, created, updated)"
                  " VALUES(?, 'usenet', 'x', ?, ?, ?, '2026', '2026')", (bid, marker, nzo, state))
    c.execute("INSERT INTO ebook_job(book_id, release_title, marker, client_id, state, created, updated, source)"
              " VALUES(?, 'x', 'abw-ebook-v', 'nzo_epub', 'rejected', '2026', '2026', 'usenet')", (bid,))
    calls = []

    def sab(mode, files=None, **p):
        calls.append((mode, p))
        if p.get("name") == "delete":
            return {"status": True}
        return {"history": {"slots": [{"nzo_id": n} for n in ("nzo_done", "nzo_failed", "nzo_epub", "nzo_busy", "nzo_sonarr")]}}
    monkeypatch.setattr(usenet, "_sab", sab)
    monkeypatch.setattr("abw.dlclients.usenet_client", lambda: "sabnzbd")
    assert cleanup.finished_usenet_ids() >= {"nzo_done", "nzo_failed", "nzo_epub"}
    assert cleanup.clear_sab_history() == 3
    deleted = [p for m, p in calls if p.get("name") == "delete"]
    assert deleted == [{"name": "delete", "value": "nzo_done,nzo_epub,nzo_failed", "del_files": 0}]


def test_verlauf_schalter_steht_auf_aus():
    assert db.DEFAULTS["auto_sab_history"] == "0" and db.DEFAULTS["auto_manual_import"] == "0"


def _old(path):
    past = time.time() - 3600
    for p in [path, *path.rglob("*")]:
        os.utime(p, (past, past))


def test_eingang_automatisch_nur_bei_eindeutiger_zuordnung(lib, monkeypatch):
    c, _, src, entry = lib
    db.set_setting("auto_manual_import", "1")
    monkeypatch.setattr("abw.tasks.request", lambda key: None)
    ok = _book(c, "Wanderer Unter Sternen")
    _book(c, "Ganz Anderes Werk")
    for name in ("Ann Author - Wanderer Unter Sternen", "Unklarer Ordner", "Ann Author - Noch Nicht Fertig"):
        (entry / name).mkdir()
        (entry / name / "01.mp3").write_bytes(b"x")
    _book(c, "Noch Nicht Fertig")
    _old(entry / "Ann Author - Wanderer Unter Sternen")
    _old(entry / "Unklarer Ordner")
    msg = manual.auto()
    assert "1 Ordner übernommen" in msg and "Wanderer Unter Sternen" in msg
    for _ in range(50):
        if not (manual._jobs.get(str(entry / "Ann Author - Wanderer Unter Sternen")) or {}).get("running"):
            break
        time.sleep(0.05)
    assert c.execute("SELECT book_id, indexer, state FROM download").fetchall()[0][:] == (ok, manual.INDEXER, "arrived")
    tried = {r["path"] for r in c.execute("SELECT path FROM manual_auto")}
    assert tried == {str(entry / "Ann Author - Wanderer Unter Sternen")}
    # Zweiter Lauf: derselbe Ordner nicht noch einmal, der noch beschriebene wartet
    assert manual.auto().startswith("Kein Ordner mit eindeutiger Zuordnung, 1 noch in Arbeit")
    db.set_setting("auto_manual_import", "0")
    assert manual.auto() == "Automatischer Handimport ist ausgeschaltet"


def test_klare_zuordnung():
    sug = lambda pts, owned=False, epub=False: {"points": pts, "owned": owned, "epub": epub, "book_id": 1, "title": "x"}
    assert manual.clear_match({"suggestions": [sug(200), sug(90)]})
    assert not manual.clear_match({"suggestions": [sug(200), sug(200)]})
    assert manual.clear_match({"suggestions": [sug(95), sug(70)]})
    assert not manual.clear_match({"suggestions": [sug(95), sug(85)]})  # zu knapp
    assert not manual.clear_match({"suggestions": [sug(75)]})  # Titel und Autor nicht beide getroffen
    assert not manual.clear_match({"suggestions": [sug(95, owned=True)]})  # Ersetzen bleibt beim Knopf
    assert not manual.clear_match({"suggestions": [sug(95)], "twin": {"book_id": 2}})
    assert manual.clear_match({"kind": "ebook", "suggestions": [sug(95, owned=True)]})
    assert not manual.clear_match({"kind": "ebook", "suggestions": [sug(95, owned=True, epub=True)]})
    assert not manual.clear_match({"kind": "ebook", "suggestions": [sug(95)]})


def test_teildateien_halten_den_ordner_zurueck(tmp_path):
    d = tmp_path / "x"
    d.mkdir()
    (d / "01.mp3").write_bytes(b"x")
    _old(d)
    assert manual.settled(d)
    (d / ".syncthing.02.mp3.tmp").write_bytes(b"x")
    _old(d)
    assert not manual.settled(d)


# ---------- Punkt 3: lose Einzeldateien, Punkt 6: Originale im Eingang entfernen ----------

def test_lose_einzeldateien_im_eingang(lib):
    c, _, src, entry = lib
    (entry / "Ann Author - Lose Datei.m4b").write_bytes(b"x" * 5)
    (entry / "Einzeln.mp3").write_bytes(b"x")
    (entry / "Notiz.txt").write_text("x")
    make_epub(entry / "Lose.epub", "Lose Lektuere")
    (src / "01 Track.mp3").write_bytes(b"x")  # zwei lose MP3: Teile eines Buchs, nicht anzeigen
    (src / "02 Track.mp3").write_bytes(b"x")
    items = {x["rel"]: x for x in manual.folders(refresh=True)}
    assert set(items) == {"Ann Author - Lose Datei.m4b", "Einzeln.mp3", "Lose.epub"}
    assert items["Ann Author - Lose Datei.m4b"]["name"] == "Ann Author - Lose Datei"
    assert (items["Ann Author - Lose Datei.m4b"]["kind"], items["Lose.epub"]["kind"]) == ("audio", "ebook")
    assert items["Lose.epub"]["name"] == "Ann Author - Lose Lektuere"


def _wait(path):
    for _ in range(100):
        if not (manual._jobs.get(str(path)) or {}).get("running"):
            return manual._jobs.get(str(path))
        time.sleep(0.05)


def test_lose_datei_bekommt_eigenen_ordner(lib, monkeypatch):
    c, _, src, entry = lib
    monkeypatch.setattr("abw.tasks.request", lambda key: None)
    bid = _book(c, "Lose Datei")
    f = entry / "Ann Author - Lose Datei.m4b"
    f.write_bytes(b"x" * 5)
    manual.start(str(f), bid)
    _wait(f)
    d = c.execute("SELECT marker, release_title, origin, origin_sig FROM download WHERE book_id=?", (bid,)).fetchone()
    assert [p.name for p in (src / d["marker"]).iterdir()] == ["Ann Author - Lose Datei.m4b"]
    assert (d["release_title"], d["origin"], d["origin_sig"]) == ("Ann Author - Lose Datei", str(f), "1:5")
    assert f.is_file()  # Quelle bleibt


def test_originale_nur_aus_dem_eingang_und_unveraendert(lib, monkeypatch):
    c, _, src, entry = lib
    book_dir = entry / "Buch"
    book_dir.mkdir()
    (book_dir / "01.mp3").write_bytes(b"abc")
    sig = manual.signature(book_dir)
    assert sig == "1:3"
    assert manual.removable(entry) == "Liegt nicht im Eingangsordner"  # nie der Eingang selbst
    assert manual.removable(src / "x") == "Das Original ist nicht mehr da"
    (src / "fremd").mkdir()
    assert manual.removable(src / "fremd") == "Liegt nicht im Eingangsordner"
    monkeypatch.setattr(config, "TORRENT_COMPLETE_ROOT", entry / "torrents")  # Download-Ziel im Eingang
    (entry / "torrents" / "seed").mkdir(parents=True)
    assert manual.removable(entry / "torrents" / "seed") == "Liegt in einem Download-Ziel"
    monkeypatch.setattr(manual.os, "access", lambda p, m: False)
    assert manual.removable(book_dir) == "Der Eingangsordner ist nur lesend eingebunden"
    assert manual.remove_origin(book_dir) is None and book_dir.is_dir()
    monkeypatch.undo()


def test_original_wandert_in_den_papierkorb_des_eingangs(lib):
    c, _, src, entry = lib
    book_dir = entry / "Buch"
    book_dir.mkdir()
    (book_dir / "01.mp3").write_bytes(b"abc")
    sig = manual.signature(book_dir)
    (book_dir / "02.mp3").write_bytes(b"neu")  # seit dem Kopieren verändert: bleibt
    assert manual.remove_origin(book_dir, sig) is None and book_dir.is_dir()
    dest = manual.remove_origin(book_dir, manual.signature(book_dir))
    assert dest and not book_dir.exists() and (Path(dest) / "01.mp3").is_file()
    assert Path(dest).parent.parent == entry / ".abw-papierkorb"
    loose = entry / "Lose.m4b"
    loose.write_bytes(b"x")
    dest = Path(manual.remove_origin(loose))
    assert dest.name == "Lose.m4b" and dest.parent.name == "Lose"
    names = {t["marker"] for t in cleanup.trash() if t["entry"]}
    assert names == {"Buch", "Lose"}
    assert cleanup.purge(0)["removed"] >= 2  # mit der Frist des Papierkorbs endgültig weg
    assert not any(t["entry"] for t in cleanup.trash())


def test_originale_nur_mit_schalter(lib):
    c, _, src, entry = lib
    book_dir = entry / "Buch"
    book_dir.mkdir()
    (book_dir / "01.mp3").write_bytes(b"abc")
    dl = [{"origin": str(book_dir), "origin_sig": manual.signature(book_dir)}]
    db.set_setting("auto_remove_originals", "0")
    assert manual.drop_originals(dl) == 0 and book_dir.is_dir()
    db.set_setting("auto_remove_originals", "1")
    try:
        assert manual.drop_originals(dl) == 1 and not book_dir.exists()
    finally:
        db.set_setting("auto_remove_originals", "0")
    assert db.DEFAULTS["auto_remove_originals"] == "0"
