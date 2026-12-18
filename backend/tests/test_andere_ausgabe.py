"""Ankunftsprüfung: andere Aufnahme desselben Buches, die Audible führt, wird mit deren Angaben abgelegt."""
from abw import asinmatch, verify

BOOK = dict(id=1, lang="en", title="Out of the Silent Planet", author="C. S. Lewis", series="Ransom Trilogy", sequence="1",
            seq=1.0, asin="B0F7RV88CH", narrator="Mark Bowen", runtime_min=417)
HEARD = "Out of the Silent Planet by C. S. Lewis. Copyright 1938. This unabridged recording was published by Blackstone. Read by Jeffrey Howard."


def product(asin, minutes, narrator, fmt="unabridged", title="Out of the Silent Planet", author="C. S. Lewis"):
    return {"asin": asin, "title": title, "language": "english", "runtime_length_min": minutes, "format_type": fmt,
            "authors": [{"name": author}], "narrators": [{"name": narrator}], "series": [{"sequence": "1"}],
            "release_date": "2001-02-27", "publisher_name": "Blackstone Publishing"}


def test_findet_die_ausgabe_mit_passender_laufzeit_und_sprecher(monkeypatch):
    monkeypatch.setattr(asinmatch, "_search", lambda lang, book, wide=False: [
        product("B0F7RV88CH", 417, "Mark Bowen"), product("B002VA9SHI", 328, "Geoffrey Howard"),
        product("B0DJDJ4QZM", 1023, "Alex Jennings", title="C. S. Lewis: The Space Trilogy")])
    alt = asinmatch.other_edition(BOOK, 328, HEARD)
    assert alt["asin"] == "B002VA9SHI" and alt["narrators"] == ["Geoffrey Howard"] and alt["minutes"] == 328


def test_genannter_sprecher_muss_passen(monkeypatch):
    monkeypatch.setattr(asinmatch, "_search", lambda lang, book, wide=False: [product("B002VA9SHI", 328, "Simon Vance")])
    assert asinmatch.other_edition(BOOK, 328, HEARD) is None


def test_gekuerzte_oder_zu_lange_ausgabe_zaehlt_nicht(monkeypatch):
    monkeypatch.setattr(asinmatch, "_search", lambda lang, book, wide=False: [
        product("B1", 328, "Geoffrey Howard", fmt="abridged"), product("B2", 360, "Geoffrey Howard")])
    assert asinmatch.other_edition(BOOK, 328, HEARD) is None


def test_zwei_passende_ausgaben_sind_nicht_eindeutig(monkeypatch):
    monkeypatch.setattr(asinmatch, "_search", lambda lang, book, wide=False: [product("B1", 328, "Geoffrey Howard"),
                                                                              product("B2", 330, "Geoffrey Howard")])
    assert asinmatch.other_edition(BOOK, 328, HEARD) is None


def _verify(monkeypatch, tmp_path, book, alt):
    (tmp_path / "01.mp3").write_bytes(b"x")
    monkeypatch.setattr(verify, "probe", lambda f: {"duration": 328 * 60, "tags": {"album": "Out of the Silent Planet", "artist": "C. S. Lewis"}})
    monkeypatch.setattr(verify, "decodes", lambda f, end: True)
    monkeypatch.setattr(verify, "_holes", lambda files: "")
    monkeypatch.setattr(verify, "intro", lambda f: {"language": "en", "probability": 0.99, "text": HEARD})
    seen = []
    monkeypatch.setattr(verify, "other_edition", lambda b, m, text: seen.append(text) or alt)
    return verify.verify(book, tmp_path), seen


ALT = {"asin": "B002VA9SHI", "title": "Out of the Silent Planet", "narrators": ["Geoffrey Howard"], "minutes": 328,
       "year": "2001", "publisher": "Blackstone Publishing"}


def test_andere_ausgabe_besteht_die_pruefung(monkeypatch, tmp_path):
    r, seen = _verify(monkeypatch, tmp_path, BOOK, ALT)
    assert r["verdict"] == "passed" and "Jeffrey Howard" in seen[0]
    ed = next(c for c in r["checks"] if c["name"] == "Ausgabe")
    assert ed["kind"] == "edition" and ed["asin"] == "B002VA9SHI" and ed["narrator"] == "Geoffrey Howard"
    assert next(c for c in r["checks"] if c["name"] == "Laufzeit")["status"] == "ok"


def test_ohne_passende_ausgabe_bleibt_der_hinweis(monkeypatch, tmp_path):
    r, _ = _verify(monkeypatch, tmp_path, BOOK, None)
    assert r["verdict"] == "rejected" and not any(c["name"] == "Ausgabe" for c in r["checks"])


def test_fassung_mit_festem_sprecher_sucht_keine_andere_ausgabe(monkeypatch, tmp_path):
    r, seen = _verify(monkeypatch, tmp_path, {**BOOK, "want_narr": "Mark Bowen"}, ALT)
    assert not seen and not any(c["name"] == "Ausgabe" for c in r["checks"])


def test_ablage_nimmt_asin_und_sprecher_der_ausgabe(monkeypatch):
    import json

    from abw import abs as abs_mod
    from abw import db, importer, notify, search
    db.init()
    c = db.conn()
    bid = c.execute("INSERT INTO book(lang, title, author, narrator, asin, audible_min, owned) VALUES('en','Silent Test','C. S. Lewis',"
                    "'Mark Bowen','B0F7RV88CH',417,0)").lastrowid
    checks = [{"name": "Ausgabe", "status": "ok", "kind": "edition", "asin": "B002VA9SHI", "narrator": "Geoffrey Howard", "minutes": 328, "year": "2001", "text": ""}]
    dl = c.execute("INSERT INTO download(book_id, source, release_title, guid, marker, state, checks, created, updated) VALUES(?,?,?,?,?,?,?,?,?)",
                   (bid, "torrent", "Silent Test", "g-alt", "abw-test-alt", "verified", json.dumps(checks), "2026", "2026")).lastrowid
    seen = {}
    monkeypatch.setattr(importer, "execute", lambda book, d, overwrite=False: seen.update(book) or "/lib/Silent Test")
    monkeypatch.setattr(abs_mod, "scan", lambda lang, path: None)
    monkeypatch.setattr(notify, "send", lambda *a, **k: None)
    search.import_download(dl)
    assert seen["asin"] == "B002VA9SHI" and seen["narrator"] == "Geoffrey Howard" and seen["release_date"] == "2001-01-01"
    row = c.execute("SELECT asin, narrator, audible_min FROM book WHERE id=?", (bid,)).fetchone()
    assert tuple(row) == ("B002VA9SHI", "Geoffrey Howard", 328)
