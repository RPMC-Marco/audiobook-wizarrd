"""Vorschläge für eine einzelne Wiedergabeliste, etwa eine zum Einschlafen oder für gemeinsames Hören.

«Für dich» (foryou.py) nimmt alles, was jemand gehört hat, ausser über solche Listen. Hier zählt nur, was auf der Liste steht oder von ihr gehört
wurde (Tabelle playlist_heard). Weil das oft nur ein, zwei Serien sind, kommen die Vorschläge aus drei Quellen:
- «Hörer mochten auch» zu diesen Serien, ohne andere Ausgaben derselben Geschichte,
- dasselbe zu den besten Treffern daraus, solange die erste Runde zu wenig bringt,
- eigene, noch nicht gehörte Serien in der Sprache der Liste, nach Genre, Unterart, Autor und Sprecher.
Die Standardliste behält die Vorschläge aus «Für dich»."""
import re
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from . import abs as abs_mod
from . import audible, db, foryou, lists, tags, toread

SOURCES = 12  # so viele Serien der Liste fragt ABW höchstens ab
ENOUGH = 20  # so viele verschiedene Treffer genügen, sonst folgt die zweite Runde
SECOND, SECOND_FACTOR = 8, 0.35  # so viele Treffer kommen in die zweite Runde, so viel zählt sie
SHOW = 6  # Vorschläge je Block
PER_AUTHOR = 2
OWN_MIN = 1.2  # so gut muss ein eigenes Buch passen, das bei Audible nicht als ähnlich gilt

_done: dict[tuple, tuple] = {}  # (Benutzer, Liste) -> (Stand, Ergebnis)
_lock = threading.Lock()


def scope(user_id: int, list_id: int) -> tuple[set[int], set[int]]:
    """Serien (Fassungen) und Einzelbücher einer Liste: was darauf steht und was von ihr gehört wurde."""
    c = db.conn()
    eds = {r[0] for r in c.execute("SELECT ref_id FROM playlist_item WHERE list_id=? AND user_id=? AND kind='edition'", (list_id, user_id))}
    books = {r[0] for r in c.execute("SELECT ref_id FROM playlist_item WHERE list_id=? AND user_id=? AND kind='book'", (list_id, user_id))}
    for r in c.execute("SELECT b.id, b.edition_id FROM playlist_heard h JOIN book b ON b.id=h.book_id WHERE h.list_id=? AND h.user_id=?", (list_id, user_id)):
        (eds if r["edition_id"] else books).add(r["edition_id"] or r["id"])
    return eds, books


def sources(user_id: int, list_id: int) -> list[dict]:
    """Die Serien der Liste mit Gewicht: gehörte wie bei «Für dich», noch nicht gehörte zählen einfach."""
    eds, books = scope(user_id, list_id)
    c, out, seen = db.conn(), [], set()
    for g in foryou._groups(user_id, everything=True):
        ref = ("e", g["edition_id"]) if g["edition_id"] else ("b", next((r["id"] for r in c.execute(
            "SELECT id FROM book WHERE asin=? AND edition_id IS NULL", (g["books"][0]["asin"],)) if r["id"] in books), None)) if g["books"] else None
        if not ref or ref[1] not in (eds if ref[0] == "e" else books):
            continue
        seen.add(ref)
        if g["books"] and not g["disliked"]:
            out.append({**g, "weight": max(1.0, g["weight"]), "books": g["books"][:foryou.PER_SERIES]})
    for kind, refs in (("e", eds), ("b", books)):
        for ref in refs:
            if (kind, ref) in seen:
                continue
            rows = c.execute("SELECT b.asin, b.lang, b.title, b.author, b.narrator, e.name series FROM book b LEFT JOIN edition e ON e.id=b.edition_id"
                             f" WHERE {'b.edition_id' if kind == 'e' else 'b.id'}=? ORDER BY b.owned DESC, b.seq IS NULL, b.seq", (ref,)).fetchall()
            ok = [r for r in rows if r["asin"] and audible.ASIN_OK.match(r["asin"])]
            if ok:
                out.append({"name": ok[0]["series"] or ok[0]["title"], "edition_id": ref if kind == "e" else None, "weight": 1.0, "complete": False,
                            "books": [{"asin": r["asin"], "lang": r["lang"]} for r in ok[:foryou.PER_SERIES]],
                            "authors": {db.norm(abs_mod.primary_author(ok[0]["author"]))} if ok[0]["author"] else set(),
                            "narrators": foryou._names(ok[0]["narrator"])})
    return sorted(out, key=lambda s: -s["weight"])[:SOURCES]


def _story(name: str | None) -> str:
    """Kern eines Seriennamens, damit andere Ausgaben und Beiwerk derselben Geschichte erkannt werden."""
    return db.norm(re.split(r"\s[-–—|]\s|[:(\[]", name or "")[0])


def _similar(books: list[dict]) -> list[list[dict]]:
    def one(b: dict) -> list[dict]:
        try:
            return audible.similar(b["lang"], b["asin"])
        except Exception:
            return []  # ein einzelner Fehler soll die Liste nicht verhindern
    if not books:
        return []
    with ThreadPoolExecutor(6) as ex:
        return list(ex.map(one, books))


def _own(user_id: int, skip: set[int], langs: set[str]) -> list[dict]:
    """Eigene Serien und Einzelbücher, von denen noch nichts gehört ist: jeweils der erste Band, wenn er da ist."""
    from . import api
    ctx, c, out = toread._ctx(user_id), db.conn(), []
    ids = {}
    for eid, (_, e) in ctx.eds.items():
        if eid in skip or e["lang"] not in langs or any(p[0] or p[1] for b in e["_books"] if (p := ctx.prog.get(b["id"]))):
            continue
        nxt = toread.next_of(e)
        if nxt and nxt[1] == "owned":
            ids[nxt[0]["id"]] = e
    marks = ",".join("?" * len(ids))
    rows = c.execute(f"SELECT b.*, e.name series, e.audible_asin FROM book b JOIN edition e ON e.id=b.edition_id WHERE b.id IN ({marks})", tuple(ids)).fetchall() if ids else []
    rows += c.execute("SELECT b.*, NULL series, NULL audible_asin FROM book b WHERE b.edition_id IS NULL AND b.owned=1 AND NOT EXISTS"
                      " (SELECT 1 FROM user_progress p WHERE p.book_id=b.id AND p.user_id=? AND (p.finished=1 OR p.progress>0))", (user_id,)).fetchall()
    for r in rows:
        if r["asin"] and audible.ASIN_OK.match(r["asin"]) and r["lang"] in langs and r["id"] not in ctx.hidden:
            out.append({"asin": r["asin"], "lang": r["lang"], "title": r["title"], "author": r["author"], "narrator": r["narrator"], "series": r["series"],
                        "sequence": r["sequence"], "series_asin": r["audible_asin"], "cover_url": api.cover_of(r), "rating": r["audible_rating"],
                        "ratings": r["audible_ratings"], "genres": [], "runtime_min": r["runtime_min"]})
    for lang in langs:
        mine = [i for i in out if i["lang"] == lang]
        try:
            found = tags.fetch(lang, [i["asin"] for i in mine])
        except Exception:
            continue
        for i in mine:
            lads = (found.get(i["asin"]) or {}).get("ladders") or []
            i["genres"] = audible.genres_of({"category_ladders": [{"root": "Genres", "ladder": [{"name": n} for n in lad]} for lad in lads]})
    return out


def _state(user_id: int, list_id: int) -> tuple:
    c = db.conn()
    one = lambda q, *a: tuple(c.execute(q, a).fetchone())
    return (datetime.now(timezone.utc).date(), *map(frozenset, scope(user_id, list_id)), frozenset(toread.keys(user_id)),
            one("SELECT COUNT(*) FROM playlist_dismiss WHERE list_id=?", list_id),
            one("SELECT COUNT(*), COALESCE(SUM(finished), 0) FROM user_progress WHERE user_id=?", user_id),
            one("SELECT COUNT(*), COALESCE(SUM(owned), 0) FROM book"))


def suggestions(user_id: int, list_id: int) -> dict:
    """{"based_on": Serien der Liste, "own": schon in der Bibliothek, "new": neu zu entdecken}. Der letzte Stand gilt, bis
    sich an Liste, Gehörtem oder Bestand etwas ändert, höchstens einen Tag."""
    lists.get(user_id, list_id)
    state = _state(user_id, list_id)
    with _lock:
        hit = _done.get((user_id, list_id))
    if hit and hit[0] == state:
        return hit[1]
    out = _build(user_id, list_id)
    if out["own"] or out["new"]:
        with _lock:
            if len(_done) > 100:
                _done.clear()
            _done[(user_id, list_id)] = (state, out)
    return out


def _build(user_id: int, list_id: int) -> dict:
    from . import api, voices
    c, srcs = db.conn(), sources(user_id, list_id)
    if not srcs:
        return {"based_on": [], "own": [], "new": []}
    langs = {b["lang"] for s in srcs for b in s["books"]}
    stories = {x for s in srcs if (x := _story(s["name"]))}
    gone = {r[0] for r in c.execute("SELECT asin FROM playlist_dismiss WHERE list_id=?", (list_id,))} | set(toread.asins(user_id))
    heard_series = {r[0] for r in c.execute("SELECT DISTINCT e.audible_asin FROM user_progress p JOIN book b ON b.id=p.book_id JOIN edition e ON e.id=b.edition_id"
                                            " WHERE p.user_id=? AND (p.finished=1 OR p.progress>0.01) AND e.audible_asin IS NOT NULL", (user_id,))}
    groups: dict[str, dict] = {}

    def same(i: dict) -> bool:
        if {_story(i.get("series")), _story(i.get("title"))} & stories:
            return True
        text = db.norm(f"{i.get('series') or ''} {i.get('title') or ''}")
        return any(len(s) >= 8 and s in text for s in stories)  # kurze Namen steckten sonst zufällig in anderen

    def take(sims: list[dict], name: str, weight: float) -> None:
        for rank, it in enumerate(sims):
            if same(it) or it["lang"] not in langs:
                continue
            g = groups.setdefault(it["series_asin"] or it["asin"], {"item": it, "by": {}})
            g["by"][name] = max(g["by"].get(name, 0), weight * (1 - rank / 60))
            seq, cur = db.parse_seq(it["sequence"]), db.parse_seq(g["item"]["sequence"])
            if seq is not None and (cur is None or seq < cur):
                g["item"] = it

    first = [(s, b) for s in srcs for b in s["books"]]
    for (s, _), sims in zip(first, _similar([b for _, b in first])):
        take(sims, s["name"], s["weight"])
    if len(groups) < ENOUGH:
        best = sorted(groups.values(), key=lambda g: -sum(g["by"].values()))[:SECOND]
        near = [(max(g["by"], key=g["by"].get), sum(g["by"].values()), g["item"]) for g in best]
        for (name, w, _), sims in zip(near, _similar([i for _, _, i in near])):
            take(sims, name, w * SECOND_FACTOR)
    prof = foryou.profile_of(srcs)
    tprof = foryou.tag_profile(srcs)
    authors, narrators = foryou.known_people(srcs, voices.ratings_of(user_id))
    near_by = {k: g["by"] for k, g in groups.items()}
    near_by |= {(foryou._head(g["item"]["title"]), db.norm(abs_mod.primary_author(g["item"]["author"] or ""))): g["by"] for g in groups.values()}
    own = [i for i in _own(user_id, scope(user_id, list_id)[0], langs) if not same(i)]
    pool = [{**i, "own": True, "by": near_by.get(i["series_asin"]) or near_by.get(i["asin"])
             or near_by.get((foryou._head(i["title"]), db.norm(abs_mod.primary_author(i["author"] or "")))) or {}} for i in own]
    pool += [{**g["item"], "own": False, "by": g["by"]} for g in groups.values()]
    for i in pool:
        f, _ = foryou.fit(i, prof)
        bonus, i["author_known"], i["voices"] = foryou.people_bonus(i, authors, narrators)
        i["match"] = f + bonus
        i["score"] = min(3.0, sum(i["by"].values())) + f + bonus + foryou.rating_bonus(i.get("rating"), i.get("ratings"))
    foryou.add_tags(pool, tprof)
    known = {r[0] for r in c.execute("SELECT audible_asin FROM edition WHERE audible_asin IS NOT NULL")}
    have = {r[0] for r in c.execute("SELECT asin FROM book WHERE owned=1 AND asin IS NOT NULL")}
    owned_titles = {(foryou._head(r["title"]), db.norm(abs_mod.primary_author(r["author"])))
                    for r in c.execute("SELECT title, author FROM book WHERE owned=1 AND title IS NOT NULL AND author IS NOT NULL")}
    pool = api._annotate(pool, user_id)
    pool.sort(key=lambda i: (-i["score"], -(i.get("ratings") or 0)))

    def pick(own: bool) -> list[dict]:
        out, per = [], Counter()
        for i in pool:
            a = db.norm(abs_mod.primary_author(i.get("author") or ""))
            if i["own"] != own or i["heard"] or i.get("series_asin") in heard_series or {i["asin"], i.get("series_asin")} & gone or per[a] >= PER_AUTHOR:
                continue
            if own and not i["by"] and i["match"] + i.get("tag_bonus", 0) < OWN_MIN:
                continue
            if not own and (i["asin"] in have or i.get("series_asin") in known or (foryou._head(i["title"]), a) in owned_titles):
                continue
            per[a] += 1
            out.append(i)
            if len(out) >= SHOW:
                break
        return out

    mine, new = pick(True), pick(False)
    foryou.fill_series_info(mine + new)
    return {"based_on": [s["name"] for s in srcs],
            **{k: [toread.pick_out({**i, "because": sorted(i["by"], key=lambda n: -i["by"][n])[:2]}) for i in v] for k, v in (("own", mine), ("new", new))}}


def dismiss(user_id: int, list_id: int, item: dict) -> None:
    """«Nicht auf die Liste» gilt nur für diese Liste."""
    lists.get(user_id, list_id)
    for a in {item.get("asin"), item.get("series_asin")} - {None, ""}:
        db.conn().execute("INSERT OR IGNORE INTO playlist_dismiss(list_id, user_id, asin, created) VALUES(?,?,?,?)", (list_id, user_id, a, lists._now()))
