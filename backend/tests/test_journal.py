"""Rückgängig für Stapeländerungen: bisherige Angaben, Tags und Cover werden vorher gesichert und zurückgeschrieben."""
from abw import abs as abs_mod
from abw import config, db, journal


class _R:
    def __init__(self, data=None, content=b"", ctype="image/jpeg", code=200):
        self.data, self.content, self.status_code, self.headers = data, content, code, {"content-type": ctype}
    def raise_for_status(self): return self
    def json(self): return self.data


class _Abs:
    """Ein Eintrag in Audiobookshelf, dessen Angaben sich ändern lassen."""
    def __init__(self):
        self.md = {"title": "Alt", "authors": [{"id": "a1", "name": "Autorin"}], "series": [{"id": "s", "name": "Saga", "sequence": "2"}],
                   "narrators": ["N"], "asin": "B000000001", "description": "alt"}
        self.tags, self.cover, self.calls = ["Gewünscht von Max"], b"ALTES-COVER", []
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def get(self, path, params=None):
        if path.endswith("/cover"):
            return _R(content=self.cover)
        return _R({"media": {"coverPath": "/x/cover.jpg", "metadata": dict(self.md), "tags": list(self.tags)}})
    def patch(self, path, json=None):
        self.calls.append(("patch", json)); self.md.update(json.get("metadata", {}))
        if "tags" in json:
            self.tags = json["tags"]
        return _R({})
    def post(self, path, json=None, files=None):
        self.calls.append(("post", path)); self.cover = files["cover"][1]
        return _R({})


def test_stapel_sichern_und_zuruecksetzen(monkeypatch, tmp_path):
    db.init()
    c = db.conn()
    for t in ("change_batch", "change_item", "book", "asin_check"):
        c.execute(f"DELETE FROM {t}")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    bid = c.execute("INSERT INTO book(lang, title, owned, abs_item_id, asin) VALUES('en','Alt',1,'it1','B000000002')").lastrowid
    fake = _Abs()
    monkeypatch.setattr(abs_mod, "_client", lambda: fake)
    b = journal.Batch("match", "Test")
    b.record(fake, bid, "it1", cover=True)
    # Der Match ändert alles
    fake.md.update(title="Neu", series=[{"name": "Andere"}], asin="B000000002", description="neu")
    fake.tags, fake.cover = [], b"NEUES-COVER"
    [row] = journal.batches()
    assert row["items"] == 1 and row["label"] == "Test" and not row["undone"]
    assert journal.items(row["id"])[0]["cover"] == 1
    assert journal.undo(row["id"]) == {"done": 1, "failed": 0}
    assert fake.md["title"] == "Alt" and fake.md["series"] == [{"name": "Saga", "sequence": "2"}] and fake.md["authors"] == [{"name": "Autorin"}]
    assert fake.tags == ["Gewünscht von Max"] and fake.cover == b"ALTES-COVER"
    assert c.execute("SELECT asin FROM book WHERE id=?", (bid,)).fetchone()[0] == "B000000001"
    assert journal.batches()[0]["undone"]
    import pytest
    with pytest.raises(ValueError):
        journal.undo(row["id"])


def test_ohne_aufzeichnung_kein_stapel():
    db.init()
    db.conn().execute("DELETE FROM change_batch")
    journal.Batch("gaps", "leer")
    assert journal.batches() == []
