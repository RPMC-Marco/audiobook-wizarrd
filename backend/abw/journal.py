"""Rückgängig für Stapeländerungen in Audiobookshelf.

Bevor ABW die Angaben mehrerer Bücher in Audiobookshelf ändert (Matchen nach der Ablage, «von Audible ergänzen»,
ASIN-Abgleich), sichert es je Buch die bisherigen Angaben samt Tags und, wo der Abgleich das Cover ersetzen kann, das
Cover. Ein Stapel lässt sich als Ganzes zurücksetzen. Dateien selbst (eingebettete Tags) sichert das Journal nicht.
Es bleiben die letzten KEEP Stapel; ältere verfallen samt gesicherten Covern.
"""
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from . import config, db

KEEP = 30
# Felder, die Audiobookshelf beim Match überschreibt und die ABW zurückschreibt
FIELDS = ("title", "subtitle", "authors", "narrators", "series", "genres", "publishedYear", "publishedDate", "publisher",
          "description", "isbn", "asin", "language", "explicit", "abridged")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dir(batch_id: int) -> Path:
    return Path(config.DATA_DIR) / "journal" / str(batch_id)


def _before(md: dict) -> dict:
    out = {k: md.get(k) for k in FIELDS if k in md}
    if "authors" in out:
        out["authors"] = [{"name": a["name"]} for a in out["authors"] or [] if a.get("name")]
    if "series" in out:
        out["series"] = [{"name": s["name"], "sequence": s.get("sequence")} for s in out["series"] or [] if s.get("name")]
    return out


class Batch:
    """Ein Stapel; record() vor jeder Änderung eines Buchs. Ohne aufgezeichnete Bücher bleibt kein Eintrag."""

    def __init__(self, kind: str, label: str):
        self.kind, self.label, self.id = kind, label, None

    def record(self, http, book_id: int, abs_item_id: str, cover: bool = False) -> None:
        c = db.conn()
        if self.id is None:
            self.id = c.execute("INSERT INTO change_batch(kind, label, created) VALUES(?,?,?)", (self.kind, self.label, _now())).lastrowid
            _prune(c)
        media = http.get(f"/api/items/{abs_item_id}").raise_for_status().json()["media"]
        cover_file = None
        if cover and media.get("coverPath"):
            try:
                r = http.get(f"/api/items/{abs_item_id}/cover", params={"raw": 1})
                if r.status_code == 200 and r.content:
                    d = _dir(self.id)
                    d.mkdir(parents=True, exist_ok=True)
                    f = d / f"{book_id}{_ext(r.headers.get('content-type'))}"
                    f.write_bytes(r.content)
                    cover_file = str(f)
            except Exception:  # noqa: BLE001 — ohne gesichertes Cover lassen sich die Angaben trotzdem zurücksetzen
                cover_file = None
        c.execute("INSERT INTO change_item(batch_id, book_id, abs_item_id, before, cover_file) VALUES(?,?,?,?,?)",
                  (self.id, book_id, abs_item_id, json.dumps({"metadata": _before(media.get("metadata") or {}),
                                                              "tags": media.get("tags") or []}, ensure_ascii=False), cover_file))


def _ext(ctype: str | None) -> str:
    return {"image/png": ".png", "image/webp": ".webp"}.get((ctype or "").split(";")[0].strip(), ".jpg")


def _prune(c) -> None:
    old = [r["id"] for r in c.execute("SELECT id FROM change_batch ORDER BY id DESC LIMIT -1 OFFSET ?", (KEEP,))]
    for bid in old:
        shutil.rmtree(_dir(bid), ignore_errors=True)
        c.execute("DELETE FROM change_item WHERE batch_id=?", (bid,))
        c.execute("DELETE FROM change_batch WHERE id=?", (bid,))


def batches() -> list[dict]:
    c = db.conn()
    return [{**dict(r), "items": c.execute("SELECT COUNT(*) FROM change_item WHERE batch_id=?", (r["id"],)).fetchone()[0]}
            for r in c.execute("SELECT * FROM change_batch ORDER BY id DESC")]


def items(batch_id: int) -> list[dict]:
    return [dict(r) for r in db.conn().execute(
        "SELECT i.book_id, b.title, e.name series, b.sequence, i.cover_file IS NOT NULL cover FROM change_item i"
        " LEFT JOIN book b ON b.id=i.book_id LEFT JOIN edition e ON e.id=b.edition_id WHERE i.batch_id=? ORDER BY b.title", (batch_id,))]


def undo(batch_id: int) -> dict:
    """Alle Bücher des Stapels auf den gesicherten Stand zurücksetzen (Angaben, Tags, Cover)."""
    from . import abs as abs_mod
    c = db.conn()
    b = c.execute("SELECT * FROM change_batch WHERE id=?", (batch_id,)).fetchone()
    if not b:
        raise LookupError("Stapel nicht gefunden")
    if b["undone"]:
        raise ValueError("Dieser Stapel ist schon zurückgesetzt")
    done, failed = 0, []
    with abs_mod._client() as http:
        for it in c.execute("SELECT * FROM change_item WHERE batch_id=?", (batch_id,)).fetchall():
            before = json.loads(it["before"])
            try:
                http.patch(f"/api/items/{it['abs_item_id']}/media", json={"metadata": before["metadata"], "tags": before["tags"]}).raise_for_status()
                if it["cover_file"] and Path(it["cover_file"]).is_file():
                    f = Path(it["cover_file"])
                    http.post(f"/api/items/{it['abs_item_id']}/cover", files={"cover": (f.name, f.read_bytes())}).raise_for_status()
                asin = before["metadata"].get("asin")
                c.execute("UPDATE book SET asin=? WHERE id=?", (asin if asin and len(asin) == 10 else None, it["book_id"]))
                if b["kind"] == "asin":  # nicht gleich wieder setzen
                    c.execute("UPDATE asin_check SET state='undone', asin=? WHERE book_id=?", (asin or None, it["book_id"]))
                done += 1
            except Exception as exc:  # noqa: BLE001 — die übrigen Bücher trotzdem zurücksetzen
                failed.append(f"{it['book_id']}: {exc}"[:200])
    c.execute("UPDATE change_batch SET undone=?, undo_note=? WHERE id=?", (_now(), "; ".join(failed)[:1000] or None, batch_id))
    return {"done": done, "failed": len(failed)}
