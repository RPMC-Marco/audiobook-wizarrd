"""Module 2: read-only listening intelligence. Labels are probabilistic and are not written back."""
from __future__ import annotations

from datetime import datetime, timezone

from . import store

NOTE = "These labels are probabilistic. They do not change listening progress. Catalogue coverage is not a statement that the story has ended."


def _days(stamp: str | None) -> float:
    if not stamp:
        return 10**6
    try:
        then = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return 10**6
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - then).total_seconds() / 86400


def _num(args: dict, key: str, default: float) -> float:
    if args.get(key) is None:
        return default
    try:
        return float(args[key])
    except (TypeError, ValueError):
        raise ValueError(f"{key} must be a number") from None


def _books(user_id: int) -> list[dict]:
    updated = {r["book_id"]: r for r in store.progress_rows(user_id)}
    out = []
    for b in store.visible_books(user_id):
        row = updated.get(b["id"])
        b = dict(b)
        b["updated"] = row["updated"] if row else None
        if row:
            b["progress"] = row["progress"]
            b["finished"] = bool(row["finished"])
        out.append(b)
    return out


def _by_series(books: list[dict]) -> dict[int, list[dict]]:
    groups: dict[int, list[dict]] = {}
    for b in books:
        groups.setdefault(b["series_id"], []).append(b)
    return groups


def _stalled_books(books: list[dict], stalled_days: float, abandoned_percent: float) -> tuple[list[dict], list[dict]]:
    barely, paused = [], []
    threshold = abandoned_percent / 100
    for b in books:
        if not b["owned"] or b["finished"]:
            continue
        progress = b["progress"] or 0
        if progress <= 0 or _days(b["updated"]) < stalled_days:
            continue
        item = {"book_id": b["id"], "title": b["title"], "series": b["series"], "series_id": b["series_id"],
                "progress": progress, "nearly_finished": progress >= 0.9, "updated": b["updated"]}
        if progress <= threshold:
            barely.append(item)
        else:
            paused.append(item)
    return barely, paused


def taste(args: dict, user: dict) -> dict:
    top_n = int(_num(args, "top_n", 15))
    books = _books(user["id"])
    finished = [b for b in books if b["finished"] and b["owned"]]

    def rank(key: str) -> list[dict]:
        acc: dict[str, dict] = {}
        for b in finished:
            name = (b.get(key) or "").strip()
            if not name or name == "Unbekannt":
                continue
            row = acc.setdefault(name, {"name": name, "finished": 0, "hours": 0.0})
            row["finished"] += 1
            row["hours"] = round(row["hours"] + (b["runtime_min"] or 0) / 60, 1)
        rows = sorted(acc.values(), key=lambda r: (-r["finished"], -r["hours"], r["name"]))
        return rows[:top_n]

    series_acc: dict[str, dict] = {}
    for b in finished:
        row = series_acc.setdefault(b["series"], {"name": b["series"], "series_id": b["series_id"], "finished": 0, "hours": 0.0})
        row["finished"] += 1
        row["hours"] = round(row["hours"] + (b["runtime_min"] or 0) / 60, 1)
    genres, tags = _catalogue_slices(user["id"], top_n) if args.get("include_catalogue") else ([], [])
    barely, paused = _stalled_books(books, _num(args, "stalled_days", 60), _num(args, "abandoned_percent", 5))
    current = [_brief_progress(b) for b in books if b["owned"] and not b["finished"] and (b["progress"] or 0) > 0][:20]
    return {
        "labels": "probabilistic", "note": NOTE, "authors": rank("author"), "narrators": rank("narrator"),
        "series": sorted(series_acc.values(), key=lambda r: (-r["finished"], -r["hours"]))[:top_n],
        "genres": genres, "audible_tags": tags, "in_progress": current,
        "stalled_barely_started": barely[:20], "stalled_paused": paused[:20],
    }


def _catalogue_slices(user_id: int, top_n: int) -> tuple[list[dict], list[dict]]:
    """Optional shop genre and tag shares. Empty when the catalogue cannot be reached. Does not record wanted titles."""
    try:
        from abw import foryou
        srcs = foryou.sources(user_id)
        genres = foryou.profile(user_id)
        tags = foryou.tag_profile(srcs) if srcs else {}
    except Exception:
        return [], []
    g = [{"name": k, "share": round(v, 2)} for k, v in sorted(genres.items(), key=lambda kv: -kv[1])[:top_n]]
    t = [{"name": k, "share": round(v, 2)} for k, v in sorted(tags.items(), key=lambda kv: -kv[1])[:top_n]]
    return g, t


def _brief_progress(b: dict) -> dict:
    return {"book_id": b["id"], "title": b["title"], "series": b["series"], "progress": b["progress"],
            "nearly_finished": (b["progress"] or 0) >= 0.9}


def _series_rows(user_id: int) -> list[dict]:
    books = _books(user_id)
    graph = store.series_graph(user_id)
    rows = []
    for sid, group in _by_series(books).items():
        s = graph[sid]
        owned = [b for b in group if b["owned"]]
        finished = [b for b in owned if b["finished"]]
        unheard = [b for b in owned if not b["finished"] and not (b["progress"] or 0)]
        partial = [b for b in owned if not b["finished"] and (b["progress"] or 0)]
        rows.append({
            "series_id": sid, "name": s["name"], "author": s.get("author"),
            "finished": len(finished), "unheard_owned": len(unheard), "partial": len(partial),
            "missing": s["missing"], "upcoming": sum(e["upcoming"] for e in s["editions"]),
            "audible_asin": next((e["audible_asin"] for e in s["editions"] if e["owned"]), s["editions"][0]["audible_asin"]),
            "nearly_finished": [b["title"] for b in owned if not b["finished"] and (b["progress"] or 0) >= 0.9],
        })
    return rows


def series_gaps(args: dict, user: dict) -> dict:
    rows = [r for r in _series_rows(user["id"]) if r["finished"] and r["missing"]]
    rows.sort(key=lambda r: (0 if r["unheard_owned"] == 0 else 1, -r["finished"], r["name"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
        r["shelf_empty"] = r["unheard_owned"] == 0
    return {"labels": "probabilistic", "note": NOTE, "series": rows[:50]}


def binge_ready(args: dict, user: dict) -> dict:
    need = int(_num(args, "binge_unheard", 4))
    rows = []
    for r in _series_rows(user["id"]):
        owned_unfinished = r["unheard_owned"] + r["partial"]
        if r["finished"] and owned_unfinished >= need:
            rows.append({**r, "unfinished_owned": owned_unfinished,
                         "note": "includes a book already at 90 percent or more" if r["nearly_finished"] else None})
    rows.sort(key=lambda r: -r["unfinished_owned"])
    return {"labels": "probabilistic", "minimum_unfinished": need, "series": rows[:30]}


def stalled_report(args: dict, user: dict) -> dict:
    days = _num(args, "stalled_days", 60)
    abandoned = _num(args, "abandoned_percent", 5)
    books = _books(user["id"])
    barely, paused = _stalled_books(books, days, abandoned)
    waiting = []
    for r in _series_rows(user["id"]):
        owned = r["finished"] + r["unheard_owned"] + r["partial"]
        if owned and r["finished"] == owned and (r["missing"] or r["upcoming"]):
            waiting.append({"series_id": r["series_id"], "name": r["name"], "missing": r["missing"], "upcoming": r["upcoming"]})
    return {"labels": "probabilistic", "note": NOTE, "stalled_days": days, "abandoned_percent": abandoned,
            "barely_started": barely, "paused": paused, "waiting": waiting}


def start_next(args: dict, user: dict) -> dict:
    top_n = int(_num(args, "top_n", 15))
    profile = taste({"top_n": top_n, "stalled_days": 10**6}, user)
    authors = {a["name"].casefold() for a in profile["authors"]}
    unstarted = []
    for r in _series_rows(user["id"]):
        if r["finished"] or r["partial"] or r["unheard_owned"] == 0:
            continue
        if (r["author"] or "").casefold() not in authors:
            continue
        unstarted.append(r)
    unstarted.sort(key=lambda r: (0 if r["missing"] == 0 and r["upcoming"] == 0 else 1, r["name"]))
    return {"labels": "probabilistic", "note": NOTE, "suggestion": unstarted[0] if unstarted else None, "unstarted": unstarted[:top_n]}


def catalogue_status(args: dict, user: dict) -> dict:
    try:
        sid = int(args["series_id"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("series_id is required") from None
    graph = store.series_graph(user["id"])
    s = graph.get(sid)
    if not s:
        raise LookupError("series not found")
    edition = max(s["editions"], key=lambda e: e["owned"])
    if not edition["audible_asin"]:
        status = "unmatched"
    elif edition["missing"]:
        status = "gap"
    elif edition["upcoming"]:
        status = "upcoming"
    else:
        status = "caught_up"
    return {"series_id": sid, "name": s["name"], "catalogue_status": status, "audible_asin": edition["audible_asin"],
            "missing": edition["missing"], "upcoming": edition["upcoming"],
            "note": "Catalogue coverage only. This does not say the story is finished."}


def register(register_tool) -> None:
    common = {"stalled_days": {"type": "number"}, "abandoned_percent": {"type": "number"},
              "binge_unheard": {"type": "number"}, "top_n": {"type": "integer"}}

    def spec(text: str, extra: dict | None = None, required: list | None = None) -> dict:
        schema: dict = {"type": "object", "properties": {**common, **(extra or {})}}
        if required:
            schema["required"] = required
        return {"description": text, "schema": schema}

    register_tool("taste", spec("Geschmack aus fertig gehörten Büchern: Autoren, Sprecher und Serien. Mit include_catalogue auch Schlagwörter. Nur eine Schätzung."), taste)
    register_tool("series_gaps", spec("Angefangene Serien mit einem erschienenen Fehlband. Ohne ungehörten Bestand zuerst."), series_gaps)
    register_tool("binge_ready", spec("Angefangene Serien mit mehreren vorhandenen, noch nicht gehörten Bänden."), binge_ready)
    register_tool("stalled_report", spec("Kaum begonnen, pausiert (auch bei 90 bis 99 Prozent) oder Serien, die auf einen Band warten."), stalled_report)
    register_tool("start_next", spec("Noch nicht begonnene Serien im Bestand von einem Autor, der schon im Geschmack vorkommt."), start_next)
    register_tool("catalogue_status", spec("Katalogstand einer Serie: unmatched, caught_up, gap oder upcoming.",
                                          {"series_id": {"type": "integer"}}, ["series_id"]), catalogue_status)
