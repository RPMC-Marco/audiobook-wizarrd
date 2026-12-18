"""Ein sicherer Treffer, den es beim Anbieter nicht mehr gibt, darf die Automatik nicht bei jedem Lauf neu greifen."""
import httpx
import pytest

from abw import db, search


def _gone(status):
    def submit(guid, marker):
        req = httpx.Request("GET", "http://prowlarr/dl")
        raise httpx.HTTPStatusError("weg", request=req, response=httpx.Response(status, request=req))
    return submit


def _book(c, title):
    return c.execute("INSERT INTO book(lang, title, asin, runtime_min, owned) VALUES('en', ?, ?, 600, 0)", (title, "GONE" + title[:4])).lastrowid


def test_verschwundener_treffer_gilt_als_gescheitert(monkeypatch):
    db.init()
    c = db.conn()
    bid = _book(c, "Mountains Gone Test")
    monkeypatch.setattr(search, "ensure_release", lambda b, r: None)
    monkeypatch.setattr(search.torrent, "submit", _gone(404))
    with pytest.raises(ValueError, match="nicht mehr"):
        search.grab(bid, {"guid": "g-weg", "title": "Mountains Gone Test", "source": "audiobookbay", "score": 90}, auto=True)
    row = c.execute("SELECT state, error, auto FROM download WHERE book_id=?", (bid,)).fetchone()
    assert row["state"] == "failed" and "HTTP 404" in row["error"] and row["auto"] == 1
    assert "g-weg" in search.rejected_reasons(bid)  # beim nächsten Lauf verworfen, der nächstbeste kommt dran
    assert not search.active_download(bid)


def test_voruebergehender_fehler_sperrt_den_treffer_nicht(monkeypatch):
    db.init()
    c = db.conn()
    bid = _book(c, "Server Down Test")
    monkeypatch.setattr(search, "ensure_release", lambda b, r: None)
    monkeypatch.setattr(search.torrent, "submit", _gone(503))
    with pytest.raises(httpx.HTTPStatusError):
        search.grab(bid, {"guid": "g-kurz", "title": "Server Down Test", "source": "audiobookbay"}, auto=True)
    assert not c.execute("SELECT 1 FROM download WHERE book_id=?", (bid,)).fetchone()
    assert "g-kurz" not in search.rejected_reasons(bid)


def test_verworfener_treffer_von_hand_nochmals(monkeypatch):
    db.init()
    c = db.conn()
    bid = _book(c, "Stuck Download Test")
    c.execute("INSERT INTO download(book_id, source, release_title, guid, marker, state, error, created, updated)"
              " VALUES(?, 'audiobookbay', 'Stuck', 'g-haengt', 'abw-x', 'failed', 'Nach 24 Stunden nicht fertig geworden', '2026-12-01', '2026-12-01')", (bid,))
    monkeypatch.setattr(search, "ensure_release", lambda b, r: None)
    monkeypatch.setattr(search.torrent, "submit", lambda guid, marker: "neu")
    hit = {"guid": "g-haengt", "title": "Stuck Download Test", "source": "audiobookbay"}
    # Client timeout before audio verification is a technical failure: manual grab without retry is allowed.
    assert "g-haengt" in search.technical_failure_reasons(bid)
    assert "g-haengt" not in search.rejected_reasons(bid)
    assert search.grab(bid, hit)
    assert search.active_download(bid)["client_id"] == "neu"
