"""Audible Originals: Hörbücher, die Audible selbst verlegt. Zu vielen gibt es kein E-Book. ABW fragt dafür den Verlag der
Hörbücher ohne E-Book bei Audible ab und merkt ihn sich; markiert wird nichts von selbst, denn auch Neuaufnahmen von
Klassikern tragen diesen Verlag."""
import re
import threading

from . import audible, config, db

ORIGINAL = re.compile(r"^\s*audible originals?\b", re.I)
# Nur Bücher, deren E-Book fehlt und die Audible kennt; ein leerer Verlag heisst «gefragt, nichts gefunden»
OPEN = ("SELECT id, lang, asin FROM book WHERE owned=1 AND COALESCE(epub,0)=0 AND no_ebook IS NULL AND length(asin)=10"
        " AND publisher IS NULL")
STATE: dict = {"running": False, "done": 0, "total": 0, "error": None}
_lock = threading.Lock()


def is_original(publisher: str | None) -> bool:
    return bool(ORIGINAL.match(publisher or ""))


def status() -> dict:
    return {**STATE, "unchecked": db.conn().execute(f"SELECT COUNT(*) FROM ({OPEN})").fetchone()[0]}


def start() -> dict:
    """Verlage im Hintergrund abfragen, 50 Bücher je Anfrage."""
    with _lock:
        if not STATE["running"]:
            rows = [dict(r) for r in db.conn().execute(OPEN)]
            STATE.update(running=bool(rows), done=0, total=len(rows), error=None)
            if rows:
                threading.Thread(target=_run, args=(rows,), daemon=True).start()
    return status()


def _run(rows: list[dict]) -> None:
    c = db.conn()
    try:
        for lang in sorted({r["lang"] for r in rows if r["lang"] in config.MARKETPLACE}):
            mine = [r for r in rows if r["lang"] == lang]
            for i in range(0, len(mine), 50):
                part = mine[i:i + 50]
                got = {p.get("asin"): p.get("publisher_name") for p in audible.products(lang, [r["asin"] for r in part])}
                for r in part:
                    c.execute("UPDATE book SET publisher=? WHERE id=?", (got.get(r["asin"]) or "", r["id"]))
                STATE["done"] += len(part)
    except Exception as exc:  # noqa: BLE001 — was schon gefragt ist, bleibt; der nächste Start macht weiter
        STATE["error"] = f"Audible ist gerade nicht erreichbar: {exc}"[:200]
    finally:
        STATE["running"] = False
