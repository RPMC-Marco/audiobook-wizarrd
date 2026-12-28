"""Handimport einer anderen Lesung für ein vorhandenes Buch, und falsche Bandnummern von Audible (Diskussion #46)."""
import json
import secrets

import pytest

from abw import audible, config, db, editions, importer, manual, search, verify


def ch(asin, title, seq, minutes, language="english"):
    return {"asin": asin, "title": title, "sequence": seq, "runtime_min": minutes, "language": language}


def test_ausgabe_unter_falscher_bandnummer():
    kids = [ch("A", "Heart's Blood", "8", 2698), ch("B", "Heart's Blood", "8", 2700), ch("C", "Heart's Blood", "8", 2578),
            ch("D", "Heart's Blood (International Edition)", "8.5", 2578), ch("E", "A Leaf on the Wind", "8.5", 119)]
    audible.fix_sequences(kids)
    assert [k["sequence"] for k in kids] == ["8", "8", "8", "8", "8.5"]


def test_gleich_benannte_baende_behalten_ihre_nummer():
    # Bände, die alle wie die Serie heissen; ohne gleich lange Ausgabe oder ohne anderen Titel an der Stelle bleibt alles
    kids = [ch("A", "Hunter", "1", 600), ch("B", "Hunter", "1", 610), ch("C", "Hunter", "2", 700), ch("D", "Hunter 2", "2", 700)]
    audible.fix_sequences(kids)
    assert [k["sequence"] for k in kids] == ["1", "1", "2", "2"]
    kids = [ch("A", "Hunter", "1", 600), ch("B", "Hunter", "1", 600), ch("C", "Hunter", "2", 600)]
    audible.fix_sequences(kids)
    assert kids[2]["sequence"] == "2"


@pytest.fixture
def buch(tmp_path, monkeypatch):
    db.init()
    c = db.conn()
    lib, use = tmp_path / "lib", tmp_path / "usenet"
    old = lib / "Autor" / "Outlander"
    old.mkdir(parents=True)
    use.mkdir()
    (old / "alt.m4b").write_bytes(b"alt")
    (old / "metadata.json").write_text(json.dumps({"title": "Outlander", "asin": "B0ALT00001", "narrators": ["Davina Porter"], "chapters": [1], "tags": ["x"]}))
    bid = c.execute("INSERT INTO book(lang, title, author, narrator, asin, owned, rel_path, audible_min, runtime_min) VALUES('en','Outlander','Diana Gabaldon',"
                    "'Davina Porter','B0ALT00001',1,'Autor/Outlander',1958,1958)").lastrowid
    monkeypatch.setattr(importer, "source_root", lambda source: use)
    monkeypatch.setattr(importer.libraries, "root", lambda book: lib)
    monkeypatch.setattr(importer.libraries, "trash_for", lambda root: tmp_path / "papierkorb")
    monkeypatch.setattr(config, "IMPORT_ENABLED", True)
    monkeypatch.setattr(search, "hidden_bundle", lambda d: None)
    monkeypatch.setattr(importer, "compare", lambda book, folder: {"better": False, "text": "Nicht besser als das Buch im Bestand."})
    c.execute("DELETE FROM download")

    def arrive(indexer, edition=None, parent=None):
        marker = f"abw-{bid}-{secrets.token_hex(3)}"
        (use / marker).mkdir(exist_ok=True)
        (use / marker / "neu.m4b").write_bytes(b"neue Lesung")
        return c.execute("INSERT INTO download(book_id, source, indexer, release_title, marker, state, created, updated, replaces, edition, parent_id)"
                         " VALUES(?,'usenet',?,'Outlander',?,'arrived','2026','2026',1,?,?)",
                         (bid, indexer, marker, json.dumps(edition) if edition else None, parent)).lastrowid
    yield c, bid, old, arrive
    c.execute("DELETE FROM download")
    c.execute("DELETE FROM asin_check WHERE book_id=?", (bid,))
    c.execute("DELETE FROM book WHERE id=?", (bid,))


NEU = {"asin": "B0NEU00001", "title": "Outlander", "narrator": "Kristin Atherton", "runtime_min": 1797, "release_date": "2025-04-29"}


def _verify(monkeypatch, verdict="passed", checks=()):
    seen = []
    monkeypatch.setattr(verify, "verify", lambda book, folder, speech=True, release="", siblings=(): seen.append(book) or {
        "verdict": verdict, "checks": [dict(x) for x in checks] or [{"name": "Laufzeit", "status": "ok", "text": "passt"}], "files": 1, "minutes": 1797})
    return seen


def test_neue_lesung_fragt_und_ersetzt_samt_sprecher(buch, monkeypatch):
    c, bid, old, arrive = buch
    seen = _verify(monkeypatch)
    did = arrive(manual.INDEXER, NEU)
    search.verify_arrived()
    row = c.execute("SELECT * FROM download WHERE id=?", (did,)).fetchone()
    # geprüft gegen die gewählte Lesung, und auch bei einwandfreier Prüfung nie ohne Rückfrage ersetzt
    assert (seen[0]["asin"], seen[0]["audible_min"]) == ("B0NEU00001", 1797)
    assert row["state"] == "review" and "Kristin Atherton" in row["checks"] and (old / "alt.m4b").exists()
    search.replace_download(did)
    b = c.execute("SELECT * FROM book WHERE id=?", (bid,)).fetchone()
    assert (b["asin"], b["narrator"], b["audible_min"]) == ("B0NEU00001", "Kristin Atherton", 1797)
    meta = json.loads((old / "metadata.json").read_text())
    assert meta["asin"] == "B0NEU00001" and meta["narrators"] == ["Kristin Atherton"] and meta["tags"] == ["x"] and "chapters" not in meta
    assert not (old / "alt.m4b").exists() and any(old.glob("*.m4b"))


def test_nur_laufzeit_weicht_ab_kommt_auch_bei_vorhandenem_buch_zum_entscheiden(buch, monkeypatch):
    c, _, _, arrive = buch
    _verify(monkeypatch, "rejected", [{"name": "Laufzeit", "status": "fail", "kind": "other", "text": "30 h"}])
    did = arrive(manual.INDEXER)
    search.verify_arrived()
    assert c.execute("SELECT state FROM download WHERE id=?", (did,)).fetchone()[0] == "review"


def test_falscher_band_und_automatik_bleiben_verworfen(buch, monkeypatch):
    c, _, old, arrive = buch
    _verify(monkeypatch, "rejected", [{"name": "Tags", "status": "fail", "kind": "band", "text": "Band 3"}])
    did = arrive(manual.INDEXER)
    search.verify_arrived()
    assert c.execute("SELECT state FROM download WHERE id=?", (did,)).fetchone()[0] == "rejected"
    _verify(monkeypatch)
    for did in (arrive("NZB"), arrive(manual.INDEXER, parent=1)):  # geladen, oder Band aus einem Sammelband
        search.verify_arrived()
        assert c.execute("SELECT state FROM download WHERE id=?", (did,)).fetchone()[0] == "rejected"
    assert (old / "alt.m4b").exists()


def test_abgelehnter_ordner_laesst_sich_wieder_zuordnen(buch):
    c, bid, _, arrive = buch
    did = arrive(manual.INDEXER)
    manual._jobs["/x"] = {"running": False, "book_id": bid, "download_id": did, "text": "Kopiert"}
    assert manual._job("/x")["job"]
    c.execute("UPDATE download SET state='rejected', error='Falscher Band' WHERE id=?", (did,))
    assert manual._job("/x") == {"job": None, "failed": "Falscher Band"}
    manual._jobs.clear()
    assert manual._job("/x") == {"job": None}


def test_lesung_nachschlagen_aendert_nichts(monkeypatch, buch):
    c, bid, _, _ = buch
    monkeypatch.setattr(editions, "_found", lambda c, b: [NEU])
    assert editions.version(bid, "B0NEU00001") is NEU
    with pytest.raises(ValueError):
        editions.version(bid, "B0FEHLT001")
    assert c.execute("SELECT asin FROM book WHERE id=?", (bid,)).fetchone()[0] == "B0ALT00001"
