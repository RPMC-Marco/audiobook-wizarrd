"""Handimport: E-Book ersetzen, Eingang aufräumen, Ausgeblendetes zurückholen, Lesung an Spielzeit und Sprecher erkennen.
«Kein E-Book vorhanden»: zählt nicht als fehlend und wird nicht gesucht."""
import shutil

import pytest

from abw import api, audible, config, db, ebook, editions, manual, verify
from test_editions import A, B, world  # noqa: F401 - Fixture
from test_github_46_ebook import _book, _wait, lib, make_epub  # noqa: F401 - Fixture


def test_e_book_ersetzen_legt_das_alte_in_den_papierkorb(lib, tmp_path):
    c, root, _, entry = lib
    bid = _book(c, "Tausch Buch", 1, "Ann Author/Tausch Buch")
    folder = root / "Ann Author" / "Tausch Buch"
    folder.mkdir(parents=True)
    (folder / "alt.epub").write_bytes(b"alt")
    (entry / "Neu").mkdir()
    make_epub(entry / "Neu" / "neu.epub", "Tausch Buch")
    with pytest.raises(ValueError, match="schon ein EPUB"):
        manual.start(str(entry / "Neu"), bid)
    assert (folder / "alt.epub").read_bytes() == b"alt"
    manual.start(str(entry / "Neu"), bid, replace=True)
    assert [p.name for p in folder.iterdir()] == ["Tausch Buch.epub"]
    assert [p.read_bytes() for p in (tmp_path / "papierkorb").rglob("alt.epub")] == [b"alt"]


def test_e_book_ersetzen_stellt_bei_fehler_das_alte_zurueck(lib, monkeypatch):
    c, root, _, entry = lib
    bid = _book(c, "Fehler Buch", 1, "F")
    (root / "F").mkdir()
    (root / "F" / "Fehler Buch.epub").write_bytes(b"alt")
    (entry / "Neu").mkdir()
    make_epub(entry / "Neu" / "neu.epub", "Fehler Buch")

    def kaputt(*a):
        raise OSError("Platte voll")
    monkeypatch.setattr(shutil, "copyfile", kaputt)
    with pytest.raises(OSError):
        manual.start(str(entry / "Neu"), bid, replace=True)
    assert (root / "F" / "Fehler Buch.epub").read_bytes() == b"alt"
    # Zwei E-Books im Ordner: ABW rät nicht, welches weg soll
    (root / "F" / "zweites.epub").write_bytes(b"x")
    with pytest.raises(ValueError, match="2 EPUBs"):
        manual.start(str(entry / "Neu"), bid, replace=True)
    assert len(list((root / "F").glob("*.epub"))) == 2


def test_loeschen_nur_im_eingang(lib):
    c, _, src, entry = lib
    (entry / "Weg").mkdir()
    (entry / "Weg" / "01.mp3").write_bytes(b"x")
    (src / "Torrent").mkdir()
    (src / "Torrent" / "01.mp3").write_bytes(b"x")
    items = {x["name"]: x["removable"] for x in manual.folders(refresh=True)}
    assert items == {"Weg": True, "Torrent": False}
    with pytest.raises(ValueError, match="Eingangsordner"):
        manual.discard(str(src / "Torrent"))
    with pytest.raises(ValueError):
        manual.discard(str(entry))
    manual.discard(str(entry / "Weg"))
    assert not (entry / "Weg").exists() and list((entry / manual.TRASH).rglob("01.mp3")) and (src / "Torrent" / "01.mp3").exists()


def test_ausgeblendetes_wieder_zeigen(lib):
    _, _, _, entry = lib
    (entry / "Ordner").mkdir()
    (entry / "Ordner" / "01.mp3").write_bytes(b"x")
    p = str(entry / "Ordner")
    manual.hide(p)
    manual.hide(str(entry / "gibt es nicht mehr"))
    assert manual.folders(refresh=True) == [] and manual.hidden() == [{"path": p, "title": "Ordner"}]
    manual.hide(p, False)
    assert len(manual.folders()) == 1 and manual.hidden() == []


@pytest.fixture
def ordner(world, tmp_path, monkeypatch):  # noqa: F811
    c, sid, eid = world
    entry, use = tmp_path / "eingang", tmp_path / "usenet"
    entry.mkdir()
    use.mkdir()
    monkeypatch.setattr(config, "IMPORT_ROOT", entry)
    monkeypatch.setattr(config, "USENET_COMPLETE_ROOT", use)
    monkeypatch.setattr(config, "TORRENT_COMPLETE_ROOT", tmp_path / "keiner")
    monkeypatch.setattr(manual.plugins, "sources", lambda: [])
    manual._cache["at"] = 0.0
    manual._jobs.clear()
    probe = {"minutes": 1000, "tags": {}}
    monkeypatch.setattr(verify, "probe", lambda f: {"duration": probe["minutes"] * 60, "tags": probe["tags"]})
    audible.sync_edition(eid)

    def make(name, minutes, **tags):
        probe.update(minutes=minutes, tags=tags)
        (entry / name).mkdir(exist_ok=True)
        (entry / name / "01.m4b").write_bytes(b"x")
        return str(entry / name)
    return c, make


def _vol(c, seq):
    return dict(c.execute("SELECT * FROM book WHERE seq=? AND owned=0", (seq,)).fetchone())


def test_lesung_am_sprecher_und_an_der_spielzeit(ordner):
    c, make = ordner
    b = _vol(c, 1)
    assert b["narrator"] == B  # Regel ohne Bestand: die längste Ausgabe
    best = manual.evidence(make(f"Stieg Autor - Dragon Tattoo ({A})", 978), [b["id"]])["best"]
    assert (best["asin"], best["named"], best["fits"]) == ("B0VANCE001", True, True)
    # Ohne Namen reicht die Spielzeit, wenn sie nur zu einer Lesung passt; Sprecher auch aus den Tags
    assert manual.evidence(make("Dragon Tattoo", 978), [b["id"]])["best"]["asin"] == "B0VANCE001"
    assert manual.evidence(make("Dragon Tattoo", 978, composer=A), [b["id"]])["best"]["named"]
    # geführte Ausgabe: kein Wechsel nötig. Sprecher genannt, Spielzeit passt nicht: keine Entscheidung
    assert manual.evidence(make("Dragon Tattoo", 1128), [b["id"]])["best"]["asin"] is None
    assert manual.evidence(make(f"Dragon Tattoo ({A})", 1128), [b["id"]])["best"] is None
    assert manual.evidence(make("Dragon Tattoo", 400), [b["id"]])["best"] is None


def test_uebernehmen_mit_anderer_lesung_stellt_den_band_um(ordner):
    c, make = ordner
    b = _vol(c, 1)
    path = make(f"Dragon Tattoo ({A})", 978)
    manual.start(path, b["id"], "B0VANCE001")
    _wait(path)
    assert _vol(c, 1)["narrator"] == A and c.execute("SELECT COUNT(*) FROM download WHERE book_id=?", (b["id"],)).fetchone()[0] == 1
    c.execute("DELETE FROM download")


def test_eingang_automatisch_nimmt_die_passende_lesung(ordner, monkeypatch):
    c, make = ordner
    make(f"Stieg Autor - Dragon Tattoo ({A})", 978)
    monkeypatch.setattr(db, "setting", lambda k, *a: "1" if k == "auto_manual_import" else "0")
    monkeypatch.setattr(manual, "settled", lambda d: True)
    calls = []
    monkeypatch.setattr(manual, "start", lambda path, bid, asin=None: calls.append((bid, asin)) or {"text": "ok"})
    c.execute("DELETE FROM manual_auto")
    manual.auto()
    assert calls == [(_vol(c, 1)["id"], "B0VANCE001")]


def test_kein_e_book_vorhanden(lib, monkeypatch):
    c, root, _, _ = lib
    c.execute("DELETE FROM ebook_search")
    a, b = _book(c, "Mit Suche", 1, "A"), _book(c, "Waldgeräusche", 1, "B")
    gone = _book(c, "Fehlt Selbst")
    due = lambda: {r["id"] for r in c.execute(ebook.AUTO_CANDIDATES, (ebook._now(),))}
    assert due() >= {a, b}
    assert ebook.set_none([b, gone], True) == 1 and ebook.set_none([b], True) == 0
    assert a in due() and b not in due()
    monkeypatch.setattr(api, "me", lambda r: {"id": 0})
    monkeypatch.setattr(api, "load", lambda uid=None: {})
    items = {x["id"]: x["no_ebook"] for x in api.ebook_missing(None)["items"]}
    assert items[a] is False and items[b] is True and gone not in items
    assert ebook.set_none([b], False) == 1 and b in due()


def test_nur_fuer_administratoren():
    for path in ("/api/ebooks", "/api/ebooks/none", "/api/manual/trash", "/api/manual/evidence"):
        assert not api.USER_READ.match(path) and not api.USER_WRITE.match(path)


def test_e_book_schlaegt_den_genannten_band_vor():
    from test_manual import _book as buch
    books = [{**buch(i, f"Savage Dawn {i}", str(i), 1, 1, 5, None, "Savage Dawn"), "epub": int(i == 6)} for i in range(1, 8)]
    assert manual.suggest("Savage Dawn 6 (epub)", books, ebook=True)[0]["book_id"] == 6
    assert manual.suggest("Savage Dawn 4", books, ebook=True)[0]["book_id"] == 4
