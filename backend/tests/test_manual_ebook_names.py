"""Handimport von E-Books: kurzer Titel, Dateiname, gemerkte Quelle."""
import pytest

from abw import db, manual, scoring
from test_github_46_ebook import _book, lib, make_epub  # noqa: F401


def _b(i, title, series, seq, author="James Clavell", epub=0):
    return {"id": i, "title": title, "series": series, "series_id": 1, "sequence": seq, "lang": "en", "owned": 1, "epub": epub, "asin": None,
            "author": author, "_t": scoring.significant(title), "_s": scoring.significant(series or ""), "_a": scoring.significant(author)}


@pytest.mark.parametrize("title", ["Shogun: The Epic Novel of Japan", "Shogun The Epic Novel of Japan", "The Asian Saga 1 - Shogun The Epic Novel of Japan"])
@pytest.mark.parametrize("name", ["James Clavell - Shogun", "Shogun - James Clavell", "Shogun - James Clavell (retail) [1975]"])
def test_titel_ohne_untertitel_und_serie(title, name):
    books = [_b(1, title, "The Asian Saga", "1"), _b(6, "The Asian Saga 6 - Whirlwind", "The Asian Saga", "6")]
    assert [s["book_id"] for s in manual.suggest(name, books, ebook=True)] == [1]
    assert [s["book_id"] for s in manual.suggest("Whirlwind - James Clavell.epub", books, ebook=True)] == [6]


def test_kurzer_titel_braucht_autor_und_keine_fremden_woerter():
    books = [_b(1, "Dune: The Graphic Novel Adaptation", "Dune Comics", "1", "Frank Herbert")]
    assert manual.suggest("Dune", books, ebook=True) == []
    assert manual.suggest("Dune - Somebody Else", books, ebook=True) == []
    assert manual.suggest("Frank Herbert - Dune Messiah", books, ebook=True) == []
    assert manual.suggest("Frank Herbert - Dune Vol. 3", books, ebook=True) == []


def test_ganzer_titel_geht_vor_und_kurzer_nie_automatisch():
    books = [_b(1, "Shogun: The Epic Novel of Japan", None, None), _b(2, "Shogun", None, None)]
    found = manual.suggest("James Clavell - Shogun", books, ebook=True)
    assert [s["book_id"] for s in found] == [2, 1]
    assert manual.clear_match({"kind": "ebook", "suggestions": found})["book_id"] == 2
    assert manual.clear_match({"kind": "ebook", "suggestions": found[1:]}) is None


def test_dateiname_zaehlt_und_quelle_bleibt_gemerkt(lib):  # noqa: F811
    c, root, _, entry = lib
    bid = _book(c, "Stiller Hafen", owned=1, rel="Ann Author/Stiller Hafen")
    folder = root / "Ann Author" / "Stiller Hafen"
    folder.mkdir(parents=True)
    (folder / "a.m4b").write_bytes(b"x")
    f = make_epub(entry / "Stiller Hafen - Ann Author.epub", "calibre 0815")
    item = lambda: next(x for x in manual.folders(refresh=True) if x["path"] == str(f))  # noqa: E731
    assert item()["suggestions"][0]["book_id"] == bid and item()["twin"] is None
    manual.start(str(f), bid)
    (folder / "Stiller Hafen.epub").write_bytes(b"von einem anderen Programm veraendert")
    manual._jobs.clear()  # wie nach einem Neustart
    assert item()["twin"]["taken"] and item()["twin"]["book_id"] == bid
    c.execute("UPDATE book SET epub=0 WHERE id=?", (bid,))
    assert item()["twin"] is None  # E-Book wieder weg: erneut anbieten
    db.conn().execute("DELETE FROM ebook_job WHERE book_id=?", (bid,))
