"""Tagespensum: ein Buch oder eine Serie bis zu einem Datum fertig hören.

ABW rechnet zurück, wie viel pro Tag nötig ist («noch 11,5 h, also 52 min pro Tag»), und zeigt, wie viel heute schon
gehört ist. Gezählt wird die Strecke im Buch (Position), nicht die Uhrzeit: Wer schneller abspielt, kommt mit weniger
Minuten am Tag aus. Das Pensum des Tages steht ab Tagesbeginn fest; was heute gehört wird, verkleinert es nicht.
Die Anzeige ist standardmässig aus (`user.goals_show`).
"""
import math
from datetime import date, datetime

from . import db, listening, toread

KINDS = ("book", "series")


def _today() -> date:
    return datetime.now(listening.TZ).date()


def shown(user_id: int) -> bool:
    row = db.conn().execute("SELECT goals_show FROM user WHERE id=?", (user_id,)).fetchone()
    return bool(row and row["goals_show"])


def set_shown(user_id: int, on: bool) -> None:
    db.conn().execute("UPDATE user SET goals_show=? WHERE id=?", (int(on), user_id))


def put(user_id: int, kind: str, ref: int, target: str) -> None:
    if kind not in KINDS:
        raise ValueError("Unbekannte Art")
    try:
        day = date.fromisoformat(target)
    except ValueError:
        raise ValueError("Ungültiges Datum") from None
    if day < _today():
        raise ValueError("Das Datum liegt in der Vergangenheit")
    db.conn().execute("INSERT OR REPLACE INTO listen_goal(user_id, kind, ref, target, created) VALUES(?,?,?,?,?)",
                      (user_id, kind, ref, day.isoformat(), datetime.now(listening.TZ).isoformat()))


def remove(user_id: int, kind: str, ref: int) -> None:
    db.conn().execute("DELETE FROM listen_goal WHERE user_id=? AND kind=? AND ref=?", (user_id, kind, ref))


def _books(user_id: int, kind: str, ref: int) -> tuple[str | None, str | None, list]:
    """Titel, Cover und die Bücher im Bestand, die zum Ziel zählen. Bei einer Serie die Fassung, in der zuletzt gehört
    wurde, sonst die mit den meisten Büchern im Bestand."""
    c = db.conn()
    cols = ("b.id, b.title, b.sequence, b.runtime_min, b.abs_item_id, b.cover_url, COALESCE(p.progress, 0) progress,"
            " COALESCE(p.finished, 0) finished, p.updated")
    if kind == "book":
        rows = c.execute(f"SELECT {cols} FROM book b LEFT JOIN user_progress p ON p.book_id=b.id AND p.user_id=? WHERE b.id=? AND b.owned=1",
                         (user_id, ref)).fetchall()
        return (rows[0]["title"] if rows else None), None, rows
    s = c.execute("SELECT name FROM series WHERE id=?", (ref,)).fetchone()
    eds = c.execute("SELECT e.id, MAX(p.updated) last, COUNT(b.id) n FROM edition e JOIN book b ON b.edition_id=e.id AND b.owned=1"
                    " LEFT JOIN user_progress p ON p.book_id=b.id AND p.user_id=? WHERE e.series_id=? GROUP BY e.id"
                    " ORDER BY last IS NULL, last DESC, e.variant IS NOT NULL, n DESC", (user_id, ref)).fetchall()
    if not eds:
        return (s["name"] if s else None), None, []
    rows = c.execute(f"SELECT {cols} FROM book b LEFT JOIN user_progress p ON p.book_id=b.id AND p.user_id=?"
                     " WHERE b.edition_id=? AND b.owned=1 ORDER BY b.seq IS NULL, b.seq", (user_id, eds[0]["id"])).fetchall()
    return (s["name"] if s else None), None, rows


def _heard_today(abs_id: str | None, items: list[str]) -> float:
    """Heute gehörte Strecke in Minuten (Position im Buch, aus den Hörsitzungen)."""
    if not abs_id or not items:
        return 0
    c = db.conn()
    q = ",".join("?" * len(items))
    sec = c.execute(f"SELECT COALESCE(SUM(MAX(COALESCE(pos_end, 0) - COALESCE(pos_start, 0), 0)), 0) FROM listen_session"
                    f" WHERE abs_user_id=? AND day=? AND item_id IN ({q})", (abs_id, _today().isoformat(), *items)).fetchone()[0]
    return sec / 60


def status(user_id: int) -> list[dict]:
    """Alle Ziele des Benutzers mit Rest, Pensum pro Tag und heute Gehörtem."""
    c = db.conn()
    abs_id = toread.abs_user(user_id)
    per_day_pace = toread.pace(user_id)
    today = _today()
    out = []
    for g in c.execute("SELECT * FROM listen_goal WHERE user_id=? ORDER BY target", (user_id,)).fetchall():
        title, _, books = _books(user_id, g["kind"], g["ref"])
        left_min = sum((b["runtime_min"] or 0) * (1 - min(b["progress"] or 0, 1)) for b in books if not b["finished"])
        heard = _heard_today(abs_id, [b["abs_item_id"] for b in books if b["abs_item_id"]])
        target = date.fromisoformat(g["target"])
        days = (target - today).days + 1  # heute zählt mit
        done = bool(books) and all(b["finished"] for b in books)
        daily = math.ceil((left_min + heard) / days) if days > 0 and not done else None
        cover_of = next((b for b in books if not b["finished"]), books[0] if books else None)
        out.append({
            "kind": g["kind"], "ref": g["ref"], "title": title, "target": g["target"], "days": days, "done": done,
            "overdue": days <= 0 and not done, "left_min": round(left_min), "daily_min": daily, "today_min": round(heard),
            "books_left": sum(1 for b in books if not b["finished"]),
            "cover": f"/api/cover/{cover_of['abs_item_id']}" if cover_of and cover_of["abs_item_id"] else (cover_of["cover_url"] if cover_of else None),
            "book_id": cover_of["id"] if cover_of else None,
            # Reicht das Tempo der letzten 30 Tage (Uhrzeit, also eher zu knapp gerechnet)?
            "pace_min": round(per_day_pace) if per_day_pace else None,
            "on_track": bool(per_day_pace and daily is not None and per_day_pace >= daily),
        })
    return out
