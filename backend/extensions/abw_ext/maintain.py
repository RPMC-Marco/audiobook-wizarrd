"""Module 4 preview. No metadata, chapter, or file writes. Future modes stay unimplemented."""
from __future__ import annotations

from . import match, store

MODES = ("preview", "confirm", "auto")
ACTIVE_MODE = "preview"


def _book_row(book_id: int) -> dict:
    from abw import db
    row = db.conn().execute("SELECT * FROM book WHERE id=?", (book_id,)).fetchone()
    if not row:
        raise LookupError("book not found")
    return dict(row)


def _guard_visible(user: dict, book_id: int) -> dict:
    return store.book_by_id(user["id"], book_id)


def _queue_rows(args: dict, user: dict) -> list[dict]:
    from datetime import date, timedelta
    from abw import db
    days = int(args.get("recent_days") or 14)
    since = (date.today() - timedelta(days=max(days, 0))).isoformat()
    rows = []
    for b in store.visible_books(user["id"]):
        if not b["owned"]:
            continue
        reasons = []
        asin = b.get("asin") or ""
        if len(asin) != 10:
            reasons.append("missing_asin")
        runtime, audible = b.get("runtime_min"), b.get("audible_min")
        if runtime and audible and abs(runtime - audible) / audible > 0.05:
            reasons.append("runtime_disagrees")
        if (b.get("num_chapters") or 0) <= 1 and (runtime or 0) > 60:
            reasons.append("chapters_missing")
        if (b.get("added_at") or "")[:10] >= since:
            reasons.append("recent")
        check = db.conn().execute("SELECT state FROM asin_check WHERE book_id=?", (b["id"],)).fetchone()
        if check and check["state"] in ("report", "unclear", "nomatch"):
            reasons.append("asin_check")
        if reasons:
            rows.append({"book_id": b["id"], "title": b["title"], "series": b["series"], "asin": asin or None,
                         "added_at": b.get("added_at"), "reasons": reasons})
    return rows


def maintain_queue(args: dict, user: dict) -> dict:
    rows = _queue_rows(args, user)
    return {"mode": ACTIVE_MODE, "apply": False, "count": len(rows), "books": rows[:100]}


def maintain_report(args: dict, user: dict) -> dict:
    rows = _queue_rows(args, user)
    groups: dict[str, int] = {}
    for b in rows:
        for reason in b["reasons"]:
            groups[reason] = groups.get(reason, 0) + 1
    return {"mode": ACTIVE_MODE, "apply": False, "counts": groups, "truncated": len(rows) > 50, "books": rows[:50]}


def series_audit(args: dict, user: dict) -> dict:
    try:
        sid = int(args["series_id"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("series_id is required") from None
    graph = store.series_graph(user["id"])
    s = graph.get(sid)
    if not s:
        raise LookupError("series not found")
    issues = []
    for e in s["editions"]:
        seqs = []
        narrators = set()
        for b in e["_books"]:
            if not b["asin"] or len(b["asin"]) != 10:
                issues.append({"book_id": b["id"], "issue": "missing_asin", "title": b["title"]})
            if (b["num_chapters"] or 0) <= 1 and (b["runtime_min"] or 0) > 60 and b["owned"]:
                issues.append({"book_id": b["id"], "issue": "chapters_missing", "title": b["title"]})
            if b["seq"] is not None:
                seqs.append(b["seq"])
                if b["seq"] != int(b["seq"]):
                    issues.append({"book_id": b["id"], "issue": "fractional_sequence", "sequence": b["sequence"]})
            elif b["sequence"] and "-" in str(b["sequence"]):
                issues.append({"book_id": b["id"], "issue": "omnibus", "sequence": b["sequence"]})
            if b["narrator"]:
                narrators.add(b["narrator"])
        integers = sorted({int(n) for n in seqs if n == int(n)})
        if integers:
            for n in range(integers[0], integers[-1]):
                if n not in integers:
                    issues.append({"issue": "sequence_gap", "sequence": n, "edition": e["name"]})
        if len(narrators) > 1:
            issues.append({"issue": "narrator_disagreement", "edition": e["name"], "narrators": sorted(narrators)})
    return {"mode": ACTIVE_MODE, "apply": False, "series_id": sid, "name": s["name"], "issues": issues}


def maintain_preview(args: dict, user: dict) -> dict:
    book = _guard_visible(user, int(args["book_id"]))
    found = match.catalogue(book)
    ranked = match.rank(book, found)
    chosen = match.proposal(book, ranked)
    return {
        "mode": ACTIVE_MODE, "apply": False, "future_modes": list(MODES),
        "book_id": book["id"], "original_asin": book.get("asin"),
        "candidates": ranked[:12], "proposal": chosen,
        "changes": match.changes(book, chosen.get("candidate")),
    }


def chapter_plan(file_s: float | None, own: list[dict], theirs: list[dict], region: str, runtime_s: float | None = None) -> dict:
    from abw import asinmatch
    if region != "ca":
        return {"mode": "reject", "region": region, "apply": False, "reason": "chapter lookup for this library must use region ca"}
    if not file_s or file_s <= 0:
        return {"mode": "reject", "region": region, "apply": False, "reason": "file duration is missing"}
    if len(theirs) < 2:
        return {"mode": "reject", "region": region, "apply": False, "reason": "catalogue chapters are missing or malformed"}
    try:
        starts = [float(c["start"]) for c in theirs]
        own_starts = [float(c["start"]) for c in own] if own else []
    except (KeyError, TypeError, ValueError):
        return {"mode": "reject", "region": region, "apply": False, "reason": "chapter timestamps are malformed"}
    want = float(runtime_s if runtime_s is not None else starts[-1])
    if abs(file_s - want) > 60:
        return {"mode": "reject", "region": region, "apply": False, "reason": "duration does not match this recording",
                "file_s": file_s, "runtime_s": want}
    overlap = asinmatch.chapter_match(own_starts, starts) if len(own_starts) >= 2 else None
    if overlap is not None and overlap >= 0.8:
        paired = []
        for i, ch in enumerate(own):
            title = theirs[i]["title"] if i < len(theirs) else ch.get("title")
            paired.append({"title": title, "start": ch["start"], "end": ch.get("end"), "kept_timestamps": True})
        if len(own) != len(theirs):
            return {"mode": "reject", "region": region, "apply": False, "reason": "chapter counts differ; timestamps were not rewritten",
                    "overlap": overlap}
        return {"mode": "titles", "region": region, "apply": False, "overlap": overlap, "chapters": paired,
                "reason": "timestamps already align; titles can be replaced later"}
    if len(own_starts) >= 2:
        return {"mode": "reject", "region": region, "apply": False, "reason": "existing timestamps do not map onto this recording",
                "overlap": overlap}
    proposed = []
    for i, ch in enumerate(theirs):
        start = starts[i]
        end = starts[i + 1] if i + 1 < len(starts) else file_s
        if start >= file_s:
            break
        if not ch.get("title"):
            return {"mode": "reject", "region": region, "apply": False, "reason": "a catalogue chapter has no title"}
        proposed.append({"title": ch["title"], "start": round(start, 3), "end": round(min(end, file_s), 3)})
    return {"mode": "full", "region": region, "apply": False, "chapters": proposed,
            "reason": "file has no chapter list; a full list can be proposed"}


def fetch_chapters(asin: str, region: str) -> dict:
    import httpx
    if region != "ca":
        raise ValueError("region must be ca")
    r = httpx.get(f"https://api.audnex.us/books/{asin}/chapters", params={"region": region}, timeout=30)
    if r.status_code != 200:
        return {}
    return r.json()


def chapter_preview(args: dict, user: dict) -> dict:
    book = _guard_visible(user, int(args["book_id"]))
    region = "ca"
    asin = args.get("asin") or book.get("asin")
    if args.get("audible_chapters") is not None:
        payload = {"chapters": args["audible_chapters"], "runtimeLengthMs": args.get("runtime_ms")}
    else:
        if not asin:
            raise ValueError("asin is required to look up chapters")
        payload = fetch_chapters(str(asin), region)
    theirs = []
    for ch in payload.get("chapters") or []:
        start = ch.get("start", None)
        if start is None and ch.get("startOffsetMs") is not None:
            start = ch["startOffsetMs"] / 1000
        theirs.append({"title": ch.get("title"), "start": start})
    runtime_s = None
    if payload.get("runtimeLengthMs"):
        runtime_s = payload["runtimeLengthMs"] / 1000
    file_s = args.get("file_s")
    if file_s is None and book.get("runtime_min"):
        file_s = float(book["runtime_min"]) * 60
    own = args.get("file_chapters") or []
    plan = chapter_plan(file_s, own, theirs, region, runtime_s)
    return {"mode": ACTIVE_MODE, "apply": False, "book_id": book["id"], "asin": asin, "original_asin": book.get("asin"), **plan}


def register(register_tool) -> None:
    register_tool("maintain_queue", {"description": "Vorhandene Bücher ohne Kennung, mit abweichender Laufzeit, ohne Kapitel oder kürzlich hinzugefügt. Nur Vorschau.",
                                    "schema": {"type": "object", "properties": {"recent_days": {"type": "integer"}}}}, maintain_queue)
    register_tool("maintain_report", {"description": "Sammelbericht der Warteschlange. Sucht nicht im Katalog und schreibt nicht.",
                                     "schema": {"type": "object", "properties": {"recent_days": {"type": "integer"}}}}, maintain_report)
    register_tool("series_audit", {"description": "Bandnummern, fehlende Kennungen, unterschiedliche Sprecher und Sammelbände. Nur Vorschau.",
                                  "schema": {"type": "object", "properties": {"series_id": {"type": "integer"}}, "required": ["series_id"]}}, series_audit)
    register_tool("maintain_preview", {"description": "Katalogtreffer für ein Buch, nach Rang. Kanada wird bevorzugt. Eine andere kanadische Aufnahme wird nicht vorgeschlagen. Nur Vorschau.",
                                      "schema": {"type": "object", "properties": {"book_id": {"type": "integer"}}, "required": ["book_id"]}}, maintain_preview)
    register_tool("chapter_preview", {"description": "Kapitel für die Region ca gegen die Laufzeit der Datei prüfen. Passende Zeitmarken bleiben. Nur Vorschau.",
                                     "schema": {"type": "object", "properties": {"book_id": {"type": "integer"}, "asin": {"type": "string"},
                                                                                "file_s": {"type": "number"}, "file_chapters": {"type": "array"},
                                                                                "audible_chapters": {"type": "array"}, "runtime_ms": {"type": "number"}},
                                                "required": ["book_id"]}}, chapter_preview)
