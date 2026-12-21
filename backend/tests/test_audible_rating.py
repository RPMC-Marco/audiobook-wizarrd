"""Wertung laut Audible neben der eigenen: gespeichert beim Serienabgleich, für Einzelbücher eigens geholt."""
from fastapi.testclient import TestClient

from abw import api, audible, db
from abw.api import app


def child(asin, seq, rating, ratings, owned_title=None):
    return {"asin": asin, "sequence": seq, "title": owned_title or f"Band {seq}", "subtitle": None, "author": "Autorin A", "narrator": "N",
            "release_date": "2024-01-01", "runtime_min": 500, "cover_url": None, "language": "english", "content_type": "Product",
            "format_type": "unabridged", "rating": rating, "ratings": ratings}


def _fresh():
    db.init()
    c = db.conn()
    for t in ("book", "edition", "series", "rating", "user"):
        c.execute(f"DELETE FROM {t}")
    return c


def test_serienabgleich_speichert_wertung_und_karte_zeigt_gewichteten_schnitt(monkeypatch):
    c = _fresh()
    sid = c.execute("INSERT INTO series(name, norm) VALUES('Saga','saga')").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm, audible_asin, monitored) VALUES(?,?,?,?,?,1)",
                    (sid, "en", "Saga", "saga", "SAGA")).lastrowid
    c.execute("INSERT INTO book(edition_id, lang, asin, title, sequence, seq, owned) VALUES(?,?,?,?,?,?,1)", (eid, "en", "A1", "Band 1", "1", 1.0))
    monkeypatch.setattr(audible, "series_children", lambda lang, asin: ("Saga", [child("A1", "1", 4.8, 300), child("A2", "2", 4.0, 100)]))
    monkeypatch.setattr(audible, "products", lambda lang, asins: [])
    assert audible.sync_edition(eid) == "ok"
    rows = {r["asin"]: (r["audible_rating"], r["audible_ratings"]) for r in c.execute("SELECT * FROM book WHERE edition_id=?", (eid,))}
    assert rows == {"A1": (4.8, 300), "A2": (4.0, 100)}
    s = api.load()[sid]
    assert s["audible"] == {"avg": 4.6, "count": 400}  # (4,8·300 + 4,0·100) / 400
    books = api.public(s, True)["editions"][0]["books"]
    assert [b["audible"] for b in books] == [{"avg": 4.8, "count": 300}, {"avg": 4.0, "count": 100}]
    assert TestClient(app).get("/api/series").json()[0]["audible"] == {"avg": 4.6, "count": 400}


def test_einzelbuecher_holen_wertung_einmal_und_unbekannte_nicht_immer_wieder(monkeypatch):
    c = _fresh()
    a = c.execute("INSERT INTO book(lang, asin, title, author, owned) VALUES('en','B000000001','Solo','Autor X',1)").lastrowid
    b = c.execute("INSERT INTO book(lang, asin, title, author, owned) VALUES('en','B000000002','Weg','Autor X',1)").lastrowid
    asked = []

    def products(lang, asins):
        asked.append(sorted(asins))
        return [{"asin": "B000000001", "title": "Solo", "rating": {"overall_distribution": {"average_rating": 4.43, "num_ratings": 1200}}}]
    monkeypatch.setattr(audible, "products", products)
    assert audible.single_ratings() == 2
    got = {r["id"]: (r["audible_rating"], r["audible_ratings"]) for r in c.execute("SELECT * FROM book")}
    assert got == {a: (4.4, 1200), b: (None, 0)}
    assert audible.single_ratings() == 0 and len(asked) == 1  # beide frisch abgefragt: nichts zu tun
    g = next(iter(api.single_groups().values()))
    assert g["audible"] == {"avg": 4.4, "count": 1200}
