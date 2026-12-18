"""Suche von Hand Quelle für Quelle: Start ohne Abfrage, jede Quelle einzeln, gespeicherte Treffer je Quelle ersetzt."""
from abw import config, db, ebook, search, torrent, usenet


def _book(c, title="Half a King"):
    bid = c.execute("INSERT INTO book(lang, title, author, owned) VALUES('en',?,'Joe Abercrombie',0)", (title,)).lastrowid
    c.execute("DELETE FROM book_result WHERE book_id=?", (bid,))  # Rest eines anderen Tests mit derselben Nummer
    return bid


def test_plan_asks_no_source_and_returns_order_and_stop_score(monkeypatch):
    db.init()
    bid = _book(db.conn())
    monkeypatch.setattr(usenet, "configured", lambda: True)
    monkeypatch.setattr(torrent, "configured", lambda: False)
    monkeypatch.setattr(usenet, "search", lambda *a, **k: (_ for _ in ()).throw(AssertionError("darf nicht suchen")))
    plan = search.guided_plan(bid)
    assert plan["results"] == [] and not plan["cached"] and plan["searched_at"] is None
    assert [(s["key"], s["active"]) for s in plan["sources"]][:2] == [("usenet", True), ("audiobookbay", False)]
    assert plan["stop_score"] == config.SEARCH_STOP_SCORE == 60


def test_each_source_replaces_only_its_own_stored_hits(monkeypatch):
    db.init()
    c = db.conn()
    bid = _book(c)
    monkeypatch.setattr(usenet, "configured", lambda: True)
    monkeypatch.setattr(torrent, "configured", lambda: True)
    use = [{"guid": "u1", "source": "usenet", "title": "Joe Abercrombie - Half a King", "indexer": "X", "size": 300_000_000}]
    abb = [{"guid": "t1", "source": "audiobookbay", "title": "Half a King - Joe Abercrombie", "indexer": "ABB", "size": 300_000_000}]
    monkeypatch.setattr(usenet, "search", lambda book, enough=None: ([dict(h) for h in use], []))
    monkeypatch.setattr(torrent, "search", lambda queries, enough=None: ([dict(h) for h in abb], []))

    first = search.guided_source(bid, "usenet")
    assert [r["guid"] for r in first["results"]] == ["u1"] and first["results"][0]["score"] > 0
    search.guided_source(bid, "audiobookbay")
    assert {r["guid"] for r in search.guided_plan(bid)["results"]} == {"u1", "t1"}

    use[:] = [{"guid": "u2", "source": "usenet", "title": "Half a King Joe Abercrombie", "indexer": "X", "size": 300_000_000}]
    search.guided_source(bid, "usenet")
    plan = search.guided_plan(bid)
    assert plan["cached"] and {r["guid"] for r in plan["results"]} == {"u2", "t1"}


def test_inactive_and_unknown_sources(monkeypatch):
    db.init()
    bid = _book(db.conn())
    monkeypatch.setattr(usenet, "configured", lambda: False)
    monkeypatch.setattr(torrent, "configured", lambda: False)
    assert search.guided_source(bid, "usenet")["skipped"]
    try:
        search.guided_source(bid, "gibtsnicht")
        assert False, "unbekannte Quelle muss scheitern"
    except LookupError:
        pass


def test_final_source_without_unsure_hit_clears_choose_list(monkeypatch):
    db.init()
    c = db.conn()
    bid = _book(c)
    c.execute("INSERT INTO book_search(book_id, attempts, last_search, last_result, hits, unsure) VALUES(?,1,'2026','unsure',1,1)", (bid,))
    monkeypatch.setattr(usenet, "configured", lambda: True)
    monkeypatch.setattr(torrent, "configured", lambda: False)
    monkeypatch.setattr(usenet, "search", lambda book, enough=None: ([], []))
    listed = lambda: c.execute("SELECT last_result FROM book_search WHERE book_id=?", (bid,)).fetchone()["last_result"]
    search.guided_source(bid, "usenet")
    assert listed() == "unsure"  # nicht die letzte Quelle der Runde: bleibt in «Treffer wählen»
    search.guided_source(bid, "usenet", final=True)
    assert listed() == "none"


def test_stop_score_setting_is_clamped():
    db.init()
    for text, want in (("75", 75), ("0", 1), ("250", 100), ("x", 60)):
        assert config._typed("SEARCH_STOP_SCORE", text) == want


def test_ebook_source_asks_only_that_source(monkeypatch):
    db.init()
    bid = _book(db.conn())
    asked = []
    monkeypatch.setattr(usenet, "configured", lambda: True)
    monkeypatch.setattr(ebook, "torrent_ready", lambda: True)
    monkeypatch.setattr(usenet, "find", lambda q, cats, audio=True: (asked.append("usenet") or [], []))
    monkeypatch.setattr(ebook, "_query", lambda *a, **k: asked.append("torrent"))
    plan = ebook.guided_plan(bid)
    assert [s["key"] for s in plan["sources"]][0] == "usenet" and plan["sources"][-1]["key"] == "torrent"
    ebook.guided_source(bid, "usenet")
    assert set(asked) == {"usenet"}
    asked.clear()
    ebook.guided_source(bid, "torrent")
    assert set(asked) == {"torrent"}
