"""Metadaten-Lücken: Zähler, Liste und «von Audible ergänzen» nur für leere Felder."""
import time

from fastapi.testclient import TestClient

from abw import api, db, gaps


def _setup():
    db.init()
    c = db.conn()
    c.execute("DELETE FROM book")
    add = lambda **kw: c.execute(f"INSERT INTO book({', '.join(kw)}) VALUES({', '.join('?' * len(kw))})", tuple(kw.values())).lastrowid
    full = dict(lang="en", owned=1, narrator="N", has_cover=1, has_desc=1, pub_year="2020", num_files=1, num_chapters=12, runtime_min=600)
    a = add(**{**full, "title": "Ganz", "asin": "B000000001", "abs_item_id": "g1"})
    b = add(**{**full, "title": "Ohne Sprecher", "asin": "B000000002", "abs_item_id": "g2", "narrator": None, "has_cover": 0})
    d = add(**{**full, "title": "Ohne ASIN", "asin": None, "abs_item_id": "g3", "num_chapters": 1})
    return c, a, b, d


def test_zaehler_und_liste():
    c, a, b, d = _setup()
    n = gaps.counts()
    assert n == {"asin": 1, "narrator": 1, "cover": 1, "year": 0, "desc": 0, "chapters": 1}
    rows = gaps.items("narrator")
    assert [r["title"] for r in rows] == ["Ohne Sprecher"] and rows[0]["fillable"] and rows[0]["source"] == "files"
    assert gaps.items("asin")[0]["fillable"] is False  # ohne ASIN kann Audible nichts ergänzen


class _Http:
    calls: list = []
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def get(self, path):
        self.calls.append(("get", path))
        return _R({"media": {"coverPath": "/c.jpg", "metadata": {"asin": "B000000002", "series": [{"name": "S", "sequence": "2"}],
                                                                   "narrators": ["Neu Sprecher"], "publishedYear": "2019", "description": "x"}}})
    def post(self, path, json=None):
        self.calls.append(("post", path, json)); return _R({"updated": True})
    def patch(self, path, json=None):
        self.calls.append(("patch", path, json)); return _R({})


class _R:
    def __init__(self, d): self.d = d
    def raise_for_status(self): return self
    def json(self): return self.d


def test_ergaenzen_fuellt_nur_leere_felder_und_setzt_serie_zurueck(monkeypatch):
    c, a, b, d = _setup()
    _Http.calls = []
    monkeypatch.setattr(gaps.abs_mod, "_client", lambda: _Http())
    st = TestClient(api.app).post("/api/gaps/fill", json={"ids": [b, d]}).json()
    assert st["total"] == 1  # das Buch ohne ASIN fällt weg
    for _ in range(50):
        if not gaps.STATE["running"]:
            break
        time.sleep(0.02)
    post = next(x for x in _Http.calls if x[0] == "post")
    assert post[2]["overrideDetails"] is False and post[2]["overrideCover"] is False and post[2]["asin"] == "B000000002"
    patch = next(x for x in _Http.calls if x[0] == "patch")
    assert patch[2] == {"metadata": {"series": [{"name": "S", "sequence": "2"}], "asin": "B000000002"}}
    r = c.execute("SELECT narrator, has_cover, gap_fill FROM book WHERE id=?", (b,)).fetchone()
    assert r["narrator"] == "Neu Sprecher" and r["has_cover"] == 1 and not r["gap_fill"].startswith("Fehler")
    assert gaps.counts()["narrator"] == 0
