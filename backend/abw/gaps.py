"""Metadaten-Lücken im Bestand: Bücher ohne ASIN, Sprecher, Cover, Erscheinungsjahr, Beschreibung oder Kapitel.

Die Zahlen kommen aus dem letzten Bestandsabgleich mit Audiobookshelf. «Von Audible ergänzen» lässt Audiobookshelf die
gewählten Bücher über ihre ASIN mit Audible abgleichen, aber nur leere Felder füllen («overrideDetails» und
«overrideCover» aus); vorhandene Angaben bleiben. Serie und ASIN setzt ABW danach auf den Stand vor dem Abgleich zurück,
wie beim Matchen nach der Ablage (`abs.match_imported`). Ohne ASIN hilft nur die Aufgabe «ASIN abgleichen».
"""
import threading
from datetime import datetime, timezone

from . import abs as abs_mod
from . import config, db, journal

# Art -> (Bedingung in SQL, Beschreibung). Alle nur für Hörbücher im Bestand.
KINDS = {
    "asin": ("(b.asin IS NULL OR length(b.asin)<>10)", "ohne ASIN"),
    "narrator": ("COALESCE(trim(b.narrator), '')=''", "ohne Sprecher"),
    "cover": ("b.has_cover=0", "ohne Cover"),
    "year": ("b.pub_year IS NULL", "ohne Erscheinungsjahr"),
    "desc": ("b.has_desc=0", "ohne Beschreibung"),
    "chapters": ("COALESCE(b.num_chapters, 0)<=1 AND b.num_files=1 AND b.runtime_min>=60", "ohne Kapitel (eine Datei ab 1 h)"),
}
FILLABLE = {"narrator", "cover", "year", "desc"}  # füllt der Abgleich mit Audible
BASE = "FROM book b LEFT JOIN edition e ON e.id=b.edition_id WHERE b.owned=1 AND b.abs_item_id IS NOT NULL AND COALESCE(b.num_files, 1)>0"
FILL_MAX = 50  # Bücher je Auftrag

STATE: dict = {"running": False, "done": 0, "total": 0, "failed": 0, "finished": None}
_lock = threading.Lock()


def counts() -> dict[str, int]:
    c = db.conn()
    return {k: c.execute(f"SELECT COUNT(*) {BASE} AND {cond}").fetchone()[0] for k, (cond, _) in KINDS.items()}


def items(kind: str, limit: int = 300) -> list[dict]:
    if kind not in KINDS:
        raise ValueError("Unbekannte Lücke")
    c = db.conn()
    rows = c.execute(f"SELECT b.id, b.title, b.author, b.narrator, b.asin, b.lang, b.abs_item_id, b.sequence, b.pub_year, b.abs_match,"
                     f" b.gap_fill, e.name series, e.series_id {BASE} AND {KINDS[kind][0]} ORDER BY b.added_at DESC LIMIT ?", (limit,))
    out = []
    for r in rows:
        valid = bool(r["asin"]) and len(r["asin"]) == 10
        out.append({
            "id": r["id"], "title": r["title"], "author": r["author"], "series": r["series"], "series_id": r["series_id"],
            "sequence": r["sequence"], "asin": r["asin"] if valid else None, "cover": f"/api/cover/{r['abs_item_id']}",
            # Woher die Angaben kommen: Abgleich mit Audible (nach der Ablage oder hier), sonst Ordner und Tags der Dateien
            "source": "audible" if r["abs_match"] and not r["abs_match"].startswith(("offen", "Fehler")) else "files",
            "matched": r["abs_match"] if r["abs_match"] and not r["abs_match"].startswith(("offen", "Fehler")) else None,
            "link": f"/serie/{r['series_id']}?buch={r['id']}" if r["series_id"] else
                    f"/einzelbuecher/{db.norm(abs_mod.primary_author(r['author'] or '') or 'Unbekannt') or 'unbekannt'}?buch={r['id']}",
            "abs_url": f"{config.ABS_PUBLIC_URL}/item/{r['abs_item_id']}" if config.ABS_PUBLIC_URL else None,
            "fill": r["gap_fill"], "fillable": valid and kind in FILLABLE,
        })
    return out


def start_fill(book_ids: list[int]) -> dict:
    """Abgleich im Hintergrund starten; höchstens FILL_MAX Bücher, nur solche mit gültiger ASIN."""
    with _lock:
        if STATE["running"]:
            raise RuntimeError("Läuft schon")
        c = db.conn()
        q = ",".join("?" * len(book_ids[:FILL_MAX])) or "NULL"
        rows = [dict(r) for r in c.execute(f"SELECT id, abs_item_id, asin, lang, title FROM book WHERE id IN ({q}) AND owned=1"
                                           " AND abs_item_id IS NOT NULL AND length(asin)=10", book_ids[:FILL_MAX])]
        STATE.update(running=bool(rows), done=0, total=len(rows), failed=0, finished=None)
    if rows:
        threading.Thread(target=_fill, args=(rows,), daemon=True).start()
    return dict(STATE)


def _fill(rows: list[dict]) -> None:
    c = db.conn()
    batch = journal.Batch("gaps", "Leere Felder von Audible ergänzt")
    try:
        with abs_mod._client() as http:
            for b in rows:
                now = datetime.now(timezone.utc).isoformat()
                try:
                    item = f"/api/items/{b['abs_item_id']}"
                    batch.record(http, b["id"], b["abs_item_id"], cover=True)
                    md = http.get(item).raise_for_status().json()["media"]["metadata"]
                    keep = {"series": [{"name": se["name"], "sequence": se.get("sequence")} for se in md.get("series") or []],
                            "asin": md.get("asin") or b["asin"]}
                    res = http.post(f"{item}/match", json={"provider": config.ABS_PROVIDER[b["lang"]], "asin": keep["asin"],
                                                           "overrideCover": False, "overrideDetails": False}).raise_for_status().json()
                    http.patch(f"{item}/media", json={"metadata": keep}).raise_for_status()
                    if res.get("warning"):
                        raise RuntimeError(res["warning"])
                    _reread(c, http, item, b["id"])
                    c.execute("UPDATE book SET gap_fill=? WHERE id=?", (now, b["id"]))
                except Exception as exc:  # noqa: BLE001 — je Buch festhalten, der Auftrag geht weiter
                    STATE["failed"] += 1
                    c.execute("UPDATE book SET gap_fill=? WHERE id=?", (f"Fehler: {exc}"[:200], b["id"]))
                STATE["done"] += 1
    finally:
        STATE.update(running=False, finished=datetime.now(timezone.utc).isoformat())


def _reread(c, http, item: str, book_id: int) -> None:
    """Neue Werte dieses Buchs gleich übernehmen; der nächste Bestandsabgleich holt sonst alles."""
    media = http.get(item).raise_for_status().json()["media"]
    md = media["metadata"]
    narrator = md.get("narratorName") or ", ".join(md.get("narrators") or []) or None
    year = str(md.get("publishedYear") or "").strip()[:4] or None
    c.execute("UPDATE book SET narrator=?, pub_year=?, has_cover=?, has_desc=? WHERE id=?",
              (narrator, year, 1 if media.get("coverPath") else 0, 1 if (md.get("description") or "").strip() else 0, book_id))


def overview() -> dict:
    return {"counts": counts(), "labels": {k: v[1] for k, v in KINDS.items()}, "fillable": sorted(FILLABLE),
            "state": dict(STATE), "max": FILL_MAX}
