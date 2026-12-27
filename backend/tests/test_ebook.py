from abw import config, db, ebook


def test_epub_im_buchordner(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LIBRARY_ROOT", {"en": tmp_path, "de": tmp_path / "fehlt"})
    (tmp_path / "Serie/Book 1 - A").mkdir(parents=True)
    (tmp_path / "Serie/Book 1 - A/a.m4b").write_bytes(b"x")
    (tmp_path / "Serie/Book 1 - A/A.EPUB").write_bytes(b"x")
    (tmp_path / "Serie/Book 2 - B").mkdir()
    (tmp_path / "Serie/Book 2 - B/b.m4b").write_bytes(b"x")
    db.init()
    c = db.conn()
    c.execute("DELETE FROM book")
    c.execute("INSERT INTO book(id, lang, title, owned, rel_path) VALUES(1,'en','A',1,'Serie/Book 1 - A')")
    c.execute("INSERT INTO book(id, lang, title, owned, rel_path, epub) VALUES(2,'en','B',1,'Serie/Book 2 - B',1)")
    c.execute("INSERT INTO book(id, lang, title, owned, rel_path, epub) VALUES(3,'de','C',1,'X/Y',1)")
    msg = ebook.scan()
    got = {r["id"]: r["epub"] for r in c.execute("SELECT id, epub FROM book")}
    assert got == {1: 1, 2: 0, 3: 1}  # Buch 3: Bibliothek nicht eingebunden, Stand bleibt
    assert msg.startswith("1 von 2")


def test_epub_mit_riesiger_inhaltsangabe_wird_nicht_entpackt(tmp_path):
    import zipfile
    import pytest
    p = tmp_path / "bombe.epub"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", b"<container>" + b" " * 2_000_000 + b"</container>")
    with pytest.raises(ValueError):
        ebook.read_meta(p)


def test_von_hand_dazugelegtes_epub_gilt_sofort(tmp_path, monkeypatch):
    """Die Suche findet ein EPUB im Ordner: das Buch steht nicht weiter unter den fehlenden E-Books."""
    from abw import db, ebook, libraries
    db.init()
    c = db.conn()
    monkeypatch.setattr(libraries, "root", lambda b: tmp_path)
    (tmp_path / "Buch").mkdir()
    (tmp_path / "Buch" / "x.epub").write_bytes(b"x")
    bid = c.execute("INSERT INTO book(lang, title, owned, rel_path, epub) VALUES('en','EPUB von Hand',1,'Buch',0)").lastrowid
    book = dict(c.execute("SELECT * FROM book WHERE id=?", (bid,)).fetchone())
    assert ebook.blocker(book) == "Im Ordner liegt schon ein EPUB"
    assert c.execute("SELECT epub FROM book WHERE id=?", (bid,)).fetchone()[0] == 1
    c.execute("DELETE FROM book WHERE id=?", (bid,))
