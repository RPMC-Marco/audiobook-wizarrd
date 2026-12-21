"""Kapitel ergänzen: Bücher aus einer einzigen Datei ohne Kapitelmarken bekommen die Kapitel von Audible. Bücher mit
Kapiteln, die nur Nummern tragen, bekommen auf Wunsch deren Namen (unten, «Kapitelnamen von Audible»).

Die Audiodatei wird nicht verändert. Die Kapitel werden über die Schnittstelle von Audiobookshelf gesetzt.
"""
import json
import re
from datetime import datetime, timezone

import httpx

from . import abs as abs_mod
from . import config, db, langs

REGION = {x.code: x.chapters for x in langs.LANGS}  # falls kein Store eingestellt ist


def region(lang: str) -> str:
    """Kapitel aus dem Audible-Store der Bibliothek: ASIN und Kapitel gelten je Store."""
    return getattr(config, f"AUDIBLE_REGION_{lang.upper()}", None) or REGION[lang]


def candidates_sql() -> str:
    return ("SELECT id FROM book WHERE owned=1 AND num_files=1 AND COALESCE(num_chapters, 0) <= 1 AND asin IS NOT NULL AND length(asin)=10"
            " AND abs_item_id IS NOT NULL AND id NOT IN (SELECT book_id FROM chapter_job)")


def fetch(asin: str, lang: str) -> dict | None:
    r = httpx.get(f"https://api.audnex.us/books/{asin}/chapters", params={"region": region(lang)}, timeout=30)
    if r.status_code in (400, 404):
        return None
    r.raise_for_status()
    return r.json()


def apply(book: dict) -> str:
    """Setzt die Kapitel, wenn die Laufzeit bei Audible zur Datei passt. Liefert einen Satz zum Ergebnis."""
    data = fetch(book["asin"], book["lang"])
    chapters = (data or {}).get("chapters") or []
    if len(chapters) < 2:
        raise ValueError("Audible hat zu dieser Ausgabe keine Kapitel")
    with abs_mod._client() as http:
        item = http.get(f"/api/items/{book['abs_item_id']}", params={"expanded": 1}).raise_for_status().json()
        media = item["media"]
        if len(media.get("chapters") or []) > 1:
            raise ValueError("In Audiobookshelf sind schon Kapitel vorhanden")
        duration = float(media.get("duration") or 0)
        want = (data.get("runtimeLengthMs") or 0) / 1000
        if not duration or abs(duration - want) > 60:
            raise ValueError(f"Laufzeit passt nicht zu Audible ({round(duration / 60)} min statt {round(want / 60)} min)")
        out = []
        for i, ch in enumerate(chapters):
            start = ch["startOffsetMs"] / 1000
            end = (chapters[i + 1]["startOffsetMs"] / 1000) if i + 1 < len(chapters) else duration
            if start >= duration:
                break
            out.append({"id": i, "start": round(start, 3), "end": round(min(end, duration), 3), "title": ch.get("title") or f"Kapitel {i + 1}"})
        http.post(f"/api/items/{book['abs_item_id']}/chapters", json={"chapters": out}).raise_for_status()
    return f"{len(out)} Kapitel von Audible gesetzt"


def auto(progress=lambda msg: None) -> str:
    c = db.conn()
    n = c.execute(f"SELECT COUNT(*) FROM ({candidates_sql()})").fetchone()[0]
    if db.setting("auto_chapters") != "1":
        return f"Kapitel ergänzen ist ausgeschaltet, {n} Bücher kämen in Frage"
    done = skipped = 0
    for row in c.execute(candidates_sql() + " LIMIT 15").fetchall():
        b = dict(c.execute("SELECT * FROM book WHERE id=?", (row["id"],)).fetchone())
        progress(f"Kapitel für «{b['title']}»")
        try:
            msg, state = apply(b), "done"
            done += 1
        except ValueError as exc:
            msg, state = str(exc), "skipped"
            skipped += 1
        except Exception as exc:
            msg, state = f"Fehler: {exc}"[:200], "failed"
            skipped += 1
        c.execute("INSERT OR REPLACE INTO chapter_job(book_id, state, message, at) VALUES(?,?,?,?)",
                  (b["id"], state, msg, datetime.now(timezone.utc).isoformat()))
    return f"{done} Bücher mit Kapiteln ergänzt, {skipped} übersprungen, {max(0, n - done - skipped)} offen"


def overview() -> dict:
    c = db.conn()
    return {"pending": c.execute(f"SELECT COUNT(*) FROM ({candidates_sql()})").fetchone()[0],
            "counts": {r["state"]: r["n"] for r in c.execute("SELECT state, COUNT(*) n FROM chapter_job GROUP BY state")},
            "recent": [dict(r) for r in c.execute("SELECT j.*, b.title FROM chapter_job j JOIN book b ON b.id=j.book_id ORDER BY j.at DESC LIMIT 15")]}


# ---------- Kapitelnamen von Audible ----------
# Bücher mit Kapitelmarken, die nur Nummern tragen («Chapter 1», «Track 01», «001»), bekommen die Namen von Audible,
# wenn Audible für dieselbe Ausgabe echte Namen führt und die Kapitel zusammenpassen: gleiche Anzahl und jeder Anfang
# höchstens NAME_TOLERANCE Sekunden daneben, ein gleichbleibender Versatz (längeres Intro) zählt nicht. Die Grenzen
# bleiben, nur die Namen ändern sich. Stichprobe 19.12. (150 Bücher): 41 % tragen nur Nummern, bei etwa 8 % des
# Bestands hat Audible echte Namen, bei etwa 3 % passen die Grenzen. Zuerst entstehen nur Vorschläge
# (Tabelle chapter_names); übernommen wird von Hand oder mit dem Schalter auto_chapter_names.

GENERIC = re.compile(r"^\s*((chapter|chap|kapitel|track|teil|part|cd|disc|chapitre|hoofdstuk)\s*)?[-_#.]?\s*\d+\s*$"
                     r"|^\s*\d+\s*[-_.]\s*(track|kapitel|chapter)?\s*\d*\s*$|^\s*\d+-\d+\s+track\s*\d+\s*$", re.I)
NAME_TOLERANCE = 3.0
NAMES_PER_RUN = 30


def generic(titles: list[str]) -> bool:
    """Tragen die Kapitel nur Nummern? Mindestens 80 % der Namen."""
    return bool(titles) and sum(1 for x in titles if GENERIC.search(x or "")) >= 0.8 * len(titles)


def names_candidates_sql() -> str:
    return ("SELECT id FROM book WHERE owned=1 AND COALESCE(num_chapters, 0) > 1 AND asin IS NOT NULL AND length(asin)=10"
            " AND abs_item_id IS NOT NULL AND id NOT IN (SELECT book_id FROM chapter_names)")


def propose(book: dict, own: list[dict]) -> tuple[str, str, list[dict] | None]:
    """(Zustand, Satz, neue Kapitel). Zustand: proposed (Vorschlag), named (hat schon Namen), skipped (passt nicht)."""
    titles = [c.get("title") or "" for c in own]
    if not generic(titles):
        return "named", "Die Kapitel tragen schon Namen", None
    data = fetch(book["asin"], book["lang"])
    aud = (data or {}).get("chapters") or []
    names = [c.get("title") or "" for c in aud]
    if len(aud) < 2 or generic(names):
        return "skipped", "Audible führt für diese Ausgabe auch nur Nummern", None
    if len(aud) != len(own):
        return "skipped", f"Audible hat {len(aud)} Kapitel, die Datei {len(own)}", None
    diffs = [float(o["start"]) - a["startOffsetMs"] / 1000 for o, a in zip(own, aud)]
    if max(diffs) - min(diffs) > NAME_TOLERANCE:
        return "skipped", f"Die Kapitelanfänge weichen bis {round(max(abs(d - diffs[0]) for d in diffs))} s von Audible ab", None
    new = [{**o, "title": a.get("title") or o.get("title")} for o, a in zip(own, aud)]
    shift = f", Versatz {diffs[0]:+.0f} s" if abs(diffs[0]) >= 1 else ""
    return "proposed", f"{len(new)} Kapitelnamen von Audible{shift}", new


def names_scan(progress=lambda msg: None) -> str:
    """Vorschläge sammeln (liest nur); mit dem Schalter auto_chapter_names werden passende Namen gleich übernommen."""
    c = db.conn()
    rows = c.execute(names_candidates_sql() + f" ORDER BY id DESC LIMIT {NAMES_PER_RUN}").fetchall()
    auto_apply = db.setting("auto_chapter_names") == "1"
    counts = {"proposed": 0, "named": 0, "skipped": 0, "failed": 0, "applied": 0}
    with abs_mod._client() as http:
        for row in rows:
            b = dict(c.execute("SELECT * FROM book WHERE id=?", (row["id"],)).fetchone())
            progress(f"Kapitelnamen für «{b['title']}»")
            preview = None
            try:
                item = http.get(f"/api/items/{b['abs_item_id']}", params={"expanded": 1}).raise_for_status().json()
                own = item["media"].get("chapters") or []
                state, msg, new = propose(b, own)
                if new:
                    preview = json.dumps({"old": [x.get("title") for x in own], "new": new}, ensure_ascii=False)
            except Exception as exc:
                state, msg = "failed", f"Fehler: {exc}"[:200]
            c.execute("INSERT OR REPLACE INTO chapter_names(book_id, state, message, preview, at) VALUES(?,?,?,?,?)",
                      (b["id"], state, msg, preview, datetime.now(timezone.utc).isoformat()))
            counts[state] += 1
            if state == "proposed" and auto_apply:
                try:
                    apply_names(b["id"])
                    counts["applied"] += 1
                except Exception:
                    pass
    if not rows:
        return "Alle Bücher mit Kapiteln sind geprüft"
    return (f"{len(rows)} Bücher geprüft: {counts['proposed']} Vorschläge" + (f", {counts['applied']} übernommen" if counts["applied"] else "")
            + f", {counts['named']} schon mit Namen, {counts['skipped']} passen nicht, {counts['failed']} Fehler")


def apply_names(book_id: int) -> str:
    """Vorschlag übernehmen: nur die Namen, Grenzen wie in Audiobookshelf. Prüft vorher, dass sich dort nichts geändert hat."""
    c = db.conn()
    row = c.execute("SELECT n.preview, b.abs_item_id FROM chapter_names n JOIN book b ON b.id=n.book_id WHERE n.book_id=? AND n.state='proposed'",
                    (book_id,)).fetchone()
    if not row or not row["preview"]:
        raise LookupError("Kein Vorschlag für dieses Buch")
    new = json.loads(row["preview"])["new"]
    with abs_mod._client() as http:
        item = http.get(f"/api/items/{row['abs_item_id']}", params={"expanded": 1}).raise_for_status().json()
        own = item["media"].get("chapters") or []
        if len(own) != len(new) or any(abs(float(o["start"]) - float(n["start"])) > 0.5 for o, n in zip(own, new)):
            c.execute("UPDATE chapter_names SET state='skipped', message=? WHERE book_id=?", ("Die Kapitel wurden inzwischen geändert", book_id))
            raise ValueError("Die Kapitel in Audiobookshelf haben sich inzwischen geändert")
        out = [{"id": i, "start": o["start"], "end": o["end"], "title": n["title"]} for i, (o, n) in enumerate(zip(own, new))]
        http.post(f"/api/items/{row['abs_item_id']}/chapters", json={"chapters": out}).raise_for_status()
    c.execute("UPDATE chapter_names SET state='applied', at=? WHERE book_id=?", (datetime.now(timezone.utc).isoformat(), book_id))
    return f"{len(out)} Kapitelnamen übernommen"


def dismiss_names(book_id: int) -> None:
    db.conn().execute("UPDATE chapter_names SET state='dismissed' WHERE book_id=? AND state='proposed'", (book_id,))


def names_overview(limit: int = 200) -> dict:
    c = db.conn()
    counts = {r["state"]: r["n"] for r in c.execute("SELECT state, COUNT(*) n FROM chapter_names GROUP BY state")}
    pending = c.execute(f"SELECT COUNT(*) FROM ({names_candidates_sql()})").fetchone()[0]
    rows = c.execute("SELECT n.book_id, n.message, n.preview, n.at, b.title, b.sequence, e.name series, e.series_id FROM chapter_names n"
                     " JOIN book b ON b.id=n.book_id LEFT JOIN edition e ON e.id=b.edition_id WHERE n.state='proposed' ORDER BY n.at DESC LIMIT ?",
                     (limit,)).fetchall()
    items = []
    for r in rows:
        p = json.loads(r["preview"])
        items.append({k: r[k] for k in ("book_id", "message", "at", "title", "sequence", "series", "series_id")}
                     | {"pairs": [[o, n["title"]] for o, n in zip(p["old"], p["new"])]})
    return {"pending": pending, "counts": counts, "auto": db.stored("auto_chapter_names") == "1", "items": items}
