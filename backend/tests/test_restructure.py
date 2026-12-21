"""Ordnerstruktur prüfen: Vorschläge alt → neu, Umzug per rename mit Meldung an Audiobookshelf, Rücknahme."""
import os

os.environ["ABW_NO_TASKS"] = "1"

import pytest

from abw import abs as abs_mod
from abw import config, db, restructure


class FakeAbs:
    """Audiobookshelf mit einem Element je Buch; der Ordner-Wächter übernimmt den gemeldeten Pfad."""
    def __init__(self):
        self.items, self.patched, self.follow = {}, [], True

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url, **kw):
        item = self.items[url.rsplit("/", 1)[1]]
        return type("R", (), {"raise_for_status": lambda s: s, "json": lambda s: item})()

    def patch(self, url, json=None):
        self.patched.append((url, json))
        self.items[url.split("/")[3]]["media"]["metadata"].update(json["metadata"])
        return type("R", (), {"raise_for_status": lambda s: s})()


@pytest.fixture
def lib(tmp_path, monkeypatch):
    db.init()
    c = db.conn()  # die Test-Datenbank ist geteilt: Downloads und Bücher anderer Tests sollen nicht mitzählen
    c.execute("DELETE FROM download")
    c.execute("UPDATE book SET owned=0")
    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setattr(config, "LIBRARY_ROOT", {"en": root, "de": root})
    monkeypatch.setattr(config, "LIBS", {})
    monkeypatch.setattr(config, "FOLDER_SERIES", "{series}/<Book {seq} - >{title}")
    monkeypatch.setattr(config, "FOLDER_SINGLE", "Standalone - {author}/{title}")
    monkeypatch.setattr(config, "FOLDER_SAFE", False)
    monkeypatch.setattr(config, "IMPORT_ENABLED", True)
    fake = FakeAbs()
    monkeypatch.setattr(abs_mod, "_client", lambda: fake)

    def scan(lang, path):
        rel = os.path.relpath(path, root)
        for item in fake.items.values():
            if fake.follow and item["_dir"] == item["_old"]:
                item["relPath"], item["_dir"] = rel, rel
                item["media"]["metadata"]["series"] = [{"name": rel.split("/")[0], "sequence": None}]  # liest den Ordner
    monkeypatch.setattr(abs_mod, "scan", scan)
    monkeypatch.setattr(restructure.time, "sleep", lambda s: None)
    monkeypatch.setattr(restructure, "WAIT", 0)
    monkeypatch.setattr(restructure, "LATER", 0)
    return root, fake


def add_book(root, fake, title, rel, series=None, seq=None, author="Ann Author", files=("a.m4b",)):
    c = db.conn()
    eid = None
    if series:
        sid = c.execute("INSERT INTO series(name, norm) VALUES(?,?)", (series, f"{series}-{os.urandom(4).hex()}")).lastrowid
        eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,?,?,?)", (sid, "en", series, f"{series}{sid}")).lastrowid
    item = f"li_{os.urandom(6).hex()}"
    bid = c.execute("INSERT INTO book(edition_id, lang, title, author, sequence, seq, owned, rel_path, abs_item_id) VALUES(?,?,?,?,?,?,1,?,?)",
                    (eid, "en", title, author, seq, float(seq) if seq else None, rel, item)).lastrowid
    (root / rel).mkdir(parents=True)
    for f in files:
        (root / rel / f).write_bytes(b"x")
    fake.items[item] = {"relPath": rel, "_dir": rel, "media": {"metadata": {"title": title, "subtitle": None,
                        "series": [{"name": series or "", "sequence": seq}] if series else []}}}

    def follow_old():
        fake.items[item]["_old"] = fake.items[item]["_dir"]
    follow_old()
    return bid, item, follow_old


def prop(bid):
    o = restructure.overview(limit=100000)
    return next((p for p in o["ready"] + o["blocked"] if p["book_id"] == bid), None)


def test_vorschlag_und_gleichwertige_namen(lib):
    root, fake = lib
    ok, _, _ = add_book(root, fake, "Die drei ??? und der Super-Papagei", "Die drei ???/Book 1 - Die drei ??? und der Super-Papagei",
                        series="Die drei ???", seq="1")
    off, _, _ = add_book(root, fake, "Wyrd Sisters", "Pratchett misc/Wyrd Sisters", series="Discworld Witches", seq="2")
    single, _, _ = add_book(root, fake, "Solo Book", "Solo Book")
    assert prop(ok) is None  # «???» fällt im Schema weg, gilt aber als gleich
    p = prop(off)
    assert p["to"] == "Discworld Witches/Book 2 - Wyrd Sisters" and p["kind"] == "group" and not p["problems"]
    assert prop(single)["to"] == "Standalone - Ann Author/Solo Book"


def test_verschieben_behaelt_element_und_serie_und_laesst_sich_zuruecknehmen(lib):
    root, fake = lib
    bid, item, follow_old = add_book(root, fake, "The Hobbit", "Tolkien/Book? - The Hobbit", series="Middle-earth", seq="1")
    (root / "Tolkien/Book? - The Hobbit/a.m4b").unlink()
    seed = root.parent / "seed.m4b"  # Datei des seedenden Torrents
    seed.write_bytes(b"x")
    os.link(seed, root / "Tolkien/Book? - The Hobbit/a.m4b")
    r = restructure.move(bid)
    assert r["abs_ok"]
    new = root / "Middle-earth/Book 1 - The Hobbit"
    assert (new / "a.m4b").stat().st_nlink > 1  # Hardlink bleibt Hardlink
    assert not (root / "Tolkien").exists()  # leer gewordener Ordner entfernt
    assert db.conn().execute("SELECT rel_path FROM book WHERE id=?", (bid,)).fetchone()[0] == "Middle-earth/Book 1 - The Hobbit"
    assert fake.items[item]["media"]["metadata"]["series"] == [{"name": "Middle-earth", "sequence": "1"}]  # Serie zurückgeschrieben
    assert prop(bid) is None
    mid = db.conn().execute("SELECT id FROM folder_move WHERE book_id=?", (bid,)).fetchone()[0]
    follow_old()
    restructure.undo(mid)
    assert (root / "Tolkien/Book? - The Hobbit/a.m4b").exists() and not new.exists()
    with pytest.raises(LookupError):
        restructure.undo(mid)


def test_hindernisse(lib):
    root, fake = lib
    a, _, _ = add_book(root, fake, "Dune", "Dune Sequence/Book 1 - Dune", series="Dune Saga", seq="1")
    b, _, _ = add_book(root, fake, "Dune", "Dune Sequence/Book 12 - Dune", series="Dune Saga", seq="1")
    assert "Ein anderes Buch bekäme denselben Ordner" in prop(a)["problems"]
    with pytest.raises(ValueError):
        restructure.move(b)
    c, _, _ = add_book(root, fake, "Outer", "Wrong Place/Outer", series="Outer Saga", seq="1")
    add_book(root, fake, "Inner", "Wrong Place/Outer/Inner", series="Outer Saga", seq="2")
    assert "Im Ordner liegen weitere Bücher" in prop(c)["problems"]
    d, _, _ = add_book(root, fake, "Taken", "Somewhere/Taken", series="Taken Saga", seq="1")
    (root / "Taken Saga/Book 1 - Taken").mkdir(parents=True)
    with pytest.raises(ValueError, match="überschreibt nichts"):
        restructure.move(d)
    assert (root / "Somewhere/Taken/a.m4b").exists()


def test_audiobookshelf_uebernimmt_nicht(lib):
    root, fake = lib
    bid, _, _ = add_book(root, fake, "Slow", "Elsewhere/Slow", series="Slow Saga", seq="3")
    fake.follow = False
    r = restructure.move(bid)
    assert not r["abs_ok"] and "noch nicht" in r["text"]
    assert (root / "Slow Saga/Book 3 - Slow/a.m4b").exists()


def test_sammelumzug_laeuft_im_hintergrund(lib):
    root, fake = lib
    a, _, _ = add_book(root, fake, "First", "Misc/First", series="Batch Saga", seq="1")
    b, _, _ = add_book(root, fake, "Second", "Misc/Second", series="Batch Saga", seq="2")
    r = restructure.move_many([a, b, a])
    assert r["job"]["total"] == 2
    restructure._thread.join(5)
    job = restructure.overview()["job"]
    assert not job["running"] and job["done"] == 2 and job["text"] == "2 verschoben"
    assert (root / "Batch Saga/Book 2 - Second/a.m4b").exists()
    restructure._job["running"] = True  # zweiter Start während eines Laufs
    try:
        with pytest.raises(ValueError):
            restructure.move_many([a])
    finally:
        restructure._job["running"] = False


def test_alle_verschieben_pausiert_wartet_und_stellt_zurueck(lib, monkeypatch):
    from abw import tasks
    root, fake = lib
    a, _, _ = add_book(root, fake, "Erster", "Lose/Erster", series="Pause Saga", seq="1")
    b, _, _ = add_book(root, fake, "Zweiter", "Lose/Zweiter", series="Pause Saga", seq="2")
    db.set_setting("auto_paused", "0")
    seen = []
    tasks._state["convert"]["running"] = True  # eine Umwandlung läuft noch

    def sleep(s):
        seen.append((db.stored("auto_paused"), restructure._job["waiting"]))
        tasks._state["convert"]["running"] = False
    monkeypatch.setattr(restructure.time, "sleep", sleep)
    try:
        restructure.move_all("group")
        restructure._thread.join(5)
    finally:
        tasks._state["convert"]["running"] = False
    assert seen[0] == ("1", "MP3 zu M4B umwandeln")  # pausiert, wartet auf die Umwandlung
    job = restructure.job()
    assert not job["running"] and job["done"] >= 2 and not job["paused"]
    assert (root / "Pause Saga/Book 1 - Erster/a.m4b").exists() and (root / "Pause Saga/Book 2 - Zweiter/a.m4b").exists()
    assert db.stored("auto_paused") == "0" and db.stored("folders_resume") == ""


def test_alle_verschieben_laesst_eine_vorherige_pause_stehen(lib):
    root, fake = lib
    add_book(root, fake, "Dritter", "Lose/Dritter", series="Ruhe Saga", seq="3")
    db.set_setting("auto_paused", "1")
    try:
        restructure.move_all("group")
        restructure._thread.join(5)
        assert db.stored("auto_paused") == "1"
        with pytest.raises(ValueError):
            restructure.move_all("alles")
    finally:
        db.set_setting("auto_paused", "0")


def test_neustart_mitten_im_umzug_hebt_die_pause_auf():
    db.init()
    db.set_setting("auto_paused", "1")
    db.set_setting("folders_resume", "0")
    restructure.resume()
    assert db.stored("auto_paused") == "0" and db.stored("folders_resume") == ""


def test_doppelpunkt_nur_mit_windows_sicheren_namen(lib, monkeypatch):
    root, fake = lib
    bid, _, _ = add_book(root, fake, "Eric Holler: Wo ist Lisa?", "Eric Holler/Book 1 - Eric Holler: Wo ist Lisa",
                         series="Eric Holler", seq="1")
    monkeypatch.setattr(config, "FOLDER_SAFE", False)
    assert prop(bid) is None
    monkeypatch.setattr(config, "FOLDER_SAFE", True)
    p = prop(bid)
    assert p["to"] == "Eric Holler/Book 1 - Eric Holler - Wo ist Lisa" and p["kind"] == "name"


def test_fragezeichen_und_punkt_am_ende_nur_mit_windows_sicheren_namen(lib, monkeypatch):
    root, fake = lib
    q, _, _ = add_book(root, fake, "Die drei ??? und der Super-Papagei", "Die drei ???/Book 1 - Die drei ??? und der Super-Papagei",
                       series="Die drei ???", seq="1")
    dot, _, _ = add_book(root, fake, "Tot.", "Der dunkle Turm/Book 3 - Tot.", series="Der dunkle Turm", seq="3")
    monkeypatch.setattr(config, "FOLDER_SAFE", False)
    assert prop(q) is None and prop(dot) is None
    monkeypatch.setattr(config, "FOLDER_SAFE", True)
    p = prop(q)
    assert p["to"] == "Die drei/Book 1 - Die drei und der Super-Papagei" and p["kind"] == "group"
    p = prop(dot)
    assert p["to"] == "Der dunkle Turm/Book 3 - Tot" and p["kind"] == "name"


def test_ordner_mit_allen_autoren_bleibt(lib, monkeypatch):
    root, fake = lib
    monkeypatch.setattr(config, "FOLDER_SINGLE", "{author}/{title}")
    both, _, _ = add_book(root, fake, "Relic", "Douglas Preston Lincoln Child/Relic", author="Douglas Preston, Lincoln Child")
    renamed, _, _ = add_book(root, fake, "Reliquary", "Douglas Preston Lincoln Child/Reliquary (alt)", author="Douglas Preston, Lincoln Child")
    one, _, _ = add_book(root, fake, "Solo", "Douglas Preston Lincoln Child/Solo", author="Douglas Preston")
    assert prop(both) is None
    assert prop(renamed)["to"] == "Douglas Preston Lincoln Child/Reliquary"
    assert prop(one)["to"] == "Douglas Preston/Solo"


def test_vorschlag_ignorieren(lib):
    root, fake = lib
    bid, _, _ = add_book(root, fake, "Wyrd Sisters", "Pratchett misc/Wyrd Sisters", series="Discworld Witches", seq="2")
    restructure.ignore(bid)
    o = restructure.overview(limit=100000)
    assert bid not in [p["book_id"] for p in o["ready"] + o["blocked"]]
    assert [p["book_id"] for p in o["ignored"]] == [bid] and o["ignored_count"] == 1
    db.conn().execute("UPDATE folder_ignore SET to_rel='anderes Ziel' WHERE book_id=?", (bid,))
    assert prop(bid) is not None  # anderes Ziel: der Vorschlag erscheint wieder
    restructure.ignore(bid)
    restructure.unignore(bid)
    assert prop(bid) is not None
    with pytest.raises(LookupError):
        restructure.ignore(999999)


def test_kurzfassung_fuer_die_uebersicht(lib, monkeypatch):
    root, fake = lib
    restructure._stale()
    bid, _, _ = add_book(root, fake, "Karte", "Lose/Karte", series="Karten Saga", seq="1")
    first = restructure.summary()
    assert first["ready_count"] >= 1 and first["kinds"]["group"] >= 1
    calls, real = [], restructure.overview
    monkeypatch.setattr(restructure, "overview", lambda limit=0: calls.append(1))
    assert restructure.summary() == first and not calls  # zwischengespeichert
    monkeypatch.setattr(restructure, "overview", real)
    restructure.ignore(bid)
    assert restructure.summary()["ready_count"] == first["ready_count"] - 1  # nach einer Änderung neu gezählt


def test_ohne_ablage_schalter_verschiebt_abw_nichts(lib, monkeypatch):
    root, fake = lib
    bid, _, _ = add_book(root, fake, "Locked", "Elsewhere/Locked", series="Locked Saga", seq="1")
    monkeypatch.setattr(config, "IMPORT_ENABLED", False)
    with pytest.raises(PermissionError):
        restructure.move(bid)
    with pytest.raises(ValueError, match="ABW_IMPORT_ENABLED"):
        restructure.move_many([bid])
    assert (root / "Elsewhere/Locked/a.m4b").exists() and not restructure.overview()["writable"]


def test_ordner_mit_zerlegten_umlauten_wird_gefunden(lib):
    import unicodedata
    root, fake = lib
    rel = "Rowling misc/Die Märchen von Beedle dem Barden"
    bid, item, follow_old = add_book(root, fake, "Die Märchen von Beedle dem Barden", "tmp-beedle", series="Hogwarts Library", seq="3")
    nfd = root / unicodedata.normalize("NFD", rel)  # so speichern manche NAS den Namen
    nfd.parent.mkdir(parents=True)
    (root / "tmp-beedle").rename(nfd)
    db.conn().execute("UPDATE book SET rel_path=? WHERE id=?", (rel, bid))
    fake.items[item].update(relPath=rel, _dir=rel)
    follow_old()
    restructure.move(bid)
    assert (root / "Hogwarts Library/Book 3 - Die Märchen von Beedle dem Barden/a.m4b").exists()
    assert not (root / "Rowling misc").exists()


def test_audiobookshelf_bestaetigt_spaeter_im_hintergrund(lib, monkeypatch):
    root, fake = lib
    bid, item, _ = add_book(root, fake, "Late", "Elsewhere/Late", series="Late Saga", seq="2")
    fake.follow = False
    monkeypatch.setattr(restructure, "LATER", 5)
    r = restructure.move(bid)
    assert not r["abs_ok"] and "Hintergrund" in r["text"]
    thread = restructure._later_thread
    fake.items[item]["relPath"] = "Late Saga/Book 2 - Late"  # der Scan kommt später doch an
    fake.items[item]["media"]["metadata"]["series"] = [{"name": "Late Saga", "sequence": None}]
    thread.join(10)
    assert db.conn().execute("SELECT abs_ok FROM folder_move WHERE book_id=?", (bid,)).fetchone()[0] == 1
    assert fake.items[item]["media"]["metadata"]["series"] == [{"name": "Late Saga", "sequence": "2"}]
