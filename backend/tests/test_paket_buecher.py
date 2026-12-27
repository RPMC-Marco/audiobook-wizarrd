"""Einzelbuch entfernen, Audible Originals, Links der Metadaten-Lücken (GitHub-Diskussion #52)."""
import pytest
from fastapi.testclient import TestClient

from abw import api, audible, config, db, ebook, gaps, i18n, originals


@pytest.fixture
def c():
    db.init()
    c = db.conn()
    for t in ("download", "watchlist", "book", "edition", "series", "user"):
        c.execute(f"DELETE FROM {t}")
    db.set_setting("auth_user", "")
    yield c
    for t in ("download", "watchlist", "book", "edition", "series"):
        c.execute(f"DELETE FROM {t}")


def _book(c, **kw):
    kw = {"lang": "en", "title": "T", "owned": 0, **kw}
    return c.execute(f"INSERT INTO book({', '.join(kw)}) VALUES({', '.join('?' * len(kw))})", tuple(kw.values())).lastrowid


def test_fehlendes_einzelbuch_entfernen(c):
    client = TestClient(api.app)
    gone = _book(c, asin="B0EINZEL01", title="Weg", wanted="2026")
    c.execute("INSERT INTO watchlist(asin, lang, title, kind, added_at, user_id, state, book_id) VALUES('B0EINZEL01','en','Weg','book','2026',1,'done',?)", (gone,))
    c.execute("INSERT INTO book_search(book_id, attempts) VALUES(?,1)", (gone,))
    assert client.delete(f"/api/books/{gone}").status_code == 200
    for t, k in (("book", "id"), ("book_search", "book_id"), ("watchlist", "book_id")):
        assert not c.execute(f"SELECT 1 FROM {t} WHERE {k}=?", (gone,)).fetchone()
    assert client.delete(f"/api/books/{gone}").status_code == 404


def test_bestand_serienbaende_und_laufende_downloads_bleiben(c):
    client = TestClient(api.app)
    sid = c.execute("INSERT INTO series(name, norm) VALUES('S','s')").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,'en','S','s')", (sid,)).lastrowid
    busy = _book(c, asin="B0LAEDT001")
    c.execute("INSERT INTO download(book_id, source, release_title, marker, state, created, updated) VALUES(?,'usenet','x','abw-1-0000abcd','downloading','t','t')", (busy,))
    for bid in (_book(c, owned=1), _book(c, edition_id=eid), busy):
        assert client.delete(f"/api/books/{bid}").status_code == 409
        assert c.execute("SELECT 1 FROM book WHERE id=?", (bid,)).fetchone()
    r = client.delete(f"/api/books/{busy}", headers={"X-ABW-Lang": "en"})
    assert r.json()["detail"] == "A download is running for this book"


def test_nur_administratoren_entfernen():
    assert not api.USER_WRITE.match("/api/books/5") and not api.USER_WRITE.match("/api/ebooks/originals")


def test_audible_originals_finden_ohne_etwas_zu_markieren(c, monkeypatch):
    orig = _book(c, asin="B0ORIGIN01", title="Novelle", owned=1, rel_path="a")
    other = _book(c, asin="B0ANDERE01", title="Roman", owned=1, rel_path="b")
    unknown = _book(c, asin="B0UNBEK001", title="Weg", owned=1, rel_path="c")
    _book(c, asin="B0HATEPUB1", owned=1, epub=1)
    _book(c, asin="0", owned=1)
    asked = []

    def products(lang, asins):
        asked.append(sorted(asins))
        return [{"asin": "B0ORIGIN01", "publisher_name": "Audible Originals"}, {"asin": "B0ANDERE01", "publisher_name": "Tor"}]
    monkeypatch.setattr(audible, "products", products)
    assert originals.status()["unchecked"] == 3
    rows = [dict(r) for r in c.execute(originals.OPEN)]
    originals._run(rows)
    assert asked == [["B0ANDERE01", "B0ORIGIN01", "B0UNBEK001"]] and originals.status()["unchecked"] == 0
    d = TestClient(api.app).get("/api/ebooks").json()
    got = {x["id"]: x["original"] for x in d["items"]}
    assert got[orig] and not got[other] and not got[unknown]
    assert d["originals"]["unchecked"] == 0 and not any(x["no_ebook"] for x in d["items"])
    assert ebook.set_none([orig], True) == 1


def test_fehler_bei_audible_laesst_offenes_offen(c, monkeypatch):
    _book(c, asin="B0ORIGIN02", owned=1, rel_path="a")
    monkeypatch.setattr(audible, "products", lambda *a: 1 / 0)
    originals._run([dict(r) for r in c.execute(originals.OPEN)])
    s = originals.status()
    assert s["unchecked"] == 1 and not s["running"] and "nicht erreichbar" in s["error"]
    assert "Audible is" in i18n.tr_tree({"originals": s}, "en")["originals"]["error"]
    originals.STATE["error"] = None


@pytest.mark.parametrize("name,yes", [("Audible Originals", True), ("Audible Original", True), ("Audible Studios", False), ("", False), (None, False)])
def test_verlag(name, yes):
    assert originals.is_original(name) is yes


def test_luecken_fuehren_zum_buch(c, monkeypatch):
    monkeypatch.setattr(config, "ABS_PUBLIC_URL", "http://abs")
    sid = c.execute("INSERT INTO series(name, norm) VALUES('S','s')").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,'en','S','s')", (sid,)).lastrowid
    vol = _book(c, owned=1, edition_id=eid, abs_item_id="i1", author="Ann Author", num_files=1)
    solo = _book(c, owned=1, abs_item_id="i2", author="Ann Author, Bob", num_files=1)
    got = {x["id"]: x for x in gaps.items("narrator")}
    assert got[vol]["link"] == f"/serie/{sid}?buch={vol}" and got[vol]["abs_url"] == "http://abs/item/i1"
    key = got[solo]["link"].removeprefix("/einzelbuecher/").removesuffix(f"?buch={solo}")
    r = TestClient(api.app).get(f"/api/singles/{key}")
    assert r.status_code == 200 and solo in {b["id"] for b in r.json()["books"]}
