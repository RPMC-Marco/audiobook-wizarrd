"""Ankunftsprüfung: weicht nur die Laufzeit ab, kommt der Download unter «Entscheiden» statt still verworfen (GitHub #28)."""
from abw import db, importer, search, verify


def _book():
    db.init()
    c = db.conn()
    e = c.execute("SELECT id FROM edition WHERE lang='en' AND norm='fassungtesten'").fetchone()
    if e:
        eid = e["id"]
    else:
        sid = c.execute("INSERT INTO series(name, norm) VALUES('Fassung Test', 'fassungtest')").lastrowid
        eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?, 'en', 'Fassung Test', 'fassungtesten')", (sid,)).lastrowid
    bid = c.execute("INSERT INTO book(edition_id, lang, title, author, sequence, owned) VALUES(?, 'en', 'Fassung Test', 'A', '1', 0)", (eid,)).lastrowid
    return c, bid


def _run(monkeypatch, tmp_path, checks):
    c, bid = _book()
    did = c.execute("INSERT INTO download(book_id, source, release_title, marker, state, created, updated)"
                    " VALUES(?, 'usenet', 'Fassung Test', 'abw-t-fassung', 'arrived', '2026', '2026')", (bid,)).lastrowid
    monkeypatch.setattr(importer, "source_root", lambda source: tmp_path)
    monkeypatch.setattr(verify, "verify", lambda book, folder, speech=True, release="", siblings=(): {
        "verdict": "rejected", "checks": checks, "files": 1, "minutes": 0})
    monkeypatch.setattr(search, "auto_file", lambda: 0)
    monkeypatch.setattr(search, "hidden_bundle", lambda d: None)
    try:
        search.verify_arrived()
        return c.execute("SELECT state, error, checks FROM download WHERE id=?", (did,)).fetchone()
    finally:
        c.execute("DELETE FROM download WHERE id=?", (did,))
        c.execute("DELETE FROM book WHERE id=?", (bid,))


def test_nur_laufzeit_weicht_ab_kommt_zum_entscheiden(monkeypatch, tmp_path):
    row = _run(monkeypatch, tmp_path, [{"name": "Titel", "status": "ok", "text": "passt"},
                                       {"name": "Laufzeit", "status": "fail", "kind": "other", "text": "12 h 00 min, Audible nennt 10 h 30 min (+90 min)"}])
    assert row["state"] == "review" and row["error"] is None
    assert "andere Fassung" in row["checks"] and '"status": "fail"' not in row["checks"]


def test_weitere_fehler_bleiben_verworfen(monkeypatch, tmp_path):
    row = _run(monkeypatch, tmp_path, [{"name": "Tags", "status": "fail", "text": "anderer Band"},
                                       {"name": "Laufzeit", "status": "fail", "kind": "other", "text": "12 h"}])
    assert row["state"] == "rejected"
    row = _run(monkeypatch, tmp_path, [{"name": "Laufzeit", "status": "fail", "kind": "long_unnamed", "text": "20 h"}])
    assert row["state"] == "rejected"


def test_uebersetzt():
    from abw import i18n
    text = "12 h 00 min, Audible nennt 10 h 30 min (+90 min)" + search.OTHER_VERSION_TEXT
    assert i18n.tr(text, "en").endswith("Everything else matches: possibly a different version. Import it if that version is fine with you, otherwise reject it.")
