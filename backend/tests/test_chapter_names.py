"""Kapitelnamen von Audible für Bücher, deren Kapitel nur Nummern tragen."""
import json

import pytest

from abw import chapters, db


def _own(starts, names=None):
    return [{"id": i, "start": s, "end": s + 100, "title": (names or [f"Chapter {i + 1}"] * len(starts))[i] if names else f"Chapter {i + 1}"}
            for i, s in enumerate(starts)]


def _aud(starts, names):
    return {"chapters": [{"startOffsetMs": int(s * 1000), "title": n} for s, n in zip(starts, names)]}


@pytest.mark.parametrize("titles, want", [
    (["Chapter 1", "Chapter 2", "Chapter 3"], True), (["001", "002", "003"], True), (["Track 01", "Track 02"], True),
    (["1-01 Track 1", "1-02 Track 2"], True), (["Kapitel 1", "Kapitel 2"], True),
    (["Opening Credits", "Prologue", "1. The Battle"], False), (["Prologue: Iteration 986", "Chapter 1: Ghosts"], False),
])
def test_nur_nummern(titles, want):
    assert chapters.generic(titles) is want


def test_vorschlag_nur_bei_passenden_grenzen(monkeypatch):
    names = ["Opening Credits", "Prologue", "Chapter 1: Ghosts"]
    book = {"asin": "B0TEST0001", "lang": "en"}
    monkeypatch.setattr(chapters, "fetch", lambda asin, lang: _aud([0, 30, 600], names))
    state, msg, new = chapters.propose(book, _own([0, 30.5, 601]))
    assert state == "proposed" and [c["title"] for c in new] == names and new[1]["start"] == 30.5
    # gleichbleibender Versatz (längeres Intro) zählt nicht
    assert chapters.propose(book, _own([5, 35, 605]))[0] == "proposed"
    assert chapters.propose(book, _own([0, 30, 640]))[0] == "skipped"  # ein Anfang 40 s daneben
    assert chapters.propose(book, _own([0, 30]))[0] == "skipped"  # andere Anzahl
    assert chapters.propose(book, _own([0, 30, 600], ["Intro", "Teil Eins", "Teil Zwei"]))[0] == "named"
    monkeypatch.setattr(chapters, "fetch", lambda asin, lang: _aud([0, 30, 600], ["Chapter 1", "Chapter 2", "Chapter 3"]))
    assert chapters.propose(book, _own([0, 30, 600]))[0] == "skipped"  # Audible auch nur Nummern


def test_uebernehmen_prueft_den_stand_in_audiobookshelf(monkeypatch):
    db.init()
    c = db.conn()
    c.execute("DELETE FROM chapter_names")
    c.execute("DELETE FROM book WHERE abs_item_id='kn-item'")
    bid = c.execute("INSERT INTO book(lang, title, owned, abs_item_id, asin, num_chapters) VALUES('en', 'Kapitelbuch', 1, 'kn-item', 'B0TEST0002', 2)").lastrowid
    new = [{"id": 0, "start": 0, "end": 30, "title": "Prologue"}, {"id": 1, "start": 30, "end": 90, "title": "The End"}]
    c.execute("INSERT INTO chapter_names(book_id, state, message, preview, at) VALUES(?, 'proposed', 'x', ?, 'x')",
              (bid, json.dumps({"old": ["Chapter 1", "Chapter 2"], "new": new})))
    posted = []

    class Resp:
        def __init__(self, data): self.data = data
        def raise_for_status(self): return self
        def json(self): return self.data

    class Http:
        def __init__(self, starts): self.starts = starts
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def get(self, path, params=None): return Resp({"media": {"chapters": [{"start": s, "end": s + 30, "title": "Chapter"} for s in self.starts]}})
        def post(self, path, json=None): posted.append(json); return Resp({})

    from abw import abs as abs_mod
    monkeypatch.setattr(abs_mod, "_client", lambda: Http([0, 30]))
    assert chapters.apply_names(bid) == "2 Kapitelnamen übernommen"
    assert [x["title"] for x in posted[0]["chapters"]] == ["Prologue", "The End"]
    assert chapters.names_overview()["counts"]["applied"] == 1
    c.execute("UPDATE chapter_names SET state='proposed' WHERE book_id=?", (bid,))
    monkeypatch.setattr(abs_mod, "_client", lambda: Http([0, 45]))  # inzwischen geändert
    with pytest.raises(ValueError):
        chapters.apply_names(bid)
    assert c.execute("SELECT state FROM chapter_names WHERE book_id=?", (bid,)).fetchone()[0] == "skipped"
