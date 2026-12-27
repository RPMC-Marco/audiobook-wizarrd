"""Problem an einem Buch melden: Mitglieder melden aus dem Player oder der Buchansicht, was an einem Buch im Bestand
nicht stimmt (Ton bricht ab, falscher Band, Kapitel falsch …), samt Hörposition. Administratoren sehen die offenen
Meldungen unter «Bestand pflegen», suchen dort Ersatz und schliessen sie als erledigt oder verworfen. Wer gemeldet hat,
bekommt danach Bescheid. Je Benutzer und Buch gibt es höchstens eine offene Meldung, eine neue ersetzt sie."""
from datetime import datetime, timezone

from . import db, notifications

REASONS = {
    "audio": "Ton bricht ab oder fehlt",
    "wrong_book": "Falsches Buch",
    "wrong_volume": "Falscher Band",
    "narrator": "Falscher Sprecher",
    "chapters": "Kapitel falsch",
    "meta": "Cover oder Angaben falsch",
    "other": "Sonstiges",
}
STATES = ("done", "rejected")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _book_name(b) -> str:
    return f"{b['series']}, Band {b['sequence']}: {b['title']}" if b["series"] and b["sequence"] else b["title"]


def _book(book_id: int):
    return db.conn().execute("SELECT b.id, b.title, b.sequence, b.abs_item_id, b.cover_url, e.name series, e.series_id FROM book b"
                             " LEFT JOIN edition e ON e.id=b.edition_id WHERE b.id=? AND b.owned=1", (book_id,)).fetchone()


def create(user_id: int, book_id: int, reason: str, note: str = "", position: float | None = None) -> int:
    if reason not in REASONS:
        raise ValueError("Unbekannter Grund")
    note = (note or "").strip()[:1000]
    if reason == "other" and not note:
        raise ValueError("Bitte kurz beschreiben, was nicht stimmt")
    b = _book(book_id)
    if not b:
        raise LookupError("Dieses Buch liegt nicht im Bestand")
    c = db.conn()
    c.execute("DELETE FROM book_report WHERE user_id=? AND book_id=? AND state='open'", (user_id, book_id))
    now = _now()
    rid = c.execute("INSERT INTO book_report(book_id, user_id, reason, note, position, created) VALUES(?,?,?,?,?,?)",
                    (book_id, user_id, reason, note or None, position, now)).lastrowid
    who = c.execute("SELECT name FROM user WHERE id=?", (user_id,)).fetchone()
    admins = [r["id"] for r in c.execute("SELECT id FROM user WHERE role='admin'") if r["id"] != user_id]
    if admins:
        cover = f"/api/cover/{b['abs_item_id']}" if b["abs_item_id"] else b["cover_url"]
        notifications.emit("report", "Problem gemeldet", f"{_book_name(b)}: {REASONS[reason]} ({who['name'] if who else '?'})",
                           "/verwaltung/bestand#meldungen", f"report:{rid}:{now}", cover, users=admins)
    return rid


def count() -> int:
    return db.conn().execute("SELECT COUNT(*) FROM book_report WHERE state='open'").fetchone()[0]


def listing(state: str = "open", limit: int = 100) -> list[dict]:
    rows = db.conn().execute(
        "SELECT r.*, u.name user_name, b.title, b.sequence, b.abs_item_id, b.cover_url, b.runtime_min, e.name series, e.series_id"
        " FROM book_report r JOIN book b ON b.id=r.book_id LEFT JOIN edition e ON e.id=b.edition_id LEFT JOIN user u ON u.id=r.user_id"
        " WHERE r.state=? OR (?='closed' AND r.state<>'open') ORDER BY r.created DESC LIMIT ?", (state, state, limit)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["reason_text"] = REASONS.get(d["reason"], d["reason"])
        d["cover"] = f"/api/cover/{d['abs_item_id']}" if d["abs_item_id"] else d["cover_url"]
        out.append(d)
    return out


def mine(user_id: int, book_id: int) -> dict | None:
    r = db.conn().execute("SELECT id, reason, note, created FROM book_report WHERE user_id=? AND book_id=? AND state='open'",
                          (user_id, book_id)).fetchone()
    return dict(r) if r else None


def resolve(report_id: int, state: str, admin_id: int, answer: str = "") -> None:
    if state not in STATES:
        raise ValueError("Unbekannter Zustand")
    c = db.conn()
    r = c.execute("SELECT * FROM book_report WHERE id=?", (report_id,)).fetchone()
    if not r:
        raise LookupError("Meldung nicht gefunden")
    answer = (answer or "").strip()[:500]
    c.execute("UPDATE book_report SET state=?, resolved_at=?, resolved_by=?, answer=? WHERE id=?",
              (state, _now(), admin_id, answer or None, report_id))
    if r["user_id"] != admin_id and (b := _book(r["book_id"]) or c.execute(
            "SELECT b.id, b.title, b.sequence, b.abs_item_id, b.cover_url, e.name series, e.series_id FROM book b"
            " LEFT JOIN edition e ON e.id=b.edition_id WHERE b.id=?", (r["book_id"],)).fetchone()):
        title = "Gemeldetes Problem behoben" if state == "done" else "Gemeldetes Problem geprüft"
        body = f"{_book_name(b)}: {REASONS.get(r['reason'], r['reason'])}" + (f". {answer}" if answer else "")
        link = f"/serie/{b['series_id']}" if b["series_id"] else "/hoeren"
        notifications.emit("report", title, body, link, f"report-done:{report_id}:{r['created']}", users=(r["user_id"],),
                           shared=False)  # Antwort an den, der gemeldet hat


def close_for_book(book_id: int, answer: str = "") -> int:
    """Ein Buch wurde ersetzt (Ersatz nach bestandener Prüfung): offene Meldungen dazu gelten als erledigt."""
    c = db.conn()
    ids = [r[0] for r in c.execute("SELECT id FROM book_report WHERE book_id=? AND state='open'", (book_id,))]
    for i in ids:
        resolve(i, "done", 0, answer)
    return len(ids)
