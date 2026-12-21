"""Protokoll von Importläufen je Titel: statt «34 übernommen» eine Liste, aufgeteilt in übernommen, übersprungen
(mit Grund), unklar (kein sicherer Treffer, mit Suchbegriff zum Zuordnen) und fehlgeschlagen (mit Fehler).
Je Art und Benutzer bleiben die letzten KEEP Läufe. Bisher protokolliert: Abgleich der Goodreads-Regale und CSV-Exporte."""
import json
from datetime import datetime, timezone

from . import db

OUTCOMES = ("added", "skipped", "unclear", "failed")
KEEP = 10


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Run:
    """Ein Lauf; Einträge mit add(), am Ende close(). Läufe ohne Einträge werden nicht gespeichert."""

    def __init__(self, kind: str, user_id: int | None = None):
        self.kind, self.user_id, self.started, self.items = kind, user_id, _now(), []

    def add(self, outcome: str, title: str, author: str | None = None, reason: str | None = None, **extra) -> None:
        assert outcome in OUTCOMES
        self.items.append((outcome, title, author, reason, json.dumps(extra, ensure_ascii=False) if extra else None))

    def close(self, summary: str = "") -> int | None:
        if not self.items:
            return None
        c = db.conn()
        rid = c.execute("INSERT INTO import_run(kind, user_id, started, finished, summary) VALUES(?,?,?,?,?)",
                        (self.kind, self.user_id, self.started, _now(), summary)).lastrowid
        c.executemany("INSERT INTO import_run_item(run_id, outcome, title, author, reason, extra) VALUES(?,?,?,?,?,?)",
                      [(rid, *it) for it in self.items])
        old = [r["id"] for r in c.execute("SELECT id FROM import_run WHERE kind=? AND user_id IS ? ORDER BY id DESC LIMIT -1 OFFSET ?",
                                          (self.kind, self.user_id, KEEP))]
        if old:
            q = ",".join("?" * len(old))
            c.execute(f"DELETE FROM import_run_item WHERE run_id IN ({q})", old)
            c.execute(f"DELETE FROM import_run WHERE id IN ({q})", old)
        return rid


def runs(kind: str, user_id: int | None) -> list[dict]:
    c = db.conn()
    out = []
    for r in c.execute("SELECT * FROM import_run WHERE kind=? AND user_id IS ? ORDER BY id DESC", (kind, user_id)):
        n = {o: 0 for o in OUTCOMES}
        for x in c.execute("SELECT outcome, COUNT(*) n FROM import_run_item WHERE run_id=? GROUP BY outcome", (r["id"],)):
            n[x["outcome"]] = x["n"]
        out.append({"id": r["id"], "started": r["started"], "finished": r["finished"], "summary": r["summary"], "counts": n})
    return out


def items(run_id: int, user_id: int | None) -> list[dict]:
    c = db.conn()
    if not c.execute("SELECT 1 FROM import_run WHERE id=? AND user_id IS ?", (run_id, user_id)).fetchone():
        raise LookupError("Lauf nicht gefunden")
    return [{"outcome": r["outcome"], "title": r["title"], "author": r["author"], "reason": r["reason"],
             **(json.loads(r["extra"]) if r["extra"] else {})}
            for r in c.execute("SELECT * FROM import_run_item WHERE run_id=? ORDER BY CASE outcome WHEN 'unclear' THEN 0"
                               " WHEN 'failed' THEN 1 WHEN 'added' THEN 2 ELSE 3 END, title", (run_id,))]
