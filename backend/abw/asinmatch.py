"""Bücher im Bestand der richtigen Audible-Ausgabe zuordnen (ASIN).

Fehlt die ASIN und ist der Treffer sicher, setzt die Aufgabe sie in Audiobookshelf (nur die ASIN, protokolliert und
rückgängig zu machen). Alles andere wird nur gemeldet und unter «Werkzeuge» zum Übernehmen angeboten.

Woher eine ASIN in Audiobookshelf stammt (von Hand, Match, Dateitags), ist dort nicht festgehalten. Darum wird jede
vorhandene ASIN geprüft und gemeldet, wenn eine andere Ausgabe klar besser passt. Stärkste Merkmale sind die Laufzeit
der Dateien und die Kapitelmarken (Audiocheck gegen die Kapitel der Audible-Ausgabe).
"""
import csv
import json
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from . import abs as abs_mod
from . import audible, chapters, config, db

SURE = 8  # Mindestpunkte für eine automatische Zuordnung
MARGIN = 3  # Vorsprung auf den nächsten Kandidaten
HINT = 4  # Mindestpunkte für einen Vorschlag
TOLERANCE_S = 3.0  # Kapitelanfang gilt als gleich, wenn er so nah liegt (nach Verschiebung um ein Intro)


def _title_score(title: str | None, cand: str | None) -> int:
    mine, theirs = audible._title_keys(title), audible._title_keys(cand)
    if mine & theirs:
        return 3
    a, b = set(db.norm(w) for w in (title or "").split()) - {""}, set(db.norm(w) for w in (cand or "").split()) - {""}
    return 1 if a and b and len(a & b) / len(a | b) >= 0.6 else 0


def _people(text: str | None) -> set[str]:
    return {db.norm(abs_mod.primary_author(x, resolve=False)) for x in (text or "").replace(";", ",").replace("&", ",").split(",") if x.strip()}


def duration_diff(own_min: int | None, cand_min: int | None) -> float | None:
    """Abweichung der Laufzeit als Anteil der Audible-Laufzeit, None ohne beide Werte."""
    if not own_min or not cand_min:
        return None
    return abs(own_min - cand_min) / cand_min


def chapter_match(own: list[float], theirs: list[float]) -> float | None:
    """Anteil der Audible-Kapitelanfänge, zu denen die Datei einen Anfang im Abstand von TOLERANCE_S hat. Ein Intro
    verschiebt alle Marken gleich: die Verschiebung wird aus den ersten Kapitelpaaren geschätzt. None, wenn eine Seite
    keine echten Kapitel hat."""
    if len(own) < 2 or len(theirs) < 2:
        return None
    shifts = {round(o - t, 1) for o in own[:4] for t in theirs[:4]}
    best = 0
    for d in shifts:
        hits = sum(1 for t in theirs if any(abs(o - t - d) <= TOLERANCE_S for o in own))
        best = max(best, hits)
    return best / len(theirs)


def score(book: dict, cand: dict, chap: float | None = None) -> tuple[int, list[str]]:
    """Punkte für einen Audible-Kandidaten (Produkt wie vom Katalog geliefert) und die Gründe in Kurzform."""
    pts, why = 0, []
    if cand.get("language") and cand["language"] != config.AUDIBLE_LANG[book["lang"]]:
        return -99, ["andere Sprache"]
    authors = {db.norm(a["name"]) for a in cand.get("authors") or []}
    mine = _people(book.get("author")) - {"unbekannt", ""}
    if mine and authors and not mine & authors:
        return -99, ["anderer Autor"]
    t = _title_score(book.get("title"), cand.get("title"))
    if t == 0 and book.get("subtitle"):
        t = _title_score(book["subtitle"], cand.get("title"))
    pts += t
    why.append({3: "Titel gleich", 1: "Titel ähnlich", 0: "Titel anders"}[t])
    narr = {db.norm(n["name"]) for n in cand.get("narrators") or []}
    own_narr = _people(book.get("narrator"))
    if narr and own_narr:
        if narr & own_narr:
            pts += 2
            why.append("Sprecher gleich")
        else:
            pts -= 2
            why.append("Sprecher anders")
    if book.get("seq") is not None:
        seqs = {db.parse_seq(s.get("sequence")) for s in cand.get("series") or []}
        if book["seq"] in seqs:
            pts += 2
            why.append("Band gleich")
        elif seqs - {None}:
            pts -= 1
            why.append("Band anders")
    d = duration_diff(book.get("runtime_min"), cand.get("runtime_length_min"))
    if d is not None:
        if d <= 0.02:
            pts += 4
        elif d <= 0.05:
            pts += 2
        elif d > 0.10:
            pts -= 4
        why.append(f"Laufzeit {d:+.0%}".replace("+", "±"))
    if chap is not None:
        if chap >= 0.8:  # nur als Beleg: Dateien mit einer Marke je Datei oder Teil passen selten, ohne falsch zu sein
            pts += 4
        why.append(f"Kapitel {chap:.0%}")
    return pts, why


def _dur(why: list[str]) -> int | None:
    """Laufzeitabweichung in Prozent aus den Gründen, None ohne Vergleich."""
    return next((int(w.split("±")[1].rstrip("%")) for w in why if w.startswith("Laufzeit")), None)


def sure(best: tuple, second: tuple | None) -> bool:
    """Zuordnung ohne Rückfrage: genug Punkte, Laufzeit eng, Titel nicht fremd, klarer Abstand."""
    pts, why = best[0], best[1]
    tight = (d := _dur(why)) is not None and d <= 2
    return pts >= SURE and tight and "Titel anders" not in why and (second is None or pts - second[0] >= MARGIN)


def fits(s: tuple | None) -> bool:
    """Taugt als Vorschlag: einige Punkte und Laufzeit nicht weit daneben (sonst eher gekürzte oder andere Ausgabe)."""
    return bool(s) and s[0] >= HINT and (_dur(s[1]) or 0) <= 10 and "Titel anders" not in s[1]


# ---------- Prüfen im Hintergrund ----------

BATCH = 30  # Bücher pro Lauf (je etwa zwei Sekunden: Audible, Audnexus, Audiobookshelf)
RECHECK = timedelta(days=30)  # ohne Treffer oder unklar: nach dieser Zeit noch einmal
# Ergebnis des Probelaufs -> Zustand in asin_check
STATE = {"bestätigt": "ok", "kein Treffer": "nomatch", "Vorschlag": "report", "Widerspruch": "report",
         "vorhandene passt nicht, Vorschlag": "report", "vorhandene passt nicht, keine bessere": "nobetter",
         "unklar": "unclear", "vorhandene nicht im Store": "unclear", "sicher": "sure"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def due_sql() -> str:
    """Bücher, die (wieder) zu prüfen sind: nie geprüft, ASIN seither geändert, oder ohne Ergebnis und lange her.
    Bücher ohne gültige ASIN zuerst, dann solche mit auffälliger Laufzeit."""
    old = (datetime.now(timezone.utc) - RECHECK).isoformat()
    return ("SELECT b.id FROM book b LEFT JOIN asin_check a ON a.book_id=b.id"
            " WHERE b.owned=1 AND b.abs_item_id IS NOT NULL AND b.runtime_min > 0 AND (a.book_id IS NULL"
            " OR COALESCE(a.asin, '') <> COALESCE(b.asin, '')"
            f" OR (a.state IN ('nomatch', 'unclear', 'nobetter') AND a.checked_at < '{old}'))"
            " ORDER BY COALESCE(length(b.asin), 0) = 10,"
            " NOT (b.audible_min > 0 AND abs(b.runtime_min - b.audible_min) > 0.05 * b.audible_min), b.id DESC")


def _store(c, book: dict, row: dict, state: str, **extra) -> None:
    c.execute("INSERT OR REPLACE INTO asin_check(book_id, asin, state, best, best_title, best_min, asin_min, best_why, asin_why,"
              " checked_at, applied_at, prev_asin) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
              (book["id"], extra.get("asin", book.get("asin")), state, row.get("best") or None, row.get("best_title") or None,
               row.get("best_min"), row.get("asin_min"), json.dumps(row.get("best_reasons") or [], ensure_ascii=False),
               json.dumps(row.get("asin_reasons") or [], ensure_ascii=False), _now(), extra.get("applied_at"), extra.get("prev_asin")))


def _write(http, c, book: dict, asin: str, match: bool, batch=None) -> None:
    """ASIN in Audiobookshelf setzen. match: danach alle Angaben von Audible übernehmen (wie «Match»), Serie wie vorher.
    batch: Journal für «Rückgängig» (journal.Batch); der bisherige Stand wird vorher gesichert."""
    item = f"/api/items/{book['abs_item_id']}"
    if batch is not None:
        batch.record(http, book["id"], book["abs_item_id"], cover=match)
    if match:
        md = http.get(item).raise_for_status().json()["media"]["metadata"]
        keep = {"series": [{"name": se["name"], "sequence": se.get("sequence")} for se in md.get("series") or []], "asin": asin}
        http.post(f"{item}/match", json={"provider": config.ABS_PROVIDER[book["lang"]], "asin": asin,
                                         "overrideCover": True, "overrideDetails": True}).raise_for_status()
        http.patch(f"{item}/media", json={"metadata": keep}).raise_for_status()
    else:
        http.patch(f"{item}/media", json={"metadata": {"asin": asin}}).raise_for_status()
    c.execute("UPDATE book SET asin=? WHERE id=?", (asin, book["id"]))


def auto(progress=lambda msg: None) -> str:
    c = db.conn()
    due = c.execute(f"SELECT COUNT(*) FROM ({due_sql()})").fetchone()[0]
    if db.setting("auto_asin") != "1":
        return f"ASIN-Abgleich ist ausgeschaltet, {due} Bücher wären zu prüfen"
    done = written = reported = 0
    from . import journal
    batch = journal.Batch("asin", "ASIN bei sicherem Treffer gesetzt")
    with abs_mod._client() as http:
        for r in c.execute(due_sql() + f" LIMIT {BATCH}").fetchall():
            book = dict(c.execute("SELECT * FROM book WHERE id=?", (r["id"],)).fetchone())
            progress(f"{done + 1} von {min(due, BATCH)}: {book['title']}")
            try:
                row = check(c, http, book, blind=False)
            except Exception as exc:  # noqa: BLE001 - ein Buch darf den Lauf nicht beenden; nächster Versuch nach RECHECK
                _store(c, book, {}, "unclear")
                print(f"ASIN-Abgleich {book['id']}: {exc}", flush=True)
                continue
            state = STATE.get(row["verdict"], "unclear")
            if state == "sure":
                _write(http, c, book, row["best"], match=False, batch=batch)
                _store(c, book, row, "set", asin=row["best"], applied_at=_now(), prev_asin=book.get("asin"))
                written += 1
            else:
                _store(c, book, row, state)
                reported += state == "report"
            done += 1
    left = c.execute(f"SELECT COUNT(*) FROM ({due_sql()})").fetchone()[0]
    return f"{done} geprüft, {written} ASIN gesetzt, {reported} zu prüfen, {left} offen"


def _row(c, book_id: int):
    r = c.execute("SELECT a.*, b.abs_item_id, b.lang, b.title, b.asin AS cur FROM asin_check a JOIN book b ON b.id=a.book_id"
                  " WHERE a.book_id=?", (book_id,)).fetchone()
    if not r:
        raise LookupError("Zu diesem Buch gibt es kein Ergebnis des ASIN-Abgleichs")
    return r


def apply(book_id: int) -> str:
    """Vorgeschlagene Ausgabe übernehmen: ASIN setzen und die Angaben von Audible holen (Serie bleibt)."""
    c = db.conn()
    r = _row(c, book_id)
    if r["state"] != "report" or not r["best"]:
        raise ValueError("Für dieses Buch liegt kein Vorschlag vor")
    book = dict(c.execute("SELECT * FROM book WHERE id=?", (book_id,)).fetchone())
    from . import journal
    with abs_mod._client() as http:
        _write(http, c, book, r["best"], match=True, batch=journal.Batch("asin", f"Vorgeschlagene Ausgabe übernommen: {book['title']}"))
    c.execute("UPDATE asin_check SET state='applied', asin=?, applied_at=?, prev_asin=? WHERE book_id=?",
              (r["best"], _now(), book.get("asin"), book_id))
    return f"ASIN {r['best']} übernommen"


def dismiss(book_id: int) -> None:
    """Vorhandene ASIN behalten. Gemeldet wird erst wieder, wenn sich die ASIN ändert."""
    c = db.conn()
    _row(c, book_id)
    c.execute("UPDATE asin_check SET state='kept' WHERE book_id=?", (book_id,))


def undo(book_id: int) -> str:
    """Selbst gesetzte ASIN zurücknehmen. Die frühere ASIN (oder keine) kommt zurück; das Buch wird nicht mehr gesetzt."""
    c = db.conn()
    r = _row(c, book_id)
    if r["state"] != "set":
        raise ValueError("Nur selbst gesetzte ASINs lassen sich zurücknehmen")
    prev = r["prev_asin"] or ""
    with abs_mod._client() as http:
        http.patch(f"/api/items/{r['abs_item_id']}/media", json={"metadata": {"asin": prev}}).raise_for_status()
    c.execute("UPDATE book SET asin=? WHERE id=?", (prev or None, book_id))
    c.execute("UPDATE asin_check SET state='undone', asin=? WHERE book_id=?", (prev or None, book_id))
    return "ASIN zurückgenommen"


def stats() -> dict:
    """Kurzstand für die Kachel: geprüft, selbst gesetzt, zu prüfen."""
    c = db.conn()
    n = {r["state"]: r["n"] for r in c.execute("SELECT state, COUNT(*) n FROM asin_check GROUP BY state")}
    return {"checked": sum(n.values()), "set": n.get("set", 0), "report": n.get("report", 0),
            "total": c.execute("SELECT COUNT(*) FROM book WHERE owned=1 AND abs_item_id IS NOT NULL AND runtime_min > 0").fetchone()[0]}


def overview() -> dict:
    c = db.conn()
    counts = {r["state"]: r["n"] for r in c.execute("SELECT state, COUNT(*) n FROM asin_check GROUP BY state")}
    total = c.execute("SELECT COUNT(*) FROM book WHERE owned=1 AND abs_item_id IS NOT NULL AND runtime_min > 0").fetchone()[0]
    cols = ("SELECT a.*, b.title, b.author, b.lang, b.runtime_min, e.series_id FROM asin_check a JOIN book b ON b.id=a.book_id"
            " LEFT JOIN edition e ON e.id=b.edition_id")
    out = lambda rows: [{**dict(r), "best_why": json.loads(r["best_why"] or "[]"), "asin_why": json.loads(r["asin_why"] or "[]")} for r in rows]
    return {"enabled": db.stored("auto_asin") == "1", "total": total,
            "due": c.execute(f"SELECT COUNT(*) FROM ({due_sql()})").fetchone()[0], "counts": counts,
            "report": out(c.execute(cols + " WHERE a.state='report' ORDER BY a.asin IS NULL, b.title COLLATE NOCASE LIMIT 300")),
            "set": out(c.execute(cols + " WHERE a.state='set' ORDER BY a.applied_at DESC LIMIT 100"))}


# ---------- Probelauf ----------

def _search(lang: str, book: dict, wide: bool = False) -> list[dict]:
    """Katalogsuche nach Titel und Autor; wide: Stichwortsuche mit dem hinteren Titelteil (Audible stellt Reihennamen
    gern anders, etwa «Traitor: Star Wars Legends» statt «Star Wars: The New Jedi Order: Traitor»)."""
    author = abs_mod.primary_author(book.get("author"))
    author = author if author and author != "Unbekannt" else ""
    if wide:
        q = {"keywords": f"{book['title'].split(':')[-1].strip()} {author}".strip()}
    else:
        q = {"title": book["title"], **({"author": author} if author else {})}
    found = audible._get(lang, "/1.0/catalog/products", **q, num_results=10, response_groups=audible.GROUPS).get("products") or []
    if not found and not wide and author:
        found = audible._get(lang, "/1.0/catalog/products", title=book["title"], num_results=10,
                             response_groups=audible.GROUPS).get("products") or []
    return found


def other_edition(book: dict, minutes: int, text: str = "") -> dict | None:
    """Andere Audible-Ausgabe desselben Buches, zu der ein Download passt (Ankunftsprüfung): gleicher Titel und Autor,
    ungekürzt, Laufzeit auf 2 % genau, und nennt `text` (Ansage, Tags, Releasename) einen Sprecher, dann ihren.
    None ohne genau einen solchen Treffer oder ohne Antwort von Audible."""
    from . import variants
    try:
        found = _search(book["lang"], book)
    except httpx.HTTPError:
        return None
    me = {**book, "runtime_min": minutes, "narrator": None}
    words, named = variants._words(text), variants.named_narrators(text)
    hits = []
    for p in found:
        if not p.get("asin") or p["asin"] == book.get("asin") or p.get("format_type") == "abridged":
            continue
        pts, why = score(me, p)
        d = _dur(why)
        if pts <= -99 or "Titel anders" in why or d is None or d > 2:
            continue
        narrs = [n["name"] for n in p.get("narrators") or []]
        heard = any(variants.name_in(n, words) for n in narrs) or any(variants.similarity(h, n) >= 0.7 for h in named for n in narrs)
        if named and not heard:
            continue
        hits.append({"asin": p["asin"], "title": p.get("title"), "narrators": narrs, "minutes": p["runtime_length_min"],
                     "year": (p.get("release_date") or "")[:4], "publisher": p.get("publisher_name") or ""})
    # Dieselbe Aufnahme steht oft unter zwei Nummern (US- und internationale Ausgabe): das ist kein Zweifel
    same = {(tuple(sorted(variants.narr_key(n) for n in h["narrators"])), h["minutes"]) for h in hits}
    return hits[0] if len(same) == 1 else None


def _siblings(c, book: dict) -> list[str]:
    """Fehlende Bände derselben Fassung mit gleicher Bandnummer: Audible kennt sie über die Serie schon."""
    if book.get("edition_id") is None or book.get("seq") is None:
        return []
    return [r["asin"] for r in c.execute("SELECT asin FROM book WHERE edition_id=? AND owned=0 AND seq=? AND asin IS NOT NULL",
                                         (book["edition_id"], book["seq"])) if audible.ASIN_OK.match(r["asin"])]


def _own_chapters(http, item_id: str) -> list[float]:
    r = http.get(f"/api/items/{item_id}")
    if r.status_code != 200:
        return []
    return [float(ch["start"]) for ch in r.json()["media"].get("chapters") or []]


_audnex: dict[tuple, list[float]] = {}


def _their_chapters(asin: str, lang: str) -> list[float]:
    if (asin, lang) not in _audnex:
        try:
            time.sleep(0.2)
            data = chapters.fetch(asin, lang) or {}
        except httpx.HTTPError:
            data = {}
        _audnex[(asin, lang)] = [ch["startOffsetMs"] / 1000 for ch in data.get("chapters") or []]
    return _audnex[(asin, lang)]


def check(c, http, book: dict, blind: bool) -> dict:
    """Ein Buch prüfen. blind: die vorhandene ASIN nicht als Kandidat nutzen (Messung der Trefferquote)."""
    lang, cur = book["lang"], book.get("asin") if audible.ASIN_OK.match(book.get("asin") or "") else None
    cands = {p["asin"]: p for p in _search(lang, book) if p.get("asin")}
    extra = _siblings(c, book) + ([] if blind or not cur else [cur])
    if missing := [a for a in extra if a not in cands]:
        cands.update({p["asin"]: p for p in audible.products(lang, missing)})
    scored = sorted(((*score(book, p), a) for a, p in cands.items()), reverse=True)
    if not (scored and sure(scored[0], scored[1] if len(scored) > 1 else None)):
        cands.update({p["asin"]: p for p in _search(lang, book, wide=True) if p.get("asin") and p["asin"] not in cands})
        scored = sorted(((*score(book, p), a) for a, p in cands.items()), reverse=True)
    scored = [s for s in scored if s[0] > -99]
    own = _own_chapters(http, book["abs_item_id"]) if scored else []
    if len(own) >= 2:  # Audiocheck nur für die vorderen Kandidaten und die vorhandene ASIN
        top = {s[2] for s in scored[:2]} | ({cur} if cur in cands else set())
        scored = sorted(((*score(book, cands[a], chapter_match(own, _their_chapters(a, lang))), a) if a in top else s
                         for s in scored for a in [s[2]]), reverse=True)
    best = scored[0] if scored else None
    second = scored[1] if len(scored) > 1 else None
    cur_s = next((s for s in scored if s[2] == cur), None)
    row = {"id": book["id"], "lang": lang, "title": book["title"], "author": book.get("author"), "runtime_min": book.get("runtime_min"),
           "own_chapters": len(own), "asin": cur or book.get("asin") or "", "best": best[2] if best else "",
           "best_title": cands[best[2]].get("title") if best else "", "best_points": best[0] if best else "",
           "best_why": ", ".join(best[1]) if best else "", "second_points": second[0] if second else "",
           "asin_points": cur_s[0] if cur_s else "", "asin_why": ", ".join(cur_s[1]) if cur_s else "",
           "best_min": cands[best[2]].get("runtime_length_min") if best else None,
           "asin_min": cands[cur].get("runtime_length_min") if cur in cands else None,
           "best_reasons": best[1] if best else [], "asin_reasons": cur_s[1] if cur_s else []}
    ok = bool(best) and sure(best, second)
    if blind:
        row["verdict"] = ("kein Treffer" if not fits(best) else ("sicher" if ok else "Vorschlag")) + \
            ("" if not fits(best) else " = vorhandene" if best[2] == cur else " ≠ vorhandene")
    elif not cur:
        row["verdict"] = "kein Treffer" if not fits(best) else "sicher" if ok else "Vorschlag"
    elif best and best[2] == cur:
        row["verdict"] = "bestätigt" if fits(cur_s) else "vorhandene passt nicht, keine bessere"
    elif best and ok and best[0] - (cur_s[0] if cur_s else -99) >= MARGIN:
        row["verdict"] = "Widerspruch"
    elif fits(best) and not fits(cur_s):
        row["verdict"] = "vorhandene passt nicht, Vorschlag"
    else:
        row["verdict"] = "unklar" if cur_s else "vorhandene nicht im Store"
    return row


def probe(out: Path, sample: int = 300, seed: int = 1) -> dict:
    """Probelauf: Bücher ohne gültige ASIN, Bücher mit auffälliger Laufzeit und eine Stichprobe mit ASIN (blind)."""
    c = db.conn()
    base = "SELECT * FROM book WHERE owned=1 AND abs_item_id IS NOT NULL AND runtime_min > 0"
    rows = [dict(r) for r in c.execute(base)]
    valid = [r for r in rows if audible.ASIN_OK.match(r["asin"] or "")]
    missing = [r for r in rows if r not in valid]
    odd = [r for r in valid if (d := duration_diff(r["runtime_min"], r["audible_min"])) is not None and d > 0.05]
    rest = [r for r in valid if r not in odd]
    picked = random.Random(seed).sample(rest, min(sample, len(rest)))
    jobs = [("ohne ASIN", r, False) for r in missing] + [("Laufzeit auffällig", r, False) for r in odd] + \
           [("Stichprobe blind", r, True) for r in picked] + [("Stichprobe offen", r, False) for r in picked]
    out.mkdir(parents=True, exist_ok=True)
    done = []
    with abs_mod._client() as http, open(out / "probelauf.csv", "w", newline="") as f:
        w = None
        for i, (group, book, blind) in enumerate(jobs, 1):
            try:
                row = {"group": group, **check(c, http, book, blind)}
            except Exception as exc:  # noqa: BLE001 - ein Buch darf den Lauf nicht beenden
                row = {"group": group, "id": book["id"], "title": book["title"], "verdict": f"Fehler: {exc}"[:200]}
            if w is None:
                w = csv.DictWriter(f, fieldnames=["group", *check_fields()], extrasaction="ignore")
                w.writeheader()
            w.writerow(row)
            f.flush()
            done.append(row)
            print(f"{i}/{len(jobs)} {group}: {row['verdict']} · {book['title']}", file=sys.stderr, flush=True)
    return summary(done)


def check_fields() -> list[str]:
    return ["id", "lang", "title", "author", "runtime_min", "own_chapters", "asin", "verdict", "best", "best_title",
            "best_points", "best_why", "second_points", "asin_points", "asin_why"]


def summary(rows: list[dict]) -> dict:
    out: dict[str, dict[str, int]] = {}
    for r in rows:
        g = out.setdefault(r["group"], {})
        g[r["verdict"]] = g.get(r["verdict"], 0) + 1
    return out


if __name__ == "__main__":
    import json
    config.reload(db.conn())
    if len(sys.argv) > 3:
        config.ABS_URL = sys.argv[3]  # Lauf ausserhalb des Containers
    res = probe(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 300)
    print(json.dumps(res, ensure_ascii=False, indent=1))
