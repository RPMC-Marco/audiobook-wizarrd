"""Upstream retry behaviour after the fork technical-retry patch was shelved."""
import httpx
import pytest

from abw import db, search


def _book(title="Retry Native"):
    db.init()
    return db.conn().execute(
        "INSERT INTO book(lang, title, asin, runtime_min, owned) VALUES('en', ?, 'B0RETRY01', 600, 0)",
        (title,),
    ).lastrowid


def test_technical_failure_is_blocked_until_retry_flag(monkeypatch):
    bid = _book()
    c = db.conn()
    c.execute(
        "INSERT INTO download(book_id, source, release_title, guid, marker, state, error, created, updated)"
        " VALUES(?, 'usenet', 'Stuck', 'g-tech', 'abw-native-tech', 'failed', 'Verbindung abgebrochen', '2026-01-01', '2026-01-01')",
        (bid,),
    )
    monkeypatch.setattr(search, "ensure_release", lambda b, r: None)
    monkeypatch.setattr(search.usenet, "fetch_nzb", lambda g: b"nzb")
    monkeypatch.setattr(search.usenet, "submit", lambda nzb, marker, title=None: "nzo-new")
    hit = {"guid": "g-tech", "title": "Retry Native", "source": "usenet", "score": 80}
    assert "g-tech" in search.rejected_reasons(bid)
    with pytest.raises(search.AlreadyRejected):
        search.grab(bid, hit)
    assert search.grab(bid, hit, retry=True)
    assert search.active_download(bid)["client_id"] == "nzo-new"


def test_verification_failure_stays_blocked_without_retry(monkeypatch):
    bid = _book("Retry Verify")
    c = db.conn()
    c.execute(
        "INSERT INTO download(book_id, source, release_title, guid, marker, state, error, checks, created, updated)"
        " VALUES(?, 'usenet', 'Bad', 'g-ver', 'abw-native-ver', 'rejected', 'Laufzeit', ?, '2026-01-01', '2026-01-01')",
        (bid, '[{"name":"Laufzeit","status":"fail"}]'),
    )
    monkeypatch.setattr(search, "ensure_release", lambda b, r: None)
    monkeypatch.setattr(search.usenet, "fetch_nzb", lambda g: b"nzb")
    monkeypatch.setattr(search.usenet, "submit", lambda nzb, marker, title=None: "nzo-v")
    hit = {"guid": "g-ver", "title": "Retry Verify", "source": "usenet", "score": 80}
    with pytest.raises(search.AlreadyRejected):
        search.grab(bid, hit)
    assert search.grab(bid, hit, retry=True)


def test_auto_grab_does_not_start_a_failed_guid(monkeypatch):
    bid = _book("Retry Auto")
    c = db.conn()
    c.execute(
        "INSERT INTO download(book_id, source, release_title, guid, marker, state, error, created, updated)"
        " VALUES(?, 'audiobookbay', 'Gone', 'g-auto', 'abw-native-auto', 'failed', 'HTTP 404', '2026-01-01', '2026-01-01')",
        (bid,),
    )
    monkeypatch.setattr(search, "ensure_release", lambda b, r: None)
    monkeypatch.setattr(search.torrent, "submit", lambda guid, marker: "should-not-run")
    with pytest.raises(search.AlreadyRejected):
        search.grab(bid, {"guid": "g-auto", "title": "Retry Auto", "source": "audiobookbay"}, auto=True)


def test_transient_http_error_does_not_block(monkeypatch):
    bid = _book("Retry Transient")

    def boom(guid, marker):
        req = httpx.Request("GET", "http://prowlarr/dl")
        raise httpx.HTTPStatusError("busy", request=req, response=httpx.Response(503, request=req))

    monkeypatch.setattr(search, "ensure_release", lambda b, r: None)
    monkeypatch.setattr(search.torrent, "submit", boom)
    with pytest.raises(httpx.HTTPStatusError):
        search.grab(bid, {"guid": "g-503", "title": "Retry Transient", "source": "audiobookbay"})
    assert "g-503" not in search.rejected_reasons(bid)
