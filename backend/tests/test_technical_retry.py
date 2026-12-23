"""Technischer Abruffehler vs. Prüfung/Ablehnung: von Hand wiederholbar, Automatik nicht."""
from __future__ import annotations

from abw import db, search, scoring


def _book(c, title="Retry Book"):
    return c.execute(
        "INSERT INTO book(lang, title, author, owned, runtime_min) VALUES('en', ?, 'Author', 0, 600)",
        (title,),
    ).lastrowid


def _dl(c, book_id, guid, state, error, checks=None, marker=None):
    marker = marker or f"abw-retry-{book_id}-{guid}-{c.execute('SELECT COALESCE(MAX(id),0)+1 FROM download').fetchone()[0]}"
    return c.execute(
        "INSERT INTO download(book_id, source, release_title, guid, marker, state, error, checks, auto, created, updated)"
        " VALUES(?,?,?,?,?,?,?,?,0,'2026','2026')",
        (book_id, "usenet", "Retry Book NZB", guid, marker, state, error, checks),
    ).lastrowid


def test_technical_failed_not_in_rejected_reasons():
    db.init()
    c = db.conn()
    bid = _book(c, "Tech Fail Book")
    _dl(c, bid, "g-tech", "failed", "Verbindung fehlgeschlagen", None)
    assert "g-tech" not in search.rejected_reasons(bid)
    assert "g-tech" in search.technical_failure_reasons(bid)


def test_rejected_and_failed_with_checks_stay_blocked():
    db.init()
    c = db.conn()
    bid = _book(c, "Blocked Book")
    _dl(c, bid, "g-rej", "rejected", "Von Hand verworfen", None)
    _dl(
        c,
        bid,
        "g-verify",
        "failed",
        "Prüfung fehlgeschlagen",
        '[{"name": "Laufzeit", "status": "fail", "text": "zu kurz"}]',
    )
    blocked = search.rejected_reasons(bid)
    assert "g-rej" in blocked and "g-verify" in blocked
    assert "g-rej" not in search.technical_failure_reasons(bid)


def test_manual_grab_retries_technical_failure(monkeypatch):
    db.init()
    c = db.conn()
    bid = _book(c, "Manual Retry Book")
    old = _dl(c, bid, "g-retry", "failed", "Dateiname passt nicht zum Link", None)
    monkeypatch.setattr(search, "ensure_release", lambda b, r: None)
    monkeypatch.setattr(search.usenet, "fetch_nzb", lambda g: b"nzb")
    monkeypatch.setattr(search.usenet, "submit", lambda nzb, marker, title=None: "nzo-2")
    did = search.grab(bid, {"guid": "g-retry", "title": "Retry Book NZB", "source": "usenet", "score": 80})
    assert did != old
    rows = list(c.execute("SELECT id, state FROM download WHERE book_id=? ORDER BY id", (bid,)))
    assert len(rows) == 2
    assert rows[0]["id"] == old and rows[0]["state"] == "failed"
    assert rows[1]["id"] == did and rows[1]["state"] == "queued"


def test_auto_grab_does_not_retry_technical_failure(monkeypatch):
    db.init()
    c = db.conn()
    bid = _book(c, "Auto No Retry")
    _dl(c, bid, "g-auto", "failed", "Abruf fehlgeschlagen", None)
    monkeypatch.setattr(search, "ensure_release", lambda b, r: None)
    called = []
    monkeypatch.setattr(search.usenet, "fetch_nzb", lambda g: called.append("nzb") or b"x")
    with __import__("pytest").raises(ValueError, match="Automatik startet ihn nicht erneut"):
        search.grab(
            bid,
            {"guid": "g-auto", "title": "Retry Book NZB", "source": "usenet", "score": 90},
            auto=True,
        )
    assert not called
    assert c.execute("SELECT COUNT(*) FROM download WHERE book_id=?", (bid,)).fetchone()[0] == 1


def test_verification_failure_still_blocks_manual_grab(monkeypatch):
    db.init()
    c = db.conn()
    bid = _book(c, "Verify Block")
    _dl(
        c,
        bid,
        "g-v",
        "rejected",
        "Laufzeit passt nicht",
        '[{"name": "Laufzeit", "status": "fail"}]',
    )
    monkeypatch.setattr(search, "ensure_release", lambda b, r: None)
    with __import__("pytest").raises(ValueError, match="schon geladen"):
        search.grab(bid, {"guid": "g-v", "title": "x", "source": "usenet"})


def test_active_download_still_blocks():
    db.init()
    c = db.conn()
    bid = _book(c, "Busy Book")
    _dl(c, bid, "g-busy", "downloading", None, None)
    with __import__("pytest").raises(ValueError, match="läuft schon"):
        search.grab(bid, {"guid": "g-other", "title": "x", "source": "usenet"})


def test_mark_blocked_keeps_score_for_technical_retry():
    db.init()
    c = db.conn()
    bid = _book(c, "Score Keep")
    _dl(c, bid, "g-s", "failed", "Netzwerkfehler", None)
    book, sib = search.book_ctx(bid)
    hit = {"guid": "g-s", "title": "Score Keep Author", "source": "usenet", "size": 1}
    hit.update(scoring.score(book, hit, sib))
    search._mark_blocked(bid, [hit])
    assert hit.get("technical_retry") is True
    assert hit["verdict"] != "verworfen" or hit["score"] > 0
    assert any("vor der Audioprüfung" in x["text"] for x in hit["reasons"])
    assert search.best_sure([hit]) is None


def test_verification_takes_precedence_over_earlier_technical_failure(monkeypatch):
    db.init()
    c = db.conn()
    bid = _book(c, "Mixed History")
    _dl(c, bid, "g-mix", "failed", "Verbindung fehlgeschlagen", None)
    _dl(
        c,
        bid,
        "g-mix",
        "rejected",
        "Laufzeit passt nicht",
        '[{"name": "Laufzeit", "status": "fail", "text": "zu kurz"}]',
    )
    assert "g-mix" in search.rejected_reasons(bid)
    assert "g-mix" not in search.technical_failure_reasons(bid)
    book, sib = search.book_ctx(bid)
    hit = {"guid": "g-mix", "title": "Mixed History Author", "source": "usenet", "size": 1, "technical_retry": True}
    hit.update(scoring.score(book, hit, sib))
    search._mark_blocked(bid, [hit])
    assert not hit.get("technical_retry")
    assert hit["verdict"] == "verworfen"
    monkeypatch.setattr(search, "ensure_release", lambda b, r: None)
    with __import__("pytest").raises(ValueError, match="schon geladen"):
        search.grab(bid, {"guid": "g-mix", "title": "x", "source": "usenet"})


def test_empty_checks_json_is_still_technical():
    db.init()
    c = db.conn()
    bid = _book(c, "Empty Checks")
    _dl(c, bid, "g-empty", "failed", "Netzwerkfehler", "[]")
    assert "g-empty" in search.technical_failure_reasons(bid)
    assert "g-empty" not in search.rejected_reasons(bid)


def test_http_gone_stays_blocked():
    db.init()
    c = db.conn()
    bid = _book(c, "Gone Book")
    _dl(c, bid, "g-gone", "failed", "Den Treffer gibt es beim Anbieter nicht mehr (HTTP 404)", None)
    assert "g-gone" in search.rejected_reasons(bid)
    assert "g-gone" not in search.technical_failure_reasons(bid)


def test_best_sure_skips_technical_retry_flag():
    sure = {"verdict": "sicher", "score": 90, "technical_retry": True, "guid": "a"}
    other = {"verdict": "sicher", "score": 80, "guid": "b"}
    assert search.best_sure([sure, other])["guid"] == "b"
