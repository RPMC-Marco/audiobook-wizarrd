import gzip
import hashlib
import ipaddress
import json
import os
import re
import secrets
import threading
import time
from collections import Counter, OrderedDict, defaultdict
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from . import __version__
from . import abs as abs_mod
from . import activity, asinmatch, atomfeed, audible, auth, authors as authors_mod, chapters, charts, cleanup, config, convert, db, ebook, editions, fallback, folders, foryou, gaps, goals, i18n, icsfeed, importer, integrity, invites, journal, libraries, libsplit, library, librarytags, listened, listening, listfit, listmirror, lists, manual, mcp, metrics, news, newznab, notes, notifications, notify, originals, placement, player, plugins, progress_backup, push, ratings, readalong, reports, restructure, runlog, search, series_remove, setup, shelves, tasks, titles, toread, torrent, translate, updates, upgrade, usenet, variants, verify, voices, wishlist, wrapped

app = FastAPI(title="AudioBook Wizarrd", version=__version__)
PRIORITY = ["downloading", "review", "failed", "searching", "incomplete", "upcoming", "ended", "complete", "unknown", "single", "absent", "unmonitored"]


@app.on_event("startup")
def startup() -> None:
    # Ein von Docker angelegter Datenordner gehört root: ohne klare Meldung scheitert nur SQLite mit «unable to open database file»
    if config.DATA_DIR.is_dir() and not os.access(config.DATA_DIR, os.W_OK):
        raise RuntimeError(f"ABW cannot write to {config.DATA_DIR.resolve()} (running as uid {os.getuid()}). "
                           "Create the data folder before the first start and give it to ABW_UID:ABW_GID, e.g. "
                           "'mkdir -p data && sudo chown 1000:1000 data'.")
    db.init()
    config.reload(db.conn())  # in der Oberfläche gespeicherte Einstellungen
    restructure.resume()  # Neustart mitten in «alle verschieben»: Pause wie vorher
    try:
        if name := auth.admin_from_env():
            print(f"ABW: administrator '{name}' created from ABW_ADMIN_USER", flush=True)
    except ValueError as e:
        print(f"ABW: no administrator created from ABW_ADMIN_USER: {i18n.tr(str(e), 'en')}", flush=True)
    if db.setting("setup_done") != "1" and setup_complete():
        db.set_setting("setup_done", "1")  # schon eingerichtete Installation (aus .env): kein Wizard
    if os.environ.get("ABW_NO_TASKS") != "1":
        tasks.start()


def open_date(d: str | None) -> bool:
    """Audible führt angekündigte Bände ohne Termin mit dem Jahr 2200."""
    return bool(d) and d >= "2100"


def auto_on() -> bool:
    return db.setting("auto_search") == "1"


def book_state(b, today: str, dl: dict | None = None) -> str:
    if b["owned"]:
        return "owned"
    own = (dl or {}).get(b["id"])
    if own:
        return "downloading" if own["state"] in ("queued", "downloading") else "review"
    if b["ignored"]:
        return "ignored"
    if (b["release_date"] or "") > today:
        return "upcoming"
    return "missing"


def own_downloads() -> dict:
    return {r["book_id"]: dict(r) for r in db.conn().execute(
        "SELECT book_id, state, progress, release_title, source FROM download"
        " WHERE state IN ('queued','downloading','arrived','verified','review','imported')")}


def cover_of(b) -> str | None:
    if not b:
        return None
    return f"/api/cover/{b['abs_item_id']}" if b["abs_item_id"] else b["cover_url"]


def _started(p) -> bool:
    """Angehört oder fertig: Fortschritt über 1 % (wie die Anzeige «% gehört»)."""
    return bool(p) and (p[1] or (p[0] or 0) > 0.01)


def progress_of(user_id: int | None) -> dict:
    """Hörfortschritt eines Benutzers: Buch -> (Anteil, fertig gehört)."""
    if not user_id:
        return {}
    return {r["book_id"]: (r["progress"], bool(r["finished"])) for r in db.conn().execute(
        "SELECT book_id, progress, finished FROM user_progress WHERE user_id=?", (user_id,))}


def _mean_editions(eds: list[dict]) -> float:
    """Mittlere Laufzeit (Minuten) der Fassungen einer Serie, die Bände mit Laufzeit im Bestand haben."""
    mins = [sum(b["runtime_min"] or 0 for b in e["_books"] if b["owned"]) for e in eds]
    mins = [m for m in mins if m]
    return sum(mins) / len(mins) if mins else 0


def audible_summary(books) -> dict | None:
    """Schnitt der Audible-Wertungen mehrerer Bücher, gewichtet mit der Zahl der Bewertungen (jede ASIN einmal)."""
    seen, total, n = set(), 0.0, 0
    for b in books:
        if b["audible_rating"] and b["audible_ratings"] and b["asin"] not in seen:
            seen.add(b["asin"])
            total += b["audible_rating"] * b["audible_ratings"]
            n += b["audible_ratings"]
    return {"avg": round(total / n, 1), "count": n} if n else None


def audible_of(b) -> dict | None:
    return {"avg": b["audible_rating"], "count": b["audible_ratings"]} if b["audible_rating"] and b["audible_ratings"] else None


def series_weights(c) -> dict[int, int]:
    """Je Serie die Anzahl Fassungen mit Laufzeit im Bestand. Ein Band zählt bei Autoren mit 1 / dieser Zahl, damit
    eine Serie mit der mittleren Laufzeit ihrer Fassungen eingeht."""
    return {r[0]: r[1] for r in c.execute("SELECT e.series_id, COUNT(DISTINCT b.edition_id) FROM book b JOIN edition e ON e.id=b.edition_id"
                                          " WHERE b.owned=1 AND b.runtime_min>0 GROUP BY e.series_id")}


def hidden_for(user_id: int | None) -> tuple[set[int], set[int]]:
    """Fassungen und Bücher aus Bibliotheken, die der Benutzer in Audiobookshelf nicht sieht."""
    u = db.conn().execute("SELECT id, role FROM user WHERE id=?", (user_id,)).fetchone() if user_id else None
    ok = libraries.allowed(dict(u) if u else None)
    return libraries.hidden_editions(ok), libraries.hidden_books(ok)


def load(user_id: int | None = None, only: int | None = None) -> dict:
    """Alle Serien mit Fassungen, Büchern und berechnetem Status. Mit Benutzer: samt seinem Hörfortschritt, ohne
    Bibliotheken, die er in Audiobookshelf nicht sieht. only: nur diese Serie, damit ihre Seite schnell da ist."""
    c = db.conn()
    hide_e, hide_b = hidden_for(user_id)
    prog = progress_of(user_id)
    today = date.today().isoformat()
    dl = own_downloads()
    have_twin = {r["id"] for r in c.execute(db.HAVE_TWIN)}
    auto = auto_on()
    series_auto = {r["id"]: r["auto"] != 0 for r in c.execute("SELECT id, auto FROM series")}
    series_ended = {r["id"] for r in c.execute("SELECT id FROM series WHERE ended IS NOT NULL")}
    stars_all, stars_mine = defaultdict(list), defaultdict(list)  # Bewertungen
    for r in c.execute("SELECT book_id, user_id, stars FROM rating WHERE stars IS NOT NULL"):
        stars_all[r["book_id"]].append(r["stars"])
        if r["user_id"] == user_id:
            stars_mine[r["book_id"]].append(r["stars"])
    books = defaultdict(list)
    one = () if only is None else (only,)
    for b in c.execute(f"SELECT * FROM book WHERE edition_id {'IN (SELECT id FROM edition WHERE series_id=?)' if one else 'IS NOT NULL'}"
                       f" ORDER BY {db.BOOK_ORDER}, title", one):
        if b["id"] not in hide_b:
            books[b["edition_id"]].append(b)
    editions = defaultdict(list)
    for e in c.execute(f"SELECT * FROM edition {'WHERE series_id=?' if one else ''} ORDER BY lang DESC, variant IS NOT NULL, base_id IS NULL, variant, id", one):  # en vor de, Hauptfassung, aufgeteilte, zugeordnete Fassungen
        if e["id"] in hide_e and not books.get(e["id"]):
            continue
        bl = books.get(e["id"], [])
        # Dasselbe Hörbuch liegt schon im Bestand (andere Serie oder doppelter Audible-Eintrag): gilt als vorhanden
        states = ["owned" if not b["owned"] and b["id"] in have_twin else book_state(b, today, dl) for b in bl]
        # Doppelte Ausgaben desselben Buchs («Solo» und «Solo: Expanded Edition») als ein Band zeigen und zählen
        bl, states, also = titles.collapse(bl, states, e["name"])
        monitored = bool(e["monitored"]) if e["monitored"] is not None else any(b["owned"] for b in bl)
        if auto and monitored and series_auto.get(e["series_id"], True):
            # Die Automatik sucht diese Bände
            states = ["searching" if st in ("missing", "failed", "searching") and b["id"] not in dl else st for b, st in zip(bl, states)]
        cnt = Counter(states)
        owned = cnt["owned"]
        upcoming = cnt["upcoming"]
        missing = len(bl) - owned - upcoming - cnt["ignored"]
        monitored = bool(e["monitored"]) if e["monitored"] is not None else owned > 0
        flags = set()
        if not monitored:
            flags.add("unmonitored")
        else:
            for st in ("downloading", "review", "failed", "searching"):
                if cnt[st]:
                    flags.add(st)
            if missing:
                flags.add("incomplete")
            if upcoming:
                flags.add("upcoming")
            if not e["audible_asin"]:
                flags.add(e["kind"] if e["kind"] in ("single", "absent") else "unknown")
            elif not missing and not upcoming:
                flags.add("complete")
        nxt = min((b["release_date"] for b, s in zip(bl, states) if s == "upcoming" and not open_date(b["release_date"])), default=None)
        editions[e["series_id"]].append({
            "id": e["id"], "lang": e["lang"], "name": e["name"], "audible_asin": e["audible_asin"],
            "variant": variants.label(e), "extra": bool(e["variant"]), "drama": bool(e["drama"]),
            "monitored": monitored, "link_source": e["link_source"], "synced_at": e["synced_at"],
            "sync_error": e["sync_error"], "owned": owned, "total": owned + missing, "missing": missing,
            "upcoming": upcoming, "next_release": nxt, "flags": sorted(flags, key=PRIORITY.index),
            "_books": bl, "_states": states, "_also": also, "_prog": prog,
        })
    out = {}
    for s in c.execute(f"SELECT * FROM series {'WHERE id=?' if one else ''}", one):
        eds = editions.get(s["id"], [])
        if not eds:
            continue
        mon = [e for e in eds if e["monitored"]]
        flags = set().union(*[e["flags"] for e in mon]) if mon else {"unmonitored"}
        if "complete" in flags and not all("complete" in e["flags"] for e in mon):
            flags.discard("complete")
        if s["id"] in series_ended and "complete" in flags:
            flags.add("ended")  # vollständig und vom Autor beendet: kommt nichts mehr
        allb = [b for e in eds for b in e["_books"]]
        owned_books = [b for b in allb if b["owned"]]
        first = next((b for e in sorted(eds, key=lambda e: -e["owned"]) for b in e["_books"] if b["owned"]), None) or (allb[0] if allb else None)
        authors = Counter(abs_mod.primary_author(b["author"]) for b in (owned_books or allb) if b["author"])
        main = max(eds, key=lambda e: (not e["extra"], e["owned"]))
        author = authors.most_common(1)[0][0] if authors else "Unbekannt"
        out[s["id"]] = {
            "id": s["id"], "name": main["name"], "author": author, "author_key": db.norm(author),
            "cover": cover_of(first), "flags": sorted(flags, key=PRIORITY.index),
            "primary": min(flags, key=PRIORITY.index),
            "added_at": max((b["added_at"] or "" for b in owned_books), default=""),
            "next_release": min((e["next_release"] for e in mon if e["next_release"]), default=None),
            "missing": sum(e["missing"] for e in mon),
            # Mittel der Fassungen mit Laufzeit im Bestand, nicht die Summe
            "hours": round(_mean_editions(eds) / 60),
            "hours_editions": sum(1 for e in eds if any(b["owned"] and b["runtime_min"] for b in e["_books"])),
            "listened": sum(1 for b in owned_books if prog.get(b["id"], (0, False))[1]), "owned": len(owned_books),
            "started": sum(1 for b in owned_books if _started(prog.get(b["id"]))),
            "auto": series_auto.get(s["id"], True), "ended": s["id"] in series_ended,
            "rating": ratings.summary([x for b in allb for x in stars_all.get(b["id"], [])], [x for b in allb for x in stars_mine.get(b["id"], [])]),
            "audible": audible_summary(allb),
            "editions": eds,
        }
    return out


def public(s: dict, with_books: bool = False, user_id: int | None = None) -> dict:
    dl = own_downloads() if with_books else {}
    eb = ebook.states() if with_books else {}
    rated = ratings.by_book(user_id) if with_books else {}
    eds = []
    for e in s["editions"]:
        d = {k: v for k, v in e.items() if not k.startswith("_")}
        if with_books:
            d["books"] = [{
                "id": b["id"], "asin": b["asin"], "title": titles.display(b["title"], e["name"]), "full_title": b["title"],
                "also": [{"title": o["title"], "owned": bool(o["owned"]), "abs_item_id": o["abs_item_id"]} for o in e["_also"].get(b["id"], [])],
                "subtitle": b["subtitle"], "author": b["author"],
                "narrator": b["narrator"], "sequence": b["sequence"],
                "release_date": None if open_date(b["release_date"]) else b["release_date"],
                "runtime_min": b["runtime_min"], "cover": cover_of(b), "state": st, "abs_item_id": b["abs_item_id"],
                "size": b["size"], "num_files": b["num_files"], "progress": e["_prog"].get(b["id"], (None, False))[0],
                "finished": e["_prog"].get(b["id"], (None, False))[1],
                "added_at": b["added_at"], "download": dl.get(b["id"]), "epub": bool(b["epub"]), "no_ebook": bool(b["no_ebook"]), "ebook": eb.get(b["id"]),
                "rating": rated.get(b["id"]), "audible": audible_of(b),
                "source": {"key": b["src"], "name": fallback.NAMES.get(b["src"], b["src"]), "url": b["src_url"], "date": b["src_date"],
                           "out": bool(b["src_date"]) and b["src_date"] <= date.today().isoformat()} if b["src"] else None,
                "status_from": "abw" if b["id"] in dl or (auto_on() and s["auto"] and e["monitored"]) else None,
            } for b, st in zip(e["_books"], e["_states"])]
        eds.append(d)
    return {**s, "editions": eds}


@app.get("/api/series/sync")
def series_sync():
    """Stand des Audible-Abgleichs: Hinweis über der Serienliste, solange Serien noch nicht abgeglichen sind."""
    st = tasks.status("series")
    if st["next"]:  # überfällig heisst: startet in den nächsten Sekunden
        st["next"] = max(st["next"], datetime.now(timezone.utc).isoformat())
    return {**st, **(audible.SYNC if st["running"] else {"done": 0, "total": 0})}


@app.get("/api/series/titles")
def series_by_title(q: str = ""):
    """Serien, in denen ein Band mit diesem Titel vorkommt: die Serienliste selbst kennt nur Serien- und Autorennamen."""
    needle = q.strip().casefold()
    if len(needle) < 3:
        return {"series": []}
    rows = db.conn().execute("SELECT DISTINCT e.series_id, b.title FROM book b JOIN edition e ON e.id=b.edition_id WHERE e.series_id IS NOT NULL")
    return {"series": sorted({r["series_id"] for r in rows if needle in (r["title"] or "").casefold()})}


def series_cards(user_id: int | None) -> list[dict]:
    """Alle Serien für die Übersicht, mit den Titeln ihrer Bände, damit die Suche ohne Server auskommt."""
    out = []
    for s in load(user_id).values():
        titled = {b["title"]: None for e in s["editions"] for b in [*e["_books"], *(o for also in e["_also"].values() for o in also)]}
        out.append({**public(s), "sort": db.norm(s["name"]), "titles": [x for x in titled if x]})
    return sorted(out, key=lambda s: s["sort"])


_LISTS: OrderedDict[tuple, tuple[tuple, float, str, bytes]] = OrderedDict()  # je Benutzer und Sprache die fertige, gepackte Liste
_LISTS_LOCK = threading.Lock()
LISTS_MAX, LISTS_AGE = 12, 600


def _series_packed(user_id: int | None) -> tuple[str, bytes]:
    """Fertige Serienliste samt Kennung. Neu berechnet wird sie erst, wenn sich etwas geändert hat (db.list_rev), am
    nächsten Tag oder spätestens nach zehn Minuten. Gleichzeitige Anfragen warten auf dieselbe Berechnung."""
    who = (user_id, i18n.lang.get(), i18n.order.get())
    with _LISTS_LOCK:
        state = (db.list_rev(), date.today())  # vor dem Lesen: eine Änderung währenddessen zählt dann beim nächsten Mal
        hit = _LISTS.get(who)
        if not hit or hit[0] != state or time.monotonic() - hit[1] > LISTS_AGE:
            raw = json.dumps(i18n.tr_tree(series_cards(user_id)), ensure_ascii=False, separators=(",", ":")).encode()
            tag = hashlib.sha256(repr(who).encode() + raw).hexdigest()[:24]
            hit = _LISTS[who] = (state, time.monotonic(), f'W/"{tag}"', gzip.compress(raw, 5, mtime=0))
        _LISTS.move_to_end(who)
        while len(_LISTS) > LISTS_MAX:
            _LISTS.popitem(last=False)
        return hit[2], hit[3]


@app.get("/api/series")
def series_list(request: Request):
    tag, packed = _series_packed(request.state.user["id"])
    headers = {"ETag": tag, "Cache-Control": "private, no-cache", "Vary": "Accept-Encoding, Cookie, X-ABW-Lang, X-ABW-Date"}
    if tag in (request.headers.get("if-none-match") or ""):
        return Response(status_code=304, headers=headers)
    if "gzip" in (request.headers.get("accept-encoding") or ""):
        return Response(packed, media_type="application/json", headers={**headers, "Content-Encoding": "gzip"})
    return Response(gzip.decompress(packed), media_type="application/json", headers=headers)


def single_groups(user_id: int | None = None, with_books: bool = False) -> dict[str, dict]:
    """Einzelbücher ohne Serie (vorhanden oder hinzugefügt) als eine Karte je Autor, «Autor – Einzelbücher».
    Nur für die Anzeige zusammengestellt, keine Serie in der Datenbank: Abgleich mit Audiobookshelf und
    Audible, Suche, Statistik und Empfehlungen bleiben unberührt."""
    c = db.conn()
    today, dl, auto = date.today().isoformat(), own_downloads(), auto_on()
    prog = progress_of(user_id)
    users = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM user")}
    stars_all, stars_mine = defaultdict(list), defaultdict(list)
    for r in c.execute("SELECT book_id, user_id, stars FROM rating WHERE stars IS NOT NULL"):
        stars_all[r["book_id"]].append(r["stars"])
        if r["user_id"] == user_id:
            stars_mine[r["book_id"]].append(r["stars"])
    rated = ratings.by_book(user_id) if with_books else {}
    eb = ebook.states() if with_books else {}
    rows: dict[str, list] = defaultdict(list)
    names: dict[str, str] = {}
    hide_b = hidden_for(user_id)[1]
    for b in c.execute("SELECT * FROM book WHERE edition_id IS NULL AND (owned=1 OR wanted IS NOT NULL) ORDER BY title"):
        if b["id"] in hide_b:
            continue
        author = abs_mod.primary_author(b["author"] or "") or "Unbekannt"
        key = db.norm(author) or "unbekannt"
        st = book_state(b, today, dl)
        if auto and st in ("missing", "failed") and b["id"] not in dl:
            st = "searching"  # die eigene Automatik sucht hinzugefügte Einzelbücher
        rows[key].append((b, st))
        names.setdefault(key, author)
    out = {}
    for key, items in rows.items():
        owned = [b for b, st in items if b["owned"]]
        states = Counter(st for _, st in items)
        flags = {"single"} | {f for f in ("downloading", "review", "failed", "searching", "upcoming") if states[f]}
        if states["missing"]:
            flags.add("incomplete")
        langs = []
        for lang in config.CONTENT_LANGS:
            mine = [(b, st) for b, st in items if b["lang"] == lang]
            if mine:
                langs.append({"lang": lang, "owned": sum(1 for b, _ in mine if b["owned"]), "total": len(mine),
                              "upcoming": sum(1 for _, st in mine if st == "upcoming")})
        name = f"{names[key]} – Einzelbücher"
        g = {
            "key": key, "name": name, "sort": db.norm(name), "author": names[key], "author_key": key,
            "cover": cover_of(owned[0] if owned else items[0][0]), "flags": sorted(flags, key=PRIORITY.index),
            "primary": min(flags, key=PRIORITY.index),
            "added_at": max(((b["added_at"] if b["owned"] else b["wanted"]) or "" for b, _ in items), default=""),
            "next_release": min((b["release_date"] for b, st in items if st == "upcoming" and not open_date(b["release_date"])), default=None),
            "missing": states["missing"] + states["searching"] + states["failed"],
            "hours": round(sum(b["runtime_min"] or 0 for b in owned) / 60),
            "listened": sum(1 for b in owned if prog.get(b["id"], (0, False))[1]), "owned": len(owned), "total": len(items),
            "started": sum(1 for b in owned if _started(prog.get(b["id"]))),
            "langs": langs, "titles": [b["title"] for b, _ in items],  # für die Suche der Serienansicht
            "rating": ratings.summary([x for b, _ in items for x in stars_all.get(b["id"], [])], [x for b, _ in items for x in stars_mine.get(b["id"], [])]),
            "audible": audible_summary([b for b, _ in items]),
        }
        if with_books:
            g["books"] = [{
                "id": b["id"], "asin": b["asin"], "title": b["title"], "full_title": b["title"], "also": [],
                "subtitle": b["subtitle"], "author": b["author"], "narrator": b["narrator"], "sequence": None, "lang": b["lang"],
                "release_date": None if open_date(b["release_date"]) else b["release_date"],
                "runtime_min": b["runtime_min"], "cover": cover_of(b), "state": st, "abs_item_id": b["abs_item_id"],
                "size": b["size"], "num_files": b["num_files"], "progress": prog.get(b["id"], (None, False))[0],
                "finished": prog.get(b["id"], (None, False))[1], "added_at": b["added_at"] if b["owned"] else b["wanted"],
                "added_by": None if b["owned"] else users.get(b["wanted_by"]),
                "download": dl.get(b["id"]), "epub": bool(b["epub"]), "no_ebook": bool(b["no_ebook"]), "ebook": eb.get(b["id"]), "rating": rated.get(b["id"]),
                "audible": audible_of(b), "status_from": "abw" if b["id"] in dl or (auto and not b["owned"]) else None,
            } for b, st in items]
        out[key] = g
    return out


@app.get("/api/library/tags")
def library_tags():
    """Genre und Tags je Serie und Einzelbuch-Karte für die Filter der Serienansicht."""
    return librarytags.of_library()


@app.get("/api/singles")
def singles_list(request: Request):
    """Einzelbuch-Karten je Autor für die Serienansicht (früher nur die hinzugefügten, fehlenden Einzelbücher)."""
    return sorted(single_groups(me(request)["id"]).values(), key=lambda g: g["sort"])


@app.get("/api/singles/{key}")
def singles_detail(key: str, request: Request):
    g = single_groups(me(request)["id"], with_books=True).get(key)
    if not g:
        raise HTTPException(404, "Keine Einzelbücher von diesem Autor")
    return {**g, "abs_url": config.ABS_PUBLIC_URL, "can_mark": listened.status(me(request)["id"])}


@app.get("/api/series/{sid}")
def series_detail(sid: int, request: Request):
    s = load(request.state.user["id"], sid).get(sid)
    if not s:
        raise HTTPException(404, "Serie nicht gefunden")
    d = public(s, True, request.state.user["id"])
    have = {e["lang"] for e in s["editions"] if not e["extra"]}
    d["candidates"] = {lang: audible.suggestions(sid, lang)[:8] for lang in config.LANGS if lang not in have}
    d["abs_url"] = config.ABS_PUBLIC_URL
    d["can_mark"] = listened.status(request.state.user["id"])
    return d


class Place(BaseModel):
    lang: str
    library: str


@app.get("/api/series/{sid}/library")
def series_library(sid: int, request: Request):
    """Bibliothek je Sprachfassung und was ein Administrator wählen darf (nur solange kein Band im Bestand liegt)."""
    u = me(request)
    c = db.conn()
    out = []
    for e in c.execute("SELECT lang, MAX(library) library, MAX(EXISTS (SELECT 1 FROM book b WHERE b.edition_id=edition.id AND b.owned=1)) owned"
                       " FROM edition WHERE series_id=? GROUP BY lang", (sid,)):
        lib = e["library"] or config.main_lib(e["lang"])
        opts = placement.options(u, e["lang"]) if not e["owned"] and u.get("role") == "admin" else []
        out.append({"lang": e["lang"], "library": lib, "name": placement.lib_name(lib) if lib else None, "locked": bool(e["owned"]),
                    "multi": len(placement.ranked(e["lang"])) > 1, "options": opts if len(opts) > 1 else []})
    return out


@app.post("/api/series/{sid}/library")
def series_library_set(sid: int, body: Place, request: Request):
    return _place(request, body, series_id=sid)


@app.post("/api/books/{bid}/library")
def book_library_set(bid: int, body: Place, request: Request):
    return _place(request, body, book_id=bid)


def _place(request: Request, body: Place, **ref):
    try:
        placement.choose(me(request), body.lang, body.library, **ref)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except PermissionError as exc:
        raise HTTPException(409, str(exc))
    return {"ok": True}


@app.get("/api/placement")
def placement_get():
    """Ablageregeln mit den Bibliotheken und den Werten zum Anklicken."""
    rules = placement.load()
    libs = [{"id": x, "name": placement.lib_name(x), "lang": config.LIBS[x]["lang"], "main": config.LIBS[x]["main"]}
            for lang in config.LANGS for x in placement.ranked(lang, rules)]
    values = placement.values()
    # Nur die Anzeige ist übersetzt: verglichen wird mit dem Wert, wie ihn Audible liefert. Heissen zwei Werte gleich
    # («Geschichte» und «History»), steht der ursprüngliche dabei
    names = {}
    for vs in values.values():
        shown = {v: i18n.tr(v) for v in vs}
        count = Counter(shown.values())
        names |= {v: n if count[n] == 1 else f"{n} ({v})" for v, n in shown.items() if n != v}
    return {"libs": libs, "rules": rules["rules"], "values": values, "names": names}


class Rules(BaseModel):
    order: list[str] = []
    rules: dict[str, list[dict]] = {}


@app.put("/api/placement")
def placement_put(body: Rules):
    return placement.save(body.model_dump())


class Preview(BaseModel):
    lang: str
    conds: list[dict] = []


@app.post("/api/placement/preview")
def placement_preview(body: Preview):
    return {"count": placement.preview(body.lang, placement.clean_conds(body.conds))}


class Monitor(BaseModel):
    edition_id: int
    monitored: bool


@app.post("/api/series/{sid}/monitor")
def monitor(sid: int, body: Monitor):
    db.conn().execute("UPDATE edition SET monitored=? WHERE id=? AND series_id=?", (int(body.monitored), body.edition_id, sid))
    return {"ok": True}


class Link(BaseModel):
    lang: str
    series_asin: str
    title: str


@app.post("/api/series/{sid}/link")
def link(sid: int, body: Link):
    if body.lang not in config.CONTENT_LANGS:
        raise HTTPException(400, "Unbekannte Sprache")
    try:
        audible.link(sid, body.lang, body.series_asin, body.title, "manual")
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return {"ok": True}


@app.post("/api/series/{sid}/unlink/{edition_id}")
def unlink(sid: int, edition_id: int):
    c = db.conn()
    e = c.execute("SELECT * FROM edition WHERE id=? AND series_id=?", (edition_id, sid)).fetchone()
    if not e:
        raise HTTPException(404, "Fassung nicht gefunden")
    if e["variant"]:
        variants.detach(c, edition_id)  # Fassung derselben Sprache: nicht wieder automatisch zuordnen
        if e["base_id"]:
            return {"ok": True}
    if c.execute("SELECT 1 FROM book WHERE edition_id=? AND owned=1", (edition_id,)).fetchone():
        new = c.execute("INSERT INTO series(name, norm, added_at) VALUES(?,?,?)",
                        (e["name"], e["norm"] + ":" + e["lang"], datetime.now(timezone.utc).isoformat())).lastrowid
        c.execute("UPDATE edition SET series_id=? WHERE id=?", (new, edition_id))
    else:
        c.execute("DELETE FROM book WHERE edition_id=?", (edition_id,))
        c.execute("DELETE FROM edition WHERE id=?", (edition_id,))
    return {"ok": True}


class VersionRule(BaseModel):
    narrator: str | None = None  # leer = Mehrheit im Bestand


class VersionPick(BaseModel):
    asin: str


def _versions(run):
    """Fehler der Lesungen je Band in Antworten übersetzen."""
    try:
        return run()
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Audible oder Audiobookshelf ist gerade nicht erreichbar: {exc}"[:300]) from exc


@app.get("/api/series/{sid}/versions/{edition_id}")
def series_versions(sid: int, edition_id: int):
    """Lesungen je Band (Sprecher laut Audible) und der bevorzugte Sprecher der Fassung."""
    return _versions(lambda: editions.overview(sid, edition_id))


@app.post("/api/series/{sid}/versions/{edition_id}")
def series_versions_rule(sid: int, edition_id: int, body: VersionRule):
    return _versions(lambda: {"text": editions.set_rule(sid, edition_id, body.narrator)})


@app.get("/api/books/{book_id}/versions")
def book_versions(book_id: int):
    return _versions(lambda: editions.for_book(book_id))


@app.post("/api/books/{book_id}/versions")
def book_versions_pick(book_id: int, body: VersionPick):
    """Fehlender Band: diese Ausgabe suchen. Vorhandenes Buch: Angaben auf diese Ausgabe berichtigen."""
    return _versions(lambda: {"text": editions.choose(book_id, body.asin)})


@app.delete("/api/books/{book_id}/versions")
def book_versions_reset(book_id: int):
    return _versions(lambda: {"text": editions.unpick(book_id)})


class Pair(BaseModel):
    de: int  # übersetzte Fassung (Deutsch oder Französisch); der Name bleibt für bestehende Clients
    en: int  # englisches Original

class SeriesRemove(BaseModel):
    langs: list[str] | None = None  # None: alle Sprachfassungen
    files: bool = False  # auch Bücher im Bestand: Ordner in den Papierkorb


@app.get("/api/series/{sid}/remove-plan")
def remove_series_plan(sid: int, langs: str | None = None):
    try:
        p = series_remove.plan(sid, None if langs is None else [x for x in langs.split(",") if x])
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    return {"name": p["name"], "languages": p["languages"], "problems": p["problems"],
            "books": [{k: b[k] for k in ("id", "lang", "title", "sequence", "size", "keep_reason")} for b in p["books"] if b["owned"]]}


@app.post("/api/series/{sid}/remove")
def remove_series(sid: int, body: SeriesRemove | None = None):
    body = body or SeriesRemove()
    try:
        if not body.files and any(b["owned"] for b in series_remove.plan(sid, body.langs)["books"]):
            raise HTTPException(409, "Von dieser Serie liegen Bücher im Bestand")
        return series_remove.remove(sid, body.langs)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.get("/api/pairs")
def pairs():
    """Vorschläge: übersetzte (deutsche oder französische) und englische Fassung auf getrennten Karten, die wahrscheinlich
    zusammengehören."""
    return audible.pair_suggestions()


@app.post("/api/pairs/link")
def pairs_link(body: Pair):
    try:
        return {"ok": True, "series_id": audible.link_editions(body.de, body.en)}
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.post("/api/pairs/reject")
def pairs_reject(body: Pair):
    audible.reject_pair(body.de, body.en)
    return {"ok": True}


@app.post("/api/series/{sid}/refresh")
def refresh(sid: int):
    for e in db.conn().execute("SELECT id FROM edition WHERE series_id=?", (sid,)).fetchall():
        audible.sync_edition(e["id"])
    return {"ok": True}


# ---------- Anmeldung ----------
# Ist ein Passwort gesetzt, verlangt jede Schnittstelle ausser /api/auth/ eine gültige Sitzung (auch die Cover).

LOCAL_HOST = re.compile(r"^(localhost|\[[0-9a-f:]+\]|\d{1,3}(\.\d{1,3}){3}|[a-z0-9-]+|.+\.(ts\.net|local|lan|home|fritz\.box))(:\d+)?$", re.I)
NO_PASSWORD = "ABW ist von aussen erst erreichbar, wenn ein Passwort gesetzt ist. Lege es im Heimnetz oder über Tailscale unter Einstellungen fest, oder auf dem Server mit «docker exec -it audiobook-wizarrd abw-admin create <Name>»."


# Gültiger Host-Kopf: Name oder IPv4 bzw. [IPv6], optional mit Port. Alles andere (etwa «/», «?», «@») lehnt ABW ab,
# weil Starlette den Host in request.url einbaut und ein präparierter Host sonst den Pfad verfälschen könnte.
VALID_HOST = re.compile(r"^([a-z0-9-]+(\.[a-z0-9-]+)*\.?|\[[0-9a-f:.]+\])(:\d{1,5})?$", re.I)
TAILSCALE = ipaddress.ip_network("100.64.0.0/10")


def near(ip: str) -> bool | None:
    """Liegt die Gegenstelle im Heimnetz, auf dem Server oder im Tailnet? None, wenn keine IP-Adresse bekannt ist."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return None
    if getattr(a, "ipv4_mapped", None):
        a = a.ipv4_mapped
    return a.is_private or a.is_loopback or a.is_link_local or (a.version == 4 and a in TAILSCALE)


def external(request: Request) -> bool:
    """Kommt die Anfrage über einen Reverse Proxy oder eine öffentliche Adresse? Im Zweifel ja."""
    h = request.headers
    return any(k in h for k in ("x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip", "forwarded", "via")) \
        or not LOCAL_HOST.match(h.get("host", "")) or near(request.client.host if request.client else "") is False


# Benutzer mit der Rolle «user» dürfen ansehen, hinzufügen, markieren, die automatische Suche für Serien und Bücher
# anstossen und ihr Goodreads-Regal verknüpfen. Alles andere (Verwaltung, Schalter, Auswahl von Hand) ist dem Administrator vorbehalten.
METRICS_PATHS = ("/api/metrics", "/api/metrics.json")
USER_READ = re.compile(r"^/api/(news|wrapped(/image/[A-Za-z0-9_-]+)?|series(/\d+(/autosearch|/library)?|/sync)?|singles(/[^/]+)?|library/tags|missing|authors(/[^/]+)?|discover/.+|watchlist|calendar(/feed)?|stats|listening|cover/.+|notifications(/prefs)?|follows(/overview)?|me|me/apikeys|me/progress/export|me/goodreads/runs(/\d+)?|notes(/export)?|push|listened"
                       r"|player/session/[A-Za-z0-9_-]+/track/\d+|player/book/\d+(/queue|/voice|/sample|/sessions|/download|/ebook-text|/file/\d+)?|player/translate|books/\d+/report|player/offline/plan|player/share/[A-Za-z0-9_-]+(/audio)?|books/\d+/autosearch|ratings/(count|open|mine|tags|stats|narrators)|toread(/keys|/asins|/heard|/users|/picks)?|lists(/\d+/suggest)?|goals|shelves)$")
USER_WRITE = re.compile(r"^/api/(news/seen|wrapped/image|series/\d+/autosearch|books/\d+/autosearch|watchlist(/[^/]+)?|follow(/mute)?|notifications/(read|clear|prefs)|push/(subscribe|unsubscribe|test|app)"
                        r"|player/(start|share|translate|session/[A-Za-z0-9_-]+/(sync|close)|book/\d+/(bookmarks(/\d+)?|notes|finished|rate|offline))|notes/\d+|mcp|me/goodreads(/csv|/sync)?|me/prefs|me/progress/restore|me/apikeys(/\d+)?|calendar/feed|books/\d+/(listened|report)|ratings/((book|edition)/\d+|narrator)|toread(/order|/discover|/picks/decide|/recommend|/rec/[eb]\d+|/suggest/\d+|/(book|edition)/\d+)?|lists(/seen|/\d+(/play|/suggest)?)?|goals(/(book|series)/\d+)?|shelves(/\d+|/preview|/order)?)$")


@app.exception_handler(StarletteHTTPException)
async def translated_error(request: Request, exc: StarletteHTTPException):
    """Fehlermeldungen in der Sprache der Oberfläche."""
    detail = i18n.tr(exc.detail) if isinstance(exc.detail, str) else exc.detail
    return JSONResponse({"detail": detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))


# Antworten mit Meldungen aus dem Backend (Aufgaben, Prüfen, Suche, Quellen, Hörverlauf) in der Sprache der Oberfläche
# Nicht: Wiedergabe (Audio, Dateien), Feeds und Kennzahlen; dort stehen keine Meldungen oder sie sind maschinenlesbar.
# Die Serienliste (/api/series) übersetzt sich selbst, weil sie fertig gepackt bereitliegt.
TRANSLATE = re.compile(r"^/api/(tasks.*|review.*|reports|preflight|rss|chapters/names(/\d+)?|downloads.*|settings|listening|series/\d+.*|singles(/.+)?|books/\d+(/.+)?|cleanup.*|convert.*"
                       r"|libsplit.*|activity|toread.*|lists/\d+/suggest|watchlist|pairs.*|gaps.*|listened|manual.*|upgrade.*|automation|admin/overview|config/(test|folders)"
                       r"|discover/.+|follows/overview|ratings/.+|stats|calendar|wrapped|me/goodreads.*|library/(wished|tags)|ebooks(/originals)?|journal.*|authors.*|folders/check.*|asin.*|system/env)$")


# Bücher und Serien aus Bibliotheken, die ein Benutzer in Audiobookshelf nicht sieht, gibt es für ihn auch in ABW nicht.
# Läuft innerhalb von guard (dort wird der Benutzer bestimmt).
BOOK_PATH = re.compile(r"^/api/(?:player/book|books|ratings/book|toread/book)/(\d+)(?:/|$)")
SERIES_PATH = re.compile(r"^/api/series/(\d+)(?:/|$)")
EDITION_PATH = re.compile(r"^/api/(?:ratings/edition|toread/edition|toread/suggest)/(\d+)(?:/|$)")
ACCESS = ((BOOK_PATH, libraries.book_visible), (SERIES_PATH, libraries.series_visible), (EDITION_PATH, libraries.edition_visible))


@app.middleware("http")
async def server_version(request: Request, call_next):
    """Version in jeder Antwort: eine schon offene Oberfläche erkennt daran ein Update und lädt neu."""
    response = await call_next(request)
    response.headers["X-ABW-Version"] = __version__
    return response


@app.middleware("http")
async def library_access(request: Request, call_next):
    user = getattr(request.state, "user", None)
    hit = next(((m, check) for pat, check in ACCESS if (m := pat.match(request.scope["path"]))), None)
    if user and user.get("role") != "admin" and hit:
        ok = await run_in_threadpool(libraries.allowed, user)
        if not await run_in_threadpool(hit[1], ok, int(hit[0].group(1))):
            return JSONResponse({"detail": i18n.tr("Nicht gefunden")}, status_code=404)
    return await call_next(request)


@app.middleware("http")
async def translate_messages(request: Request, call_next):
    response = await call_next(request)
    if not i18n.needed(i18n.pick_request(request.headers), i18n.pick_order(request.headers.get("x-abw-date"))) \
            or not TRANSLATE.match(request.scope["path"]) \
            or not response.headers.get("content-type", "").startswith("application/json"):
        return response
    body = b"".join([chunk async for chunk in response.body_iterator])
    try:
        data = i18n.tr_tree(json.loads(body), i18n.pick_request(request.headers), i18n.pick_order(request.headers.get("x-abw-date")))
    except ValueError:
        return Response(body, status_code=response.status_code, media_type="application/json")
    headers = {k: v for k, v in response.headers.items() if k.lower() not in ("content-length", "content-type")}
    return JSONResponse(data, status_code=response.status_code, headers=headers)


@app.middleware("http")
async def guard(request: Request, call_next):
    if not VALID_HOST.match(request.headers.get("host", "localhost")):
        return JSONResponse({"detail": i18n.tr("Ungültige Serveradresse in der Anfrage.")}, status_code=400)
    path = request.scope["path"]  # der Pfad, den das Routing nimmt; request.url.path baut den Host mit ein
    request.state.user = dict(auth.OPEN_USER)
    i18n.lang.set(i18n.pick_request(request.headers))
    i18n.order.set(i18n.pick_order(request.headers.get("x-abw-date")))
    if path.startswith("/api/invite/"):
        return await call_next(request)  # Einladung: ohne Anmeldung lesbar, zeigt nur Adressen und Namen
    if path == "/api/push/app/inbox":
        return await call_next(request)  # Android-App: der Geräteschlüssel im Kopf ist die Anmeldung (prüft push.inbox)
    if path in ("/api/calendar.ics", "/api/feed.atom"):
        # Kalender-Apps schicken kein Cookie: der Schlüssel im Link gilt nur für diese eine Adresse
        user = auth.token_user(request.query_params.get("token"), "ics")
        if not user:
            return JSONResponse({"detail": i18n.tr("Kalender-Link ungültig oder erneuert.")}, status_code=401)
        request.state.user = user
        return await call_next(request)
    if path.startswith("/api/"):
        on = auth.enabled()
        # Ohne Passwort ist ABW nur direkt im Heimnetz offen. Von aussen geht dann gar nichts, auch nicht das Festlegen des Passworts.
        if not on and external(request):
            return JSONResponse({"detail": i18n.tr(NO_PASSWORD)}, status_code=403)
        api_key = request.headers.get("x-api-key") or (request.headers.get("authorization", "")[7:]
                                                        if request.headers.get("authorization", "").lower().startswith("bearer abw_") else "")
        # Kennzahlen auch mit ?key=…: viele Prometheus-Einrichtungen können je Ziel keinen Header senden
        api_key = api_key or (request.query_params.get("key", "") if path in METRICS_PATHS else "")
        if api_key:
            # API-Schlüssel: dieselben Rechte wie der Benutzer, auch wenn ABW ohne Passwort läuft
            user = auth.token_user(api_key, "api")
            if not user:
                return JSONResponse({"detail": i18n.tr("API-Schlüssel ungültig.")}, status_code=401)
            request.state.user = user
            if user.get("scope") == "metrics" and path not in METRICS_PATHS:
                return JSONResponse({"detail": i18n.tr("Dieser Schlüssel gilt nur für die Kennzahlen.")}, status_code=403)
            if user["role"] != "admin" and not (USER_READ if request.method in ("GET", "HEAD") else USER_WRITE).match(path):
                return JSONResponse({"detail": i18n.tr("Das darf nur ein Administrator.")}, status_code=403)
            return await call_next(request)
        if on:
            user = auth.session_user(request.cookies.get(auth.COOKIE))
            request.state.user = user
            app_version = (request.headers.get("x-abw-app") or "").strip()
            if user and player.APP_VERSION.fullmatch(app_version):
                auth.seen_app(user["id"], app_version)
            if not path.startswith("/api/auth/"):
                if not user:
                    return JSONResponse({"detail": i18n.tr("Bitte anmelden.")}, status_code=401)
                if user["role"] != "admin" and not (USER_READ if request.method in ("GET", "HEAD") else USER_WRITE).match(path):
                    return JSONResponse({"detail": i18n.tr("Das darf nur ein Administrator.")}, status_code=403)
    return await call_next(request)


def me(request: Request) -> dict:
    return request.state.user


def _ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (request.client.host if request.client else "")


def _set_cookie(request: Request, response: Response, token: str) -> None:
    https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True, samesite="lax", secure=https, path="/")


@app.get("/api/auth/state")
def auth_state(request: Request):
    on = auth.enabled()
    u = me(request)
    if u and u["role"] == "admin" and request.headers.get("x-abw-lang"):
        notify.remember_lang(i18n.pick(request.headers.get("x-abw-lang")), i18n.pick_order(request.headers.get("x-abw-date")))
    return {"enabled": on, "authenticated": bool(u), "user": u["name"] if u else None, "role": u["role"] if u else None,
            "id": u["id"] if u else None, "langs": config.LANGS, "content_langs": config.content_view(),
            "vpn": bool(u and u["role"] == "admin" and _vpn_visible()),
            **({**_display(u["id"]), "features": db.features(), "player_settings": _player_settings(u["id"]), "audible_sites": config.AUDIBLE_SITE} if u else {})}


def _player_settings(user_id: int) -> dict | None:
    """Ohne Passwort gibt es keine Benutzerzeile; dann gelten die Einstellungen für die ganze Installation."""
    row = db.conn().execute("SELECT player_settings FROM user WHERE id=?", (user_id,)).fetchone()
    raw = row["player_settings"] if row else db.setting("player_settings")
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def _display(user_id: int) -> dict:
    """Wirksames Datums- und Uhrzeitformat: eigene Wahl des Benutzers, sonst der Standard des Administrators."""
    row = db.conn().execute("SELECT date_format, time_format FROM user WHERE id=?", (user_id,)).fetchone()
    return {"date_format": (row and row["date_format"]) or db.setting("date_format"),
            "time_format": (row and row["time_format"]) or db.setting("time_format")}


class Login(BaseModel):
    user: str
    password: str


@app.post("/api/auth/login")
def auth_login(body: Login, request: Request, response: Response):
    try:
        token = auth.login(body.user, body.password, _ip(request), request.headers.get("user-agent", ""))
    except PermissionError as exc:
        raise HTTPException(429, str(exc))
    except ValueError as exc:
        raise HTTPException(401, str(exc))
    except ConnectionError as exc:
        raise HTTPException(503, str(exc))
    _set_cookie(request, response, token)
    return {"ok": True}


@app.post("/api/auth/app-code")
def auth_app_code(request: Request):
    """Einmal-Code für «In der App anmelden» auf der Anleitungsseite (nur angemeldet, nur mit Benutzerkonten)."""
    u = me(request)
    if not auth.enabled():
        raise HTTPException(409, "ABW läuft ohne Anmeldung. Gib in der App nur die Serveradresse ein.")
    if not u:
        raise HTTPException(401, "Bitte anmelden.")
    return {"code": auth.app_code(u["id"]), "user": u["name"], "seconds": auth.APP_CODE_SECONDS}


@app.get("/api/auth/app-login")
def auth_app_login(request: Request, code: str = ""):
    """Die App öffnet diese Adresse nach der Rückfrage: Code gegen Sitzung, dann weiter zur Oberfläche."""
    try:
        token = auth.redeem_app_code(code, _ip(request), request.headers.get("user-agent", ""))
    except (PermissionError, ValueError):
        return RedirectResponse("/?app-login=failed", status_code=303)
    response = RedirectResponse("/", status_code=303)
    _set_cookie(request, response, token)
    return response


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response):
    auth.logout(request.cookies.get(auth.COOKIE))
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


class Password(BaseModel):
    user: str = ""
    password: str
    current: str = ""


@app.post("/api/auth/password")
def auth_password(body: Password, request: Request, response: Response):
    """Erstes Passwort festlegen (legt den Administrator an) oder das eigene ändern (angemeldet, mit dem bisherigen Passwort)."""
    agent = request.headers.get("user-agent", "")
    try:
        if not auth.enabled():
            uid = auth.create(body.user, body.password, "admin")
        else:
            u = me(request)
            if not u:
                raise HTTPException(401, "Bitte anmelden.")
            if auth.blocked(_ip(request)):
                raise HTTPException(403, "Zu viele Fehlversuche. Bitte in 15 Minuten erneut versuchen.")
            if not auth.has_password(u["id"]) and not auth.linked(auth.get(u["id"])):
                raise HTTPException(400, "Für dieses Konto gibt es kein Passwort")
            if not auth.password_ok(u["name"], body.current):
                auth.fail(_ip(request))
                raise HTTPException(403, "Das bisherige Passwort stimmt nicht")
            uid = u["id"]
            auth.set_password(uid, body.password, body.user or None)
    except (ValueError, LookupError) as exc:
        raise HTTPException(400, str(exc))
    except ConnectionError as exc:
        raise HTTPException(503, str(exc))
    _set_cookie(request, response, auth.open_session(uid, agent))
    return {"ok": True}


class Current(BaseModel):
    current: str


@app.post("/api/auth/disable")
def auth_disable(body: Current, request: Request, response: Response):
    if not auth.enabled():
        return {"ok": True}
    u = me(request)
    try:
        ok = bool(u) and u["role"] == "admin" and auth.password_ok(u["name"], body.current)
    except ConnectionError as exc:
        raise HTTPException(503, str(exc))
    if not ok:
        raise HTTPException(403, "Das Passwort stimmt nicht")
    try:
        auth.disable()
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


# ---------- Benutzer (nur Administrator) ----------

@app.get("/api/users")
def user_list():
    return auth.users()


class NewUser(BaseModel):
    name: str
    password: str
    role: str = "user"


@app.post("/api/users")
def user_create(body: NewUser):
    if not auth.enabled():
        raise HTTPException(409, "Lege zuerst dein eigenes Passwort fest; damit wirst du Administrator.")
    try:
        return {"id": auth.create(body.name, body.password, body.role)}
    except ValueError as exc:
        raise HTTPException(400, str(exc))


class EditUser(BaseModel):
    password: str | None = None
    role: str | None = None


@app.post("/api/users/{user_id}")
def user_edit(user_id: int, body: EditUser):
    try:
        if body.role:
            auth.set_role(user_id, body.role)
        if body.password:
            auth.set_password(user_id, body.password)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except ConnectionError as exc:
        raise HTTPException(503, str(exc))
    return {"ok": True}


@app.delete("/api/users/{user_id}")
def user_delete(user_id: int, request: Request):
    if user_id == me(request)["id"]:
        raise HTTPException(409, "Den eigenen Zugang kannst du nicht löschen")
    try:
        auth.delete(user_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return {"ok": True}


# ---------- Nutzer aus Audiobookshelf übernehmen und verknüpfen (nur Administrator) ----------

def _abs_users() -> list[dict]:
    try:
        return abs_mod.users()
    except Exception as exc:
        raise HTTPException(502, f"Audiobookshelf liefert die Nutzer nicht: {exc}")


@app.get("/api/abs/users")
def abs_user_list():
    """Konten in Audiobookshelf und womit sie in ABW verknüpft sind."""
    mine = auth.users()
    by_abs = {u["abs_user_id"]: u for u in mine if u["abs_user_id"]}
    by_name = {u["name"].lower(): u for u in mine if not u["abs_user_id"]}
    first_linked = any(u["id"] == 1 and u["abs_user_id"] for u in mine)
    out = []
    for a in _abs_users():
        u = by_abs.get(a["id"])
        same = by_name.get(a["username"].lower())
        out.append({**a, "linked": {"id": u["id"], "name": u["name"]} if u else None,
                    "same_name": {"id": same["id"], "name": same["name"]} if same and not u else None,
                    # Das Konto, mit dem ABW liest, gehört dem Betreiber: nicht blind als zweiten Zugang anlegen
                    "skip_all": bool(a["own"] and not u and not first_linked and not same)})
    return sorted(out, key=lambda a: a["username"].lower())


class AbsImport(BaseModel):
    ids: list[str] | None = None  # ohne Angabe: alle aktiven, noch nicht verknüpften Konten


@app.post("/api/abs/users/import")
def abs_user_import(body: AbsImport):
    rows = abs_user_list()
    if body.ids is None:
        pick = [a for a in rows if a["isActive"] and not a["linked"] and not a["skip_all"]]
    else:
        pick = [a for a in rows if a["id"] in set(body.ids)]
    created, linked, errors = [], [], []
    for a in pick:
        try:
            _, new = auth.import_abs(a)
            (created if new else linked).append(a["username"])
        except ValueError as exc:
            errors.append(f"{a['username']}: {i18n.tr(str(exc))}")
    if created or linked:
        tasks.request("listening")
    return {"created": created, "linked": linked, "errors": errors}


class AbsLink(BaseModel):
    abs_user_id: str | None = None  # ohne Angabe: Verknüpfung trennen
    password: str | None = None  # beim Trennen: eigenes ABW-Passwort für Konten, die bisher das aus Audiobookshelf nutzten


@app.post("/api/users/{user_id}/abs")
def user_abs_link(user_id: int, body: AbsLink):
    try:
        a = None
        if body.abs_user_id:
            a = next((x for x in _abs_users() if x["id"] == body.abs_user_id), None)
            if not a:
                raise HTTPException(404, "Dieses Konto gibt es in Audiobookshelf nicht")
        elif body.password:
            auth.set_password(user_id, body.password, local=True)
        auth.link_abs(user_id, a)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    tasks.request("listening")
    return {"ok": True}


# ---------- Eigenes Konto: Goodreads, Markierungen, Benachrichtigungen ----------

@app.get("/api/news")
def news_state(request: Request):
    """«Was ist neu»: welche Neuerungen der Benutzer noch nicht gesehen hat (Texte in der Oberfläche)."""
    return news.state(me(request)["id"])


class NewsSeen(BaseModel):
    server: str | None = None
    app: str | None = None


@app.post("/api/news/seen")
def news_seen(body: NewsSeen, request: Request):
    news.seen(me(request)["id"], body.server, body.app)
    return {"ok": True}


@app.get("/api/me")
def me_info(request: Request):
    u = me(request)
    row = auth.get(u["id"]) if auth.enabled() else None
    return {"id": u["id"], "user": u["name"], "role": u["role"], "auth_enabled": auth.enabled(), "session_days": auth.SESSION_DAYS,
            "min_length": auth.MIN_LENGTH, "goodreads": wishlist.overview(u["id"]),
            "abs_name": row["abs_name"] if row and row["abs_user_id"] else None, "has_password": bool(row) and "$" in row["hash"],
            "abs_url": config.ABS_PUBLIC_URL or config.ABS_URL, "follow_on_add": library.follows_on_add(u["id"]),
            "goals_show": goals.shown(u["id"]), **_display_info(u["id"])}


def _display_info(user_id: int) -> dict:
    row = db.conn().execute("SELECT date_format, time_format FROM user WHERE id=?", (user_id,)).fetchone()
    return {"own_date_format": row["date_format"] if row else None, "own_time_format": row["time_format"] if row else None,
            "default_date_format": db.setting("date_format"), "default_time_format": db.setting("time_format")}


class Prefs(BaseModel):
    follow_on_add: bool | None = None
    goals_show: bool | None = None
    date_format: str | None = None  # "" = Standard des Administrators
    time_format: str | None = None


@app.post("/api/me/prefs")
def me_prefs(body: Prefs, request: Request):
    """Persönliche Einstellungen, die jeder Benutzer selbst setzt."""
    uid, c = me(request)["id"], db.conn()
    for value, allowed in ((body.date_format, i18n.DATE_FORMATS), (body.time_format, i18n.TIME_FORMATS)):
        if value and value not in allowed:
            raise HTTPException(400, "Unbekanntes Format")
    if body.follow_on_add is not None:
        c.execute("UPDATE user SET follow_on_add=? WHERE id=?", (int(body.follow_on_add), uid))
    if body.goals_show is not None:
        goals.set_shown(uid, body.goals_show)
    if body.date_format is not None:
        c.execute("UPDATE user SET date_format=? WHERE id=?", (body.date_format or None, uid))
    if body.time_format is not None:
        c.execute("UPDATE user SET time_format=? WHERE id=?", (body.time_format or None, uid))
    return {"follow_on_add": library.follows_on_add(uid), "goals_show": goals.shown(uid), **_display_info(uid), **_display(uid)}


class Display(BaseModel):
    date_format: str
    time_format: str


@app.post("/api/display")
def display_default(body: Display, request: Request):
    """Standard für alle Benutzer, die kein eigenes Format gewählt haben (nur Administratoren)."""
    if body.date_format not in i18n.DATE_FORMATS or body.time_format not in i18n.TIME_FORMATS:
        raise HTTPException(400, "Unbekanntes Format")
    db.set_setting("date_format", body.date_format)
    db.set_setting("time_format", body.time_format)
    return {**_display_info(me(request)["id"]), **_display(me(request)["id"])}


class Goodreads(BaseModel):
    user: str
    shelf: str = "to-read"


@app.post("/api/me/goodreads")
def me_goodreads(body: Goodreads, request: Request):
    uid_me = me(request)["id"]
    try:
        uid = wishlist.parse_user(body.user) if body.user.strip() else ""
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    shelf = body.shelf.strip() or "to-read"
    wishlist.set_prefs(uid_me, uid, shelf)
    if uid:
        try:
            wishlist.fetch(uid, shelf)  # gleich prüfen, ob Goodreads das Regal herausgibt
        except Exception as exc:
            raise HTTPException(400, f"Gespeichert, aber das Regal lässt sich nicht lesen: {exc}")
        tasks.request("wishlist")
    return wishlist.overview(uid_me)


class Csv(BaseModel):
    text: str


@app.post("/api/me/goodreads/csv")
def me_goodreads_csv(body: Csv, request: Request):
    """Goodreads-Export einlesen: Bücher des eingestellten Regals vormerken und den Abgleich anstossen."""
    if len(body.text) > 20_000_000:
        raise HTTPException(413, "Die Datei ist zu gross")
    uid = me(request)["id"]
    try:
        r = wishlist.import_csv(body.text, uid)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if r["new"]:
        tasks.request("wishlist")
    return {**r, **wishlist.overview(uid)}


@app.get("/api/me/goodreads/runs")
def me_goodreads_runs(request: Request):
    """Letzte Abgleiche des eigenen Regals mit den Zahlen je Ergebnis."""
    return runlog.runs("goodreads", me(request)["id"])


@app.get("/api/me/goodreads/runs/{run_id}")
def me_goodreads_run(run_id: int, request: Request):
    try:
        return runlog.items(run_id, me(request)["id"])
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None


@app.post("/api/me/goodreads/sync")
def me_goodreads_sync():
    tasks.request("wishlist")
    return {"ok": True}


@app.get("/api/follows")
def follow_list(request: Request):
    return notifications.follows(me(request)["id"])


@app.get("/api/follows/overview")
def follow_overview(request: Request):
    """Was der Benutzer markiert hat, mit Namen und Cover, für die Übersicht unter Benachrichtigungen."""
    c = db.conn()
    f = notifications.follows(me(request)["id"])
    data = load(me(request)["id"])
    mutes = set(notifications.muted(me(request)["id"]))
    series = [{"id": s["id"], "name": s["name"], "author": s["author"], "author_key": s["author_key"], "cover": s["cover"], "muted": s["id"] in mutes}
              for s in (data.get(sid) for sid in f["series"]) if s]
    want = set(f["authors"])
    names: dict[str, str] = {}
    for r in c.execute("SELECT DISTINCT author FROM book WHERE author IS NOT NULL"):
        name = abs_mod.primary_author(r["author"])
        if db.norm(name) in want:
            names.setdefault(db.norm(name), name)
    authors = [{"key": k, "name": names.get(k, k), "series": sum(1 for s in data.values() if db.norm(s["author"]) == k)} for k in want]
    narr = [{"key": n, "name": n, "books": c.execute("SELECT COUNT(*) FROM book WHERE owned=1 AND narrator LIKE ?", (f"%{n}%",)).fetchone()[0]}
            for n in f["narrators"]]
    return {"series": sorted(series, key=lambda s: db.norm(s["name"])), "authors": sorted(authors, key=lambda a: db.norm(a["name"])),
            "narrators": sorted(narr, key=lambda a: db.norm(a["name"]))}


class Follow(BaseModel):
    kind: str
    key: str
    on: bool = True


@app.post("/api/follow")
def follow_set(body: Follow, request: Request):
    try:
        notifications.follow(me(request)["id"], body.kind, body.key, body.on)
        if body.kind == "narrator" and body.on:
            tasks.request("narrators")  # erster Lauf merkt sich die vorhandenen Titel, ohne zu melden
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True}


class Mute(BaseModel):
    series_id: int
    on: bool = True


@app.post("/api/follow/mute")
def follow_mute(body: Mute, request: Request):
    notifications.mute(me(request)["id"], body.series_id, body.on)
    return {"ok": True}


@app.get("/api/notifications/prefs")
def notification_prefs(request: Request):
    out = notifications.prefs(me(request)["id"])
    for k in out["kinds"]:
        k["label"] = i18n.tr(k["label"])
    return out


class NotePrefs(BaseModel):
    kinds: dict[str, bool] | None = None
    digest: bool | None = None


@app.post("/api/notifications/prefs")
def notification_prefs_set(body: NotePrefs, request: Request):
    try:
        notifications.set_prefs(me(request)["id"], body.kinds, body.digest)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return notification_prefs(request)


@app.get("/api/notifications")
def notification_list(request: Request, limit: int = 50, offset: int = 0, unread: int = 0):
    out = notifications.listing(me(request)["id"], max(1, min(limit, 200)), max(0, offset), bool(unread))
    for n in out["items"]:  # gespeichert wird Deutsch, angezeigt in der Sprache der Oberfläche
        n["title"], n["body"] = i18n.tr(n["title"]), i18n.tr(n["body"])
    return out


class Read(BaseModel):
    ids: list[int] | None = None  # ohne Angabe: alle


@app.post("/api/notifications/read")
def notification_read(body: Read, request: Request):
    notifications.mark_read(me(request)["id"], body.ids)
    return {"ok": True}


@app.post("/api/notifications/clear")
def notification_clear(request: Request):
    notifications.clear(me(request)["id"])
    return {"ok": True}


@app.get("/api/push")
def push_state(request: Request):
    return {"key": push.public_key(), "devices": push.devices(me(request)["id"])}


class PushSub(BaseModel):
    endpoint: str
    keys: dict[str, str] = {}


@app.post("/api/push/subscribe")
def push_subscribe(body: PushSub, request: Request):
    try:
        push.subscribe(me(request)["id"], body.model_dump(), request.headers.get("user-agent", ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True}


class PushEnd(BaseModel):
    endpoint: str


@app.post("/api/push/unsubscribe")
def push_unsubscribe(body: PushEnd, request: Request):
    push.unsubscribe(me(request)["id"], body.endpoint)
    return {"ok": True}


class PushApp(BaseModel):
    token: str
    on: bool = True


@app.post("/api/push/app")
def push_app(body: PushApp, request: Request):
    """Android-App an- oder abmelden (mit der Sitzung der Weboberfläche in der App)."""
    try:
        if body.on:
            push.subscribe_app(me(request)["id"], body.token, request.headers.get("user-agent", ""))
        else:
            push.unsubscribe_app(me(request)["id"], body.token)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True}


@app.get("/api/push/app/inbox")
def push_app_inbox(request: Request):
    msgs = push.inbox(request.headers.get("x-abw-device", ""))
    if msgs is None:
        raise HTTPException(404, "Gerät nicht angemeldet.")
    return {"messages": msgs}


@app.post("/api/push/test")
def push_test(request: Request):
    uid = me(request)["id"]
    if not push.has_devices(uid):
        raise HTTPException(409, "Auf keinem Gerät ist Push eingeschaltet.")
    if not push.deliver(uid, [{"title": "AudioBook Wizarrd", "body": "Testmeldung: Push funktioniert auf diesem Gerät.", "url": "/benachrichtigungen", "tag": "abw-test"}]):
        raise HTTPException(502, "Der Push-Dienst hat die Meldung nicht angenommen.")
    return {"ok": True}


# ---------- Einstellungen ----------

# ---------- Einstellungen der Verbindungen (in der Datenbank, vor .env) ----------

def _config_view() -> dict:
    out = {}
    for name, f in config.FIELDS.items():
        value = config.raw(name)
        item = {"name": name, "kind": f.kind, "group": f.group, "source": config.source(name)}
        # Zugangsdaten verlassen den Server nie, die Oberfläche sieht nur, ob einer gesetzt ist
        item.update({"value": "", "set": bool(value)} if f.kind == "secret" else {"value": newznab.masked(value)} if f.kind == "newznab" else {"value": value})
        out[name] = item
    return {"fields": out, "langs": config.LANGS, "content_langs": config.content_view(), "speech": verify.speech_available(), "plugins": plugins.errors,
            "sources": search.sources_view()}


def setup_complete() -> bool:
    """Mindestens Audiobookshelf mit Schlüssel und einer Bibliothek."""
    return bool(config.ABS_URL and config.abs_token() and any(config.ABS_LIBRARIES.values()))


@app.get("/api/setup")
def setup_state():
    return {"needed": db.setting("setup_done") != "1", "abs_conn": bool(config.ABS_URL and config.abs_token()),
            "abs_ok": setup_complete(), "auth": auth.enabled(),
            "auto_on": any(db.setting(k) == "1" for k in ("auto_search", "auto_import", "auto_ebook"))}


@app.post("/api/setup/done")
def setup_done():
    if not setup_complete():
        raise HTTPException(400, "Audiobookshelf ist noch nicht eingerichtet (Adresse, Schlüssel und mindestens eine Bibliothek)")
    db.set_setting("setup_done", "1")
    return setup_state()


class Features(BaseModel):
    features: dict[str, bool] = {}
    hint: bool | None = None


@app.get("/api/features")
def features_get():
    return {"features": db.features(), "hint": db.stored("features_hint") == "1"}


@app.post("/api/features")
def features_set(body: Features):
    """Funktionen zu- und abschalten. Daten bleiben erhalten; abgeschaltet verschwinden Seiten und zugehörige Aufgaben."""
    for k, on in body.features.items():
        if k not in db.FEATURES:
            raise HTTPException(400, f"Unbekannte Funktion: {k}")
        db.set_setting(f"feature_{k}", "1" if on else "0")
    if body.hint is not None:
        db.set_setting("features_hint", "1" if body.hint else "0")
    return features_get()


@app.get("/api/config")
def config_get():
    return _config_view()


class ConfigSave(BaseModel):
    values: dict[str, str | None]


@app.put("/api/config")
def config_put(body: ConfigSave):
    """Werte speichern. null setzt einen Wert auf .env zurück; ein leerer Text bei Zugangsdaten lässt sie unverändert."""
    vals = {}
    for name, value in body.values.items():
        f = config.FIELDS.get(name)
        if not f:
            raise HTTPException(400, f"Unbekannte Einstellung {name}")
        if f.kind == "secret" and value == "":
            continue
        if value is not None:
            value = value.strip()
            if f.kind == "url" and value and not re.match(r"^https?://", value):
                raise HTTPException(400, f"{name}: Adresse muss mit http:// oder https:// beginnen")
            if f.kind == "ids" and value and not re.fullmatch(r"\d+(\s*,\s*\d+)*", value):
                raise HTTPException(400, f"{name}: nur Zahlen mit Komma getrennt")
            # Der Speicherordner gehört dem Download-Programm, das auch unter Windows laufen kann (C:\…, \\Server\…)
            foreign = name == "QBIT_SAVE_ROOT" and re.match(r"[A-Za-z]:[\\/]|\\\\", value)
            if f.kind == "path" and value and not value.startswith("/") and not foreign:
                raise HTTPException(400, f"{name}: Pfad muss mit / beginnen")
            if f.kind == "keys" and value and not re.fullmatch(r"[\w-]+(\s*,\s*[\w-]+)*", value):
                raise HTTPException(400, f"{name}: nur Kennungen mit Komma getrennt")
            if f.kind == "libs" and value and not config.libs_ok(value):
                raise HTTPException(400, f"{name}: jede Bibliothek braucht eine ID, die Sprache en, de oder fr und einen Ordner, der mit / beginnt")
            if f.kind == "libs" and value and not all(config.trash_ok(r) for r in json.loads(value)):
                raise HTTPException(400, f"{name}: der Papierkorb einer Bibliothek muss mit / beginnen; innerhalb der Bibliothek braucht er einen Ordner mit Punkt am Anfang, etwa .abw-trash")
            if f.kind == "newznab" and value:
                value = newznab.with_keys(value, config.raw(name))
                if err := newznab.problem(value):
                    raise HTTPException(400, err)
            if f.kind == "score" and value and not (value.isdigit() and 1 <= int(value) <= 100):
                raise HTTPException(400, f"{name}: eine Zahl von 1 bis 100")
            if f.kind == "region" and value and value.lower() not in config.REGIONS:
                raise HTTPException(400, f"{name}: unbekannter Audible-Store")
            if f.kind == "scheme" and (err := folders.problem(value, single=name == "FOLDER_SINGLE")):
                raise HTTPException(400, i18n.tr(err))
        vals[name] = value
    before = {lang: getattr(config, f"AUDIBLE_REGION_{lang.upper()}") for lang in config.CONTENT_LANGS}
    config.save(db.conn(), vals)
    changed = [lang for lang in before if getattr(config, f"AUDIBLE_REGION_{lang.upper()}") != before[lang]]
    for lang in changed:
        audible.region_changed(lang)
    if changed:
        tasks.request("series")
    return _config_view()


class FolderPreview(BaseModel):
    series: str
    single: str
    safe: bool | None = None
    replace: str | None = None  # Ersetzungen wie FOLDER_REPLACE, noch nicht gespeichert


@app.post("/api/config/folders")
def config_folders(body: FolderPreview):
    """Beispiele zum Ordnerschema, ohne zu speichern; dazu die Vorlagen."""
    r = folders.preview(body.series, body.single, body.safe, body.replace)
    return {**r, "text": i18n.tr(r["text"]), "presets": {k: {"series": a, "single": b} for k, (a, b) in folders.PRESETS.items()}}


class ConfigTest(BaseModel):
    service: str
    values: dict[str, str] = {}


@app.post("/api/config/test")
def config_test(body: ConfigTest):
    """Verbindung prüfen, mit den übergebenen Werten; fehlende nimmt der Test aus den gespeicherten Einstellungen."""
    v = lambda name: body.values.get(name) or config.raw(name)
    tests = {
        "abs": lambda: setup.audiobookshelf(v("ABS_URL"), v("ABS_API_KEY")),
        "prowlarr": lambda: setup.prowlarr(v("PROWLARR_URL"), v("PROWLARR_API_KEY")),
        "newznab": lambda: newznab.check(newznab.parse(newznab.with_keys(body.values.get("NEWZNAB_INDEXERS") or "[]", config.raw("NEWZNAB_INDEXERS"))
                                                       if body.values.get("NEWZNAB_INDEXERS") else config.raw("NEWZNAB_INDEXERS"))),
        "sabnzbd": lambda: setup.usenet(v("USENET_CLIENT"), v("SAB_URL"), v("SABNZBD_API_KEY"), v("NZBGET_USERNAME"), v("NZBGET_PASSWORD")),
        "qbit": lambda: setup.torrent(v("TORRENT_CLIENT"), v("QBIT_URL"), v("QBIT_USERNAME"), v("QBIT_PASSWORD"), v("DEBRID_API_KEY")),
        "notify": lambda: setup.notify(v("NTFY_URL"), v("WEBHOOK_URL")),
        "extra": lambda: setup.flaresolverr(v("FLARESOLVERR_URL")),
        "catalogs": lambda: fallback.check(v("HARDCOVER_TOKEN")),
        "translate": lambda: translate.check(v),
    }
    if body.service.startswith("path:"):
        name = body.service[5:]
        if config.FIELDS.get(name, None) is None or config.FIELDS[name].kind != "path":
            raise HTTPException(400, "Unbekannter Ordner")
        r = setup.folder(v(name), write=name in (*config.LIBRARY_ROOT_FIELDS, "LIBRARY_TRASH"))
        return {**r, "text": i18n.tr(r["text"])}
    if body.service not in tests:
        raise HTTPException(400, "Unbekannter Dienst")
    r = tests[body.service]()
    return {**r, "text": i18n.tr(r["text"])}


TORRENT_NAMES = {"qbittorrent": "qBittorrent", "transmission": "Transmission", "deluge": "Deluge", "realdebrid": "Real-Debrid", "torbox": "TorBox"}


@app.get("/api/settings")
def settings():
    # key: feste Kennung für die Verwaltung (welche Karte den Dienst zeigt); Namen und Hinweise werden übersetzt
    src = lambda key, name, ok, hint: {"key": key, "name": name, "ok": bool(ok), "hint": hint}
    return {
        "users": auth.users(),
        "sources": [
            src("abs", "Audiobookshelf", config.abs_token(), "Bestand, Nutzer, Hörfortschritt, Cover"),
            src("prowlarr", "Usenet (Prowlarr)", usenet.prowlarr_ready(), "Suche nach Hörbüchern und E-Books"),
            *([src("newznab", "Usenet (Newznab)", True, f"{len(config.NEWZNAB_INDEXERS)} Indexer ohne Prowlarr")] if config.NEWZNAB_INDEXERS else []),
            src("usenet", "NZBGet" if config.USENET_CLIENT == "nzbget" else "SABnzbd", usenet.sab_configured(), "Download aus dem Usenet"),
            src("torrent", f"Torrent ({TORRENT_NAMES.get(config.TORRENT_CLIENT, 'qBittorrent')})", torrent.configured(), "Torrent-Suche und Download"),
            src("ebook_torrent", "E-Book-Torrents", ebook.torrent_ready(), "E-Books als Torrent"),
            *[src("plugin", *d) for s in plugins.sources() for d in (s.diagnose() if hasattr(s, "diagnose") else [(s.name, s.configured(), "Erweiterung")])],
            *[src("plugin", "Erweiterung", False, e) for e in plugins.errors],
            src("ntfy", "ntfy", notify.configured() and config.secret("NTFY_TOKEN"), "Meldungen aufs Handy" if notify.configured() and config.secret("NTFY_TOKEN") else "Adresse, Thema oder Schlüssel fehlt"),
            src("webhook", "Webhook", notify.webhook_configured(), "Meldungen an Discord, Slack, Teams oder eigenen Empfänger" if notify.webhook_configured() else "Keine Webhook-Adresse"),
            src("import", "Ablage in die Bibliothek", config.IMPORT_ENABLED, "ABW darf Bücher in die Bibliothek legen"),
        ],
    }


@app.get("/api/system/env")
def system_env():
    """Werte, die nur in der Datei .env oder beim Bau des Images gesetzt werden: zum Nachsehen in der Verwaltung, ohne Geheimnisse."""
    admin_pw = bool(os.environ.get("ABW_ADMIN_PASSWORD") or os.environ.get("ABW_ADMIN_PASSWORD_FILE"))
    user = os.environ.get("ABW_ADMIN_USER", "").strip()
    # value: Pfad oder Name, bleibt wie er ist; text: Zustand in Worten, wird übersetzt
    item = lambda env, label, hint, value=None, text=None: {"env": env, "label": label, "hint": hint, "value": value, "text": text}
    return [
        item("ABW_ADMIN_USER", "Erster Administrator ohne Browser",
             "Wirkt nur, solange es noch keinen Benutzer gibt" + ("" if not user else " · Passwort gesetzt" if admin_pw else " · Passwort fehlt"),
             value=user or None, text=None if user else "nicht gesetzt"),
        item("ABW_DATA_DIR", "Datenordner", "Datenbank, Sicherungen und Zwischenspeicher", value=str(config.DATA_DIR)),
        item("ABW_PLUGINS_DIR", "Ordner der Erweiterungen", f"{len(plugins.sources())} geladen", value=os.environ.get("ABW_PLUGINS_DIR", "/plugins")),
        item("ABW_WHISPER", "Spracherkennung der Ansage", "Beim Bau des Images mit ABW_WHISPER=1",
             text="im Image enthalten" if verify.speech_available() else "nicht im Image"),
    ]


# ---------- Suche und Downloads ----------

@app.get("/api/books/{book_id}/search")
def book_search(book_id: int, fresh: int = 0):
    """Ohne fresh=1 kommt die zuletzt gespeicherte Suche zurück, falls es eine gibt."""
    try:
        return search.guided(book_id, fresh=bool(fresh))
    except LookupError as exc:
        raise HTTPException(404, str(exc))


@app.get("/api/books/{book_id}/search/plan")
def book_search_plan(book_id: int):
    """Suche von Hand: Quellen und gespeicherte Treffer; danach fragt die Oberfläche jede Quelle einzeln."""
    try:
        return search.guided_plan(book_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc))


@app.get("/api/books/{book_id}/search/source/{key}")
def book_search_source(book_id: int, key: str, final: int = 0):
    try:
        return search.guided_source(book_id, key, final=bool(final))
    except LookupError as exc:
        raise HTTPException(404, str(exc))


class Grab(BaseModel):
    source: str = "usenet"
    guid: str
    title: str
    indexer: str | None = None
    size: int | None = None
    score: int | None = None
    reasons: list = []
    retry: bool = False  # schon verworfenen Treffer trotzdem nochmals laden


@app.post("/api/books/{book_id}/grab")
def book_grab(book_id: int, body: Grab):
    try:
        return {"download_id": search.grab(book_id, body.model_dump(exclude={"retry"}), retry=body.retry)}
    # X-ABW-Code sagt der Oberfläche, welchen zweiten Schritt sie anbieten kann
    except search.AlreadyRejected as exc:
        raise HTTPException(409, str(exc), headers={"X-ABW-Code": "rejected"})
    except LookupError as exc:  # Treffer nicht mehr abrufbar: neu suchen
        raise HTTPException(409, str(exc), headers={"X-ABW-Code": "gone"})
    except torrent.IndexerLocked as exc:  # die neue Suche lässt den gesperrten Indexer weg
        raise HTTPException(409, str(exc), headers={"X-ABW-Code": "locked"})
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    except Exception as exc:  # Indexer, Client oder Verbindung gestört: oft nur vorübergehend
        raise HTTPException(502, f"Der Download liess sich nicht starten: {exc}", headers={"X-ABW-Code": "retry"})


class HideHit(BaseModel):
    guid: str


@app.post("/api/books/{book_id}/hide")
def book_hide(book_id: int, body: HideHit):
    """Treffer einen Monat ausblenden; gilt für Hörbuch und EPUB desselben Bandes."""
    return {"until": search.hide(book_id, body.guid)}


@app.post("/api/books/{book_id}/unhide")
def book_unhide(book_id: int, body: HideHit):
    search.unhide(book_id, body.guid)
    return {"ok": True}


class Ignore(BaseModel):
    ignored: bool


@app.post("/api/books/{book_id}/ignore")
def book_ignore(book_id: int, body: Ignore):
    """Band ignorieren (z. B. Zwischenband 7.5 oder Ableger): zählt nicht als fehlend, wird nicht gesucht.
    Bände im Bestand lassen sich nicht ignorieren."""
    c = db.conn()
    if not c.execute("SELECT 1 FROM book WHERE id=? AND owned=0", (book_id,)).fetchone():
        raise HTTPException(404, "Buch nicht gefunden")
    c.execute("UPDATE book SET ignored=? WHERE id=?", (search._now() if body.ignored else None, book_id))
    return {"ok": True}


@app.post("/api/books/{book_id}/dismiss")
def book_dismiss(book_id: int):
    return {"declined": search.dismiss(book_id)}


@app.get("/api/downloads")
def download_list():
    return search.downloads()


@app.get("/api/review")
def review():
    """Alles, was eine Entscheidung braucht, getrennt von dem, was nur läuft oder erledigt ist."""
    c = db.conn()
    covers = {r["id"]: cover_of(r) for r in c.execute(
        "SELECT id, abs_item_id, cover_url FROM book WHERE id IN (SELECT book_id FROM download UNION SELECT book_id FROM book_search)")}
    decide, active, history = [], [], []
    # Offene Fälle immer laden, sonst fehlen ältere unter «Entscheiden», obwohl das Abzeichen sie zählt
    for d in search.downloads(300, keep_open=True):
        d["cover"] = covers.get(d["book_id"])
        if d["state"] in ("verified", "review"):
            # Ein anderer Sprecher erklärt meist auch die übrigen Abweichungen, darum zuerst
            warn = sorted((x for x in d["checks"] if x["status"] != "ok"), key=lambda x: x["name"] != "Sprecher")
            narr_ok = next((x["text"] for x in d["checks"] if x["name"] == "Sprecher" and x["status"] == "ok"), "")
            problems = (d["plan"] or {}).get("problems") or []
            d["why"] = (problems[0] if problems else d["error"] or (f"{i18n.tr(warn[0]['name'])}: {i18n.tr(warn[0]['text'])}" + (f". {narr_ok}" if narr_ok and warn[0]["name"] == "Laufzeit" else "") if warn
                        else "Prüfung bestanden. Die automatische Ablage ist ausgeschaltet." if db.setting("auto_import") != "1"
                        else "Prüfung bestanden. Wird beim nächsten Prüflauf automatisch abgelegt."))
            d["kind"] = "blocked" if problems else "upgrade" if d.get("replaces") else "hint" if d["state"] == "review" else "ready"
            if d["kind"] == "blocked" and (d["plan"] or {}).get("overwritable") and not d.get("replaces"):
                d["kind"] = "exists"
                d["why"] = "Im Bestand liegt dort schon ein Ordner. «Überschreiben» legt ihn in den Papierkorb und den neuen Download an seine Stelle."
            if d["kind"] == "upgrade":
                cmp = next((x for x in d["checks"] if x["name"] == "Vergleich mit Bestand"), None)
                d["why"] = d["error"] or (cmp["text"] if cmp else d["why"])
                if cmp and cmp.get("kind") == "choice":
                    d["kind"] = "swap"  # von Hand zugeordnet: nicht zwingend besser, aber gewünscht
                    if not d["error"] and (other := next((x["text"] for x in d["checks"] if x["name"] == "Lesung"), None)):
                        d["why"] = f"{i18n.tr(other)} {i18n.tr(cmp['text'])}"
            if importer.busy((d["plan"] or {}).get("target")):
                d["kind"] = "filing"
                d["why"] = "Wird gerade abgelegt. Die Automatik kopiert den Band in die Bibliothek, das dauert bei grossen Büchern einige Minuten."
            decide.append(d)
        elif d["state"] in ("queued", "downloading", "arrived", "imported"):
            active.append(d)
        else:
            history.append(d)
    order = {"filing": 0, "ready": 0, "upgrade": 1, "swap": 1, "hint": 1, "exists": 1, "blocked": 2}
    decide.sort(key=lambda d: order[d["kind"]])
    unsure = search.unsure_books()  # nicht auto_overview(): deren Zählungen kosten ein Vielfaches
    for u in unsure:
        u["cover"] = covers.get(u["book_id"])
    bundles = libsplit.overview()
    for b in bundles:
        b["cover"] = cover_of(b)
    # Von Benutzern hinzugefügte Bücher farbig hervorheben
    who = library.requested_by([d["book_id"] for d in decide + active + history] + [u["book_id"] for u in unsure])
    for x in decide + active + history + unsure:
        x["users"] = who.get(x["book_id"], [])
    return {"decide": decide, "unsure": unsure, "active": active, "history": history[:100], "bundles": bundles,
            "counts": {"decide": len(decide), "unsure": len(unsure), "active": len(active), "history": len(history), "bundles": len(bundles)}}


@app.post("/api/libsplit/{book_id}/retry")
def libsplit_retry(book_id: int):
    """Unsicheren oder übersprungenen Sammelband beim nächsten Lauf neu planen."""
    c = db.conn()
    if not c.execute("DELETE FROM libsplit_job WHERE book_id=? AND state IN ('unsafe','skipped')", (book_id,)).rowcount:
        raise HTTPException(409, "Dieser Sammelband wird gerade aufgeteilt oder ist schon fertig")
    tasks.request("libsplit")
    return {"ok": True}


@app.post("/api/libsplit/{book_id}/keep")
def libsplit_keep(book_id: int):
    """Unsicheren oder übersprungenen Sammelband nicht mehr aufteilen: er bleibt, wie er ist, und kommt nicht wieder."""
    c = db.conn()
    if not c.execute("UPDATE libsplit_job SET state='kept', message='Nicht aufteilen (von Hand)', at=? WHERE book_id=? AND state IN ('unsafe','skipped')",
                     (datetime.now(timezone.utc).isoformat(), book_id)).rowcount:
        raise HTTPException(409, "Dieser Sammelband wird gerade aufgeteilt oder ist schon fertig")
    return {"ok": True}


@app.get("/api/review/count")
def review_count():
    c = db.conn()
    decide = [r[0] for r in c.execute("SELECT book_id FROM download WHERE state IN ('verified','review')")]
    unsure = [r["book_id"] for r in search.unsure_books("b.id book_id")]
    who = library.requested_by(decide + unsure)
    # Abzeichen = «Entscheiden» + «Treffer wählen»; «users» färbt es, wenn etwas davon Benutzern gehört
    return {"open": len(decide) + len(unsure), "decide": len(decide), "unsure": len(unsure), "users": sum(1 for b in decide + unsure if b in who)}


def _dl_action(fn, download_id: int):
    try:
        return {"ok": True, "result": fn(download_id)}
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    except (ValueError, OSError) as exc:
        raise HTTPException(409, str(exc))


@app.post("/api/downloads/{download_id}/import")
def download_import(download_id: int):
    return _dl_action(search.import_download, download_id)


@app.post("/api/downloads/{download_id}/overwrite")
def download_overwrite(download_id: int):
    return _dl_action(search.overwrite_download, download_id)


@app.post("/api/downloads/{download_id}/replace")
def download_replace(download_id: int):
    return _dl_action(search.replace_download, download_id)


@app.post("/api/downloads/{download_id}/reject")
def download_reject(download_id: int):
    return _dl_action(search.reject_download, download_id)


@app.post("/api/downloads/{download_id}/recheck")
def download_recheck(download_id: int):
    return _dl_action(search.recheck_download, download_id)


@app.post("/api/books/{book_id}/autosearch")
def book_autosearch_start(book_id: int):
    """Automatische Suche für ein einzelnes Buch: lädt nur einen sicheren Treffer."""
    try:
        search.start_book(book_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return {"ok": True}


@app.get("/api/books/{book_id}/autosearch")
def book_autosearch_state(book_id: int):
    return search.book_auto_state(book_id)


@app.post("/api/series/{sid}/autosearch")
def autosearch_start(sid: int):
    search.start_auto(sid)
    return {"ok": True}


@app.get("/api/series/{sid}/autosearch")
def autosearch_state(sid: int):
    return search.auto_state(sid) or {"running": False, "total": 0, "done": 0, "items": []}


class SeriesAuto(BaseModel):
    auto: bool


@app.post("/api/series/{sid}/auto")
def series_auto_set(sid: int, body: SeriesAuto):
    db.conn().execute("UPDATE series SET auto=? WHERE id=?", (int(body.auto), sid))
    return {"ok": True}


class SeriesEnded(BaseModel):
    ended: bool


@app.post("/api/series/{sid}/ended")
def series_ended_set(sid: int, body: SeriesEnded):
    """Serie vom Autor beendet: Audible wird für sie nur noch monatlich geprüft. Kündigt Audible doch einen neuen Band an,
    hebt der Abgleich die Markierung von selbst wieder auf."""
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds") if body.ended else None
    if not db.conn().execute("UPDATE series SET ended=? WHERE id=?", (stamp, sid)).rowcount:
        raise HTTPException(404, "Serie nicht gefunden")
    return {"ok": True}


@app.get("/api/admin/overview")
def admin_overview():
    """Startseite der Verwaltung: Kennzahlen, was Aufmerksamkeit braucht, letzte Ereignisse."""
    c = db.conn()
    week = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    over = tasks.overview()
    failed = [{"key": t["key"], "name": t["name"], "started": t["last"]["started"], "message": t["last"]["message"]}
              for t in over["tasks"] if t["last"] and t["last"]["status"] == "error"]
    recent = [dict(r) for r in c.execute(
        "SELECT d.id, d.state, d.source, d.updated, d.error, b.title, b.sequence, e.name series, e.series_id FROM download d"
        " JOIN book b ON b.id=d.book_id LEFT JOIN edition e ON e.id=b.edition_id"
        " WHERE d.state IN ('done', 'failed', 'review', 'queued', 'downloading', 'arrived', 'verified')"
        " ORDER BY d.updated DESC LIMIT 8")]
    return {"metrics": metrics.collect(), "paused": db.stored("auto_paused") == "1",
            "done_week": c.execute("SELECT COUNT(*) FROM download WHERE state='done' AND updated>=?", (week,)).fetchone()[0],
            "failed_tasks": failed, "recent": recent, "update": updates.status()}


@app.get("/api/automation")
def automation():
    return search.auto_overview()


class Automation(BaseModel):
    auto_search: bool | None = None
    auto_import: bool | None = None
    auto_cleanup: bool | None = None
    auto_convert: bool | None = None
    auto_chapters: bool | None = None
    notify: bool | None = None
    auto_ebook: bool | None = None
    auto_ebook_upcoming: bool | None = None
    auto_ebook_listening: bool | None = None
    notify_ebook: bool | None = None
    auto_author_series: bool | None = None
    auto_integrity: bool | None = None
    auto_embed: bool | None = None
    auto_upgrade: bool | None = None
    auto_asin: bool | None = None
    auto_libsplit: bool | None = None
    auto_abs_match: bool | None = None
    auto_abs_lists: bool | None = None
    auto_sab_history: bool | None = None
    auto_manual_import: bool | None = None
    auto_remove_originals: bool | None = None
    update_check: bool | None = None
    paused: bool | None = None
    min_free_gb: float | None = None
    batch: int | None = None  # Bände je Lauf der automatischen Suche


@app.post("/api/automation")
def automation_set(body: Automation):
    if body.auto_search is not None:
        db.set_setting("auto_search", "1" if body.auto_search else "0")
        if body.auto_search:
            tasks.request("auto")
    if body.auto_import is not None:
        db.set_setting("auto_import", "1" if body.auto_import else "0")
    for key in ("auto_cleanup", "auto_convert", "auto_chapters", "notify", "auto_ebook", "auto_ebook_upcoming", "auto_ebook_listening", "notify_ebook", "auto_author_series", "auto_integrity", "auto_embed", "auto_upgrade", "auto_asin", "auto_libsplit", "auto_abs_match", "auto_abs_lists", "auto_sab_history", "auto_manual_import", "auto_remove_originals", "update_check"):
        if getattr(body, key) is not None:
            db.set_setting(key, "1" if getattr(body, key) else "0")
    if body.auto_author_series:
        tasks.request("author_series")
    if body.paused is not None:
        db.set_setting("auto_paused", "1" if body.paused else "0")
        if not body.paused and db.setting("auto_search") == "1":
            tasks.request("auto")
    if body.min_free_gb is not None:
        if not 0 <= body.min_free_gb <= 10000:
            raise HTTPException(400, "Ungültige Grenze")
        db.set_setting("min_free_gb", f"{body.min_free_gb:g}")
    if body.batch is not None:
        if not 1 <= body.batch <= 100:
            raise HTTPException(400, "Ungültige Anzahl")
        db.set_setting("auto_batch", str(body.batch))
    if body.auto_manual_import:
        tasks.request("manual_auto")
    if body.auto_upgrade:
        tasks.request("upgrade")
    if body.auto_asin:
        tasks.request("asin")
    if body.auto_abs_lists:
        tasks.request("abs_lists")
    if body.update_check:
        tasks.request("updates")
    return search.auto_overview()


class UpdateSkip(BaseModel):
    version: str
    skip: bool = True


@app.post("/api/updates/skip")
def updates_skip(body: UpdateSkip):
    """Neue Version überspringen (Hinweis weg, bis eine neuere erscheint) oder wieder anzeigen."""
    try:
        updates.skip(body.version, body.skip)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return updates.status()


@app.get("/api/manual")
def manual_list(refresh: bool = False):
    """Ordner für den Handimport mit Vorschlägen, welches Buch es sein könnte."""
    return {"roots": [{"name": n, "path": str(p)} for n, p in manual.roots()], "items": manual.folders(refresh), "hidden": manual.hidden()}


@app.get("/api/manual/books")
def manual_books(q: str):
    """Bücher der Bibliothek zu einem Suchtext (Titel, Serie, Autor, Bandnummer), fehlende zuerst."""
    return manual.suggest(q, manual._books(), n=12) if len(q.strip()) >= 2 else []


class ManualStart(BaseModel):
    path: str
    book_id: int
    asin: str | None = None  # andere Lesung des fehlenden Bandes
    replace: bool = False  # vorhandenes E-Book ersetzen


@app.post("/api/manual")
def manual_start(body: ManualStart):
    try:
        return manual.start(body.path, body.book_id, body.asin, body.replace)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class ManualEvidence(BaseModel):
    path: str
    book_ids: list[int]


@app.post("/api/manual/evidence")
def manual_evidence(body: ManualEvidence):
    """Spielzeit und Sprecher des Ordners mit den vorgeschlagenen Büchern vergleichen. Ändert nichts."""
    try:
        return manual.evidence(body.path, body.book_ids[:12])
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class ManualCreate(BaseModel):
    path: str
    asin: str
    lang: str | None = None
    title: str | None = None
    author: str | None = None
    series: str | None = None
    cover_url: str | None = None
    assign: Literal["band", "pref"] | None = None  # Antwort auf die Rückfrage «andere Fassung dieses Bandes»


@app.get("/api/manual/search")
def manual_search(request: Request, q: str = ""):
    """Wie die Suche unter Entdecken, dazu alle Lesungen der vordersten Treffer (auch aus anderen Regionen)."""
    return editions.with_siblings(discover_search(request, q, "all"))


@app.post("/api/manual/create")
def manual_create(body: ManualCreate, request: Request):
    """Buch aus Audible anlegen und den Ordner gleich dafür übernehmen."""
    item = body.model_dump()
    try:
        return manual.create(item.pop("path"), item, me(request)["id"], item.pop("assign"))
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, f"Audible ist gerade nicht erreichbar: {exc}"[:300]) from exc


class ManualHide(BaseModel):
    path: str
    hidden: bool = True


@app.post("/api/manual/hide")
def manual_hide(body: ManualHide):
    manual.hide(body.path, body.hidden)
    return {"ok": True}


class ManualTrash(BaseModel):
    path: str


@app.post("/api/manual/trash")
def manual_trash(body: ManualTrash):
    """Ordner aus dem Eingang in dessen Papierkorb verschieben."""
    try:
        return {"text": manual.discard(body.path)}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/asin")
def asin_overview():
    return asinmatch.overview()


@app.get("/api/folders/check")
def folders_check():
    return restructure.overview()


@app.get("/api/folders/check/summary")
def folders_summary():
    return restructure.summary()


@app.get("/api/folders/check/job")
def folders_job():
    return restructure.job()


class FolderMoves(BaseModel):
    book_ids: list[int]


@app.post("/api/folders/check/move")
def folders_move(body: FolderMoves):
    try:
        if restructure.busy():
            raise ValueError("Ein Sammelumzug läuft schon")
        if len(body.book_ids) == 1:
            return restructure.move(body.book_ids[0])
        return restructure.move_many(body.book_ids)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except (ValueError, OSError, httpx.HTTPError) as exc:
        raise HTTPException(409, str(exc))


class FolderMoveAll(BaseModel):
    kind: str


@app.post("/api/folders/check/move-all")
def folders_move_all(body: FolderMoveAll):
    try:
        return restructure.move_all(body.kind)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.post("/api/folders/check/rename/{book_id}")
def folders_rename(book_id: int):
    """Dateien mit dem Auftragsnamen des Downloads nach dem Buch benennen."""
    try:
        return restructure.rename_files(book_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    except (ValueError, OSError) as exc:
        raise HTTPException(409, str(exc))


@app.post("/api/folders/check/ignore/{book_id}")
def folders_ignore(book_id: int):
    try:
        return restructure.ignore(book_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc))


@app.delete("/api/folders/check/ignore/{book_id}")
def folders_unignore(book_id: int):
    return restructure.unignore(book_id)


@app.post("/api/folders/check/undo/{move_id}")
def folders_undo(move_id: int):
    try:
        if restructure.busy():
            raise ValueError("Ein Sammelumzug läuft schon")
        return restructure.undo(move_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except (ValueError, OSError, httpx.HTTPError) as exc:
        raise HTTPException(409, str(exc))


@app.post("/api/asin/{book_id}/{action}")
def asin_action(book_id: int, action: str):
    if action not in ("apply", "dismiss", "undo"):
        raise HTTPException(404, "Unbekannte Aktion")
    try:
        if action == "dismiss":
            asinmatch.dismiss(book_id)
            return {"text": "Vorhandene ASIN bleibt"}
        return {"text": asinmatch.apply(book_id) if action == "apply" else asinmatch.undo(book_id)}
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.get("/api/upgrade")
def upgrade_overview():
    """Bücher im Bestand mit schwacher Datenrate oder zu kurz, mit dem Stand der Suche nach einer besseren Fassung."""
    return _upgrade_tr(upgrade.overview())


def _upgrade_tr(ov: dict) -> dict:
    for x in ov["items"]:
        x["reason_text"] = i18n.tr(x["reason_text"])
    return ov


class UpgradeSettings(BaseModel):
    kbps: int


@app.post("/api/upgrade/settings")
def upgrade_settings(body: UpgradeSettings):
    if not 8 <= body.kbps <= 256:
        raise HTTPException(400, "Die Schwelle muss zwischen 8 und 256 kbit/s liegen")
    db.set_setting("upgrade_kbps", str(body.kbps))
    return _upgrade_tr(upgrade.overview())


@app.post("/api/upgrade/{book_id}")
def upgrade_book(book_id: int):
    """Für ein Buch jetzt eine bessere Fassung suchen (auch bei zu kurzen Büchern, die die Automatik auslässt)."""
    try:
        return upgrade.search_one(book_id, auto=False)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/books/{book_id}/integrity")
def integrity_check(book_id: int):
    """Ein Buch im Bestand sofort auf Lücken prüfen (liest alle Dateien, kann bei grossen Büchern eine Minute dauern)."""
    try:
        res = integrity.check_book(book_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    if res["state"] == "damaged":
        tasks.request("auto")
    return res


# ---------- Sicherheitsprüfung der Downloads ----------

@app.get("/api/preflight")
def preflight_view():
    from . import preflight
    return preflight.overview()


class PreflightMode(BaseModel):
    mode: str = Field(pattern="^(log|enforce)$")


@app.post("/api/preflight")
def preflight_set(body: PreflightMode):
    from . import preflight
    db.set_setting("preflight_mode", body.mode)
    return preflight.overview()


@app.get("/api/rss")
def rss_view():
    from . import rss
    return rss.overview()


class RssMode(BaseModel):
    mode: str = Field(pattern="^(off|log|on)$")


@app.post("/api/rss")
def rss_set(body: RssMode):
    from . import rss
    db.set_setting("rss_mode", body.mode)
    return rss.overview()


# ---------- Kapitelnamen von Audible ----------

@app.get("/api/chapters/names")
def chapter_names_view():
    return chapters.names_overview()


class ChapterNamesAuto(BaseModel):
    auto: bool


@app.post("/api/chapters/names")
def chapter_names_auto(body: ChapterNamesAuto):
    db.set_setting("auto_chapter_names", "1" if body.auto else "0")
    return chapters.names_overview()


@app.post("/api/chapters/names/{book_id}")
def chapter_names_apply(book_id: int):
    try:
        return {"message": chapters.apply_names(book_id)}
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.delete("/api/chapters/names/{book_id}")
def chapter_names_dismiss(book_id: int):
    chapters.dismiss_names(book_id)
    return {"ok": True}


# ---------- Probleme melden ----------

class ReportIn(BaseModel):
    reason: str = Field(max_length=20)
    note: str = Field(default="", max_length=1000)
    position: float | None = Field(default=None, ge=0, le=10_000_000, allow_inf_nan=False)


@app.post("/api/books/{book_id}/report")
def report_create(book_id: int, body: ReportIn, request: Request):
    """Problem an einem Buch melden (alle Benutzer). Ersetzt eine eigene offene Meldung zum selben Buch."""
    try:
        return {"id": reports.create(me(request)["id"], book_id, body.reason, body.note, body.position)}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/books/{book_id}/report")
def report_mine(book_id: int, request: Request):
    return {"report": reports.mine(me(request)["id"], book_id), "reasons": [{"key": k, "label": v} for k, v in reports.REASONS.items()]}


class NoteIn(BaseModel):
    time: float = Field(ge=0, le=10_000_000, allow_inf_nan=False)
    quote: str = Field(default="", max_length=4000)
    text: str = Field(default="", max_length=4000)


@app.post("/api/player/book/{book_id}/notes")
def note_add(book_id: int, body: NoteIn, request: Request):
    """Notiz an einer Stelle (aus dem Mitlesen): Zitat, eigener Text, Hörposition; dazu ein Lesezeichen in Audiobookshelf."""
    try:
        return notes.add(me(request)["id"], book_id, body.time, body.quote, body.text)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class TranslateIn(BaseModel):
    text: str
    target: str = "en"


@app.get("/api/player/translate")
def translate_state():
    return {"enabled": translate.enabled()}


@app.post("/api/player/translate")
def translate_text(body: TranslateIn, request: Request):
    """Satz oder Absatz aus dem Mitlesen in die Sprache der Oberfläche übersetzen."""
    try:
        return translate.translate(me(request)["id"], body.text, body.target)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/notes")
def note_overview(request: Request):
    return notes.overview(me(request)["id"])


@app.get("/api/notes/export")
def note_export(request: Request, book: int | None = None):
    md = notes.markdown(me(request)["id"], book)
    return Response(md, media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="abw-notizen.md"'})


class NoteText(BaseModel):
    text: str = Field(default="", max_length=4000)


@app.post("/api/notes/{note_id}")
def note_update(note_id: int, body: NoteText, request: Request):
    try:
        notes.update(me(request)["id"], note_id, body.text)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"ok": True}


@app.delete("/api/notes/{note_id}")
def note_delete(note_id: int, request: Request):
    try:
        notes.delete(me(request)["id"], note_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"ok": True}


@app.get("/api/me/progress/export")
def progress_export(request: Request):
    """Sicherung aller Hörstände und Lesezeichen als JSON-Datei."""
    data = _abs_call(progress_backup.export, me(request)["id"])
    day = datetime.now().strftime("%Y-%m-%d")
    return Response(json.dumps(data, ensure_ascii=False), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="abw-hoerstaende-{day}.json"'})


class ProgressRestore(BaseModel):
    data: dict
    apply: bool = False
    only: list[int] | None = Field(default=None, max_length=20000)


@app.post("/api/me/progress/restore")
def progress_restore(body: ProgressRestore, request: Request):
    """Vorschau oder Übernahme einer Sicherung: nur Stände, die neuer sind als in Audiobookshelf."""
    try:
        return _abs_call(progress_backup.restore, me(request)["id"], body.data, body.apply, body.only)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/reports")
def report_list(state: str = "open"):
    return {"count": reports.count(), "items": reports.listing(state)}


class ReportDone(BaseModel):
    state: str = Field(max_length=10)
    answer: str = Field(default="", max_length=500)


@app.post("/api/reports/{report_id}")
def report_resolve(report_id: int, body: ReportDone, request: Request):
    try:
        reports.resolve(report_id, body.state, me(request)["id"], body.answer)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"ok": True, "count": reports.count()}


# ---------- E-Books ----------

@app.post("/api/books/{book_id}/ebook")
def ebook_request(book_id: int):
    """EPUB zu einem vorhandenen Hörbuch auf Usenet suchen und den besten sicheren Treffer laden."""
    try:
        return ebook.request_quick(book_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc))


@app.get("/api/books/{book_id}/ebook/search")
def ebook_search(book_id: int):
    """Alle EPUB-Treffer aller Quellen zum Auswählen von Hand."""
    try:
        return ebook.guided(book_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc))


@app.get("/api/books/{book_id}/ebook/search/plan")
def ebook_search_plan(book_id: int):
    try:
        return ebook.guided_plan(book_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc))


@app.get("/api/books/{book_id}/ebook/search/source/{key}")
def ebook_search_source(book_id: int, key: str, final: int = 0):
    try:
        return ebook.guided_source(book_id, key, final=bool(final))
    except LookupError as exc:
        raise HTTPException(404, str(exc))


@app.post("/api/books/{book_id}/ebook/grab")
def ebook_grab(book_id: int, body: Grab):
    try:
        return ebook.grab(book_id, body.model_dump(exclude={"retry"}))
    except (ValueError, LookupError) as exc:
        raise HTTPException(409, str(exc))
    except Exception as exc:
        raise HTTPException(502, f"Der Download liess sich nicht starten: {exc}")


@app.post("/api/series/{sid}/ebooks")
def ebook_request_series(sid: int):
    return {"total": ebook.request_series(sid)}


@app.get("/api/ebooks")
def ebook_missing(request: Request):
    """Hörbücher im Bestand ohne E-Book, zuletzt hinzugefügte zuerst. no_ebook: es gibt keines, sucht ABW nicht."""
    uid = me(request)["id"]
    eb, out, have = ebook.states(), [], 0

    def add(b, series_id, series, link):
        nonlocal have
        if not b["owned"]:
            return
        if b["epub"]:
            have += 1
            return
        out.append({"id": b["id"], "series_id": series_id, "series": series, "link": link, "lang": b["lang"], "sequence": b["sequence"] if series_id else None,
                    "title": titles.display(b["title"], series) if series_id else b["title"], "author": abs_mod.primary_author(b["author"]),
                    "cover": cover_of(b), "added_at": b["added_at"], "state": "owned", "epub": False, "no_ebook": bool(b["no_ebook"]), "ebook": eb.get(b["id"]),
                    "original": originals.is_original(b["publisher"])})
    for s in load(uid).values():
        for e in s["editions"]:
            for b in e["_books"]:
                add(b, s["id"], e["name"], f"/serie/{s['id']}")
    off = hidden_for(uid)[1]
    for b in db.conn().execute("SELECT * FROM book WHERE edition_id IS NULL AND owned=1").fetchall():
        if b["id"] not in off:
            author = abs_mod.primary_author(b["author"] or "") or "Unbekannt"
            add(b, None, None, f"/einzelbuecher/{db.norm(author) or 'unbekannt'}")
    return {"have": have, "items": sorted(out, key=lambda x: x["added_at"] or "", reverse=True), "originals": originals.status()}


@app.post("/api/ebooks/originals")
def ebook_originals():
    """Bei Audible nachfragen, welche Hörbücher ohne E-Book «Audible Originals» sind (im Hintergrund)."""
    return originals.start()


class EbookNone(BaseModel):
    ids: list[int]
    none: bool = True


@app.post("/api/ebooks/none")
def ebook_none(body: EbookNone):
    """«Kein E-Book vorhanden» setzen oder aufheben."""
    return {"changed": ebook.set_none(body.ids[:5000], body.none)}


# ---------- Umwandlung, Kapitel, Meldungen ----------

@app.get("/api/convert")
def convert_overview():
    return {**convert.overview(), "chapters": chapters.overview()}


@app.get("/api/books/{book_id}/convert")
def convert_plan(book_id: int):
    try:
        book, _ = search.book_ctx(book_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    return convert.plan(book)


_convert_lock = __import__("threading").Lock()


@app.post("/api/books/{book_id}/convert")
def convert_start(book_id: int):
    """Ein einzelnes Buch sofort umwandeln (läuft im Hintergrund, eines nach dem anderen)."""
    def work():
        with _convert_lock:
            try:
                convert.run_job(book_id)
            except Exception:
                pass  # steht mit Grund in der Auftragsliste
    __import__("threading").Thread(target=work, daemon=True).start()
    return {"ok": True}


@app.post("/api/convert/purge")
def convert_purge():
    try:
        return convert.purge(cleanup.library_keep_days())
    except OSError as exc:
        raise HTTPException(409, f"Löschen nicht möglich: {exc}")


class LibraryTrashSettings(BaseModel):
    keep_days: int | None = None
    auto_purge: bool | None = None


@app.post("/api/convert/trash/settings")
def library_trash_settings(body: LibraryTrashSettings):
    """Papierkorb der Bibliothek: Frist und automatisches Leeren, getrennt vom Papierkorb der Downloads."""
    if body.keep_days is not None:
        if not 1 <= body.keep_days <= cleanup.MAX_KEEP_DAYS:
            raise HTTPException(400, "Ungültige Frist")
        db.set_setting("library_trash_keep_days", str(body.keep_days))
    if body.auto_purge is not None:
        db.set_setting("auto_library_trash_purge", "1" if body.auto_purge else "0")
    return {"ok": True}


@app.post("/api/notify/test")
def notify_test():
    if not notify.any_configured():
        raise HTTPException(409, "Weder ntfy noch Webhook ist eingerichtet")
    if not notify.send("AudioBook Wizarrd", "Testmeldung: Die Benachrichtigungen funktionieren.", "/", "mage", force=True):
        raise HTTPException(502, "Die Meldung wurde nicht angenommen. Stimmen Thema, Token oder Webhook-Adresse?")
    return {"ok": True, "enabled": db.setting("notify") == "1"}  # der Test geht auch bei ausgeschaltetem Schalter hinaus


# ---------- Aufräumen ----------

@app.get("/api/cleanup")
def cleanup_overview():
    return {"candidates": cleanup.candidates(), "trash": cleanup.trash(), "keep_days": cleanup.keep_days(),
            "max_keep_days": cleanup.MAX_KEEP_DAYS, "auto_purge": db.stored("auto_trash_purge") == "1"}


class CleanupSettings(BaseModel):
    keep_days: int | None = None
    auto_purge: bool | None = None


@app.post("/api/cleanup/settings")
def cleanup_settings(body: CleanupSettings):
    if body.keep_days is not None:
        if not 0 <= body.keep_days <= cleanup.MAX_KEEP_DAYS:
            raise HTTPException(400, "Ungültige Frist")
        db.set_setting("trash_keep_days", str(body.keep_days))
    if body.auto_purge is not None:
        db.set_setting("auto_trash_purge", "1" if body.auto_purge else "0")
    return cleanup_overview()


class CleanupRun(BaseModel):
    markers: list[str] | None = None


@app.post("/api/cleanup/run")
def cleanup_run(body: CleanupRun):
    try:
        return cleanup.run(body.markers)
    except OSError as exc:
        raise HTTPException(409, f"Verschieben nicht möglich: {exc}")


class CleanupPurge(BaseModel):
    all: bool = False


@app.post("/api/cleanup/purge")
def cleanup_purge(body: CleanupPurge | None = None):
    """Ohne Angabe nur, was älter als die Frist ist; mit «all» den ganzen Papierkorb."""
    try:
        return cleanup.purge(0 if body and body.all else cleanup.keep_days())
    except OSError as exc:
        raise HTTPException(409, f"Löschen nicht möglich: {exc}")


# ---------- Autoren ----------

@app.get("/api/authors")
def authors_view(request: Request):
    return authors(me(request)["id"])


def authors(user_id: int | None = None) -> list[dict]:
    c = db.conn()
    data = load(user_id)
    hide_b = hidden_for(user_id)[1]
    out: dict[str, dict] = {}
    weight = series_weights(c)
    for b in c.execute("SELECT b.id, b.author, b.lang, b.edition_id, b.runtime_min, e.series_id FROM book b LEFT JOIN edition e ON e.id=b.edition_id"
                       " WHERE b.owned=1 AND b.author IS NOT NULL"):
        if b["id"] in hide_b:
            continue
        name = abs_mod.primary_author(b["author"])
        a = out.setdefault(db.norm(name), {"key": db.norm(name), "name": name, **dict.fromkeys(config.CONTENT_LANGS, 0), "minutes": 0, "series": []})
        a[b["lang"]] += 1
        a["minutes"] += (b["runtime_min"] or 0) / weight.get(b["series_id"], 1)
    # Autoren hinzugefügter Bücher und Serien ohne Bestand gehören auch dazu (Fehler 20.11.: Biges Jonasson fehlte)
    for r in c.execute("SELECT id, author FROM book WHERE wanted IS NOT NULL AND owned=0 AND author IS NOT NULL"):
        if r["id"] in hide_b:
            continue
        name = abs_mod.primary_author(r["author"])
        out.setdefault(db.norm(name), {"key": db.norm(name), "name": name, **dict.fromkeys(config.CONTENT_LANGS, 0), "minutes": 0, "series": []})
    for s in data.values():
        if s["author"] and db.norm(s["author"]) not in out:
            out[db.norm(s["author"])] = {"key": db.norm(s["author"]), "name": s["author"], **dict.fromkeys(config.CONTENT_LANGS, 0), "minutes": 0, "series": []}
        a = out.get(db.norm(s["author"]))
        if a:
            a["series"].append({"id": s["id"], "name": s["name"], "cover": s["cover"], "owned": s["owned"], "primary": s["primary"]})
    more = Counter(r["author_norm"] for r in c.execute(
        "SELECT author_norm FROM author_catalog WHERE series_asin NOT IN (SELECT audible_asin FROM edition WHERE audible_asin IS NOT NULL)"))
    res = []
    for a in out.values():
        if not a["key"]:
            continue
        a["series"].sort(key=lambda x: -x["owned"])
        a["series_count"] = len(a["series"])
        a["more_series"] = more.get(a["key"], 0)
        a["hours"] = round(a.pop("minutes") / 60)
        a["series"] = a["series"][:3]
        res.append(a)
    return sorted(res, key=lambda a: -sum(a[lang] for lang in config.CONTENT_LANGS))


@app.get("/api/authors/duplicates")
def author_duplicates():
    return authors_mod.suggestions()


class AuthorMerge(BaseModel):
    into: str  # Schlüssel des Autors, unter dem künftig geführt wird


@app.post("/api/authors/{key}/merge")
def author_merge(key: str, body: AuthorMerge):
    alias_name, target = authors_mod.raw_name(key), authors_mod.raw_name(body.into)
    if not alias_name or not target:
        raise HTTPException(404, "Autor nicht gefunden")
    target = abs_mod.primary_author(target)  # Ziel ist selbst zusammengeführt: auf dessen Namen
    try:
        authors_mod.merge(key, alias_name, target)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    tasks.request("authors")
    return {"key": db.norm(target), "name": target}


@app.delete("/api/authors/alias/{alias_key}")
def author_split(alias_key: str):
    if not authors_mod.split(alias_key):
        raise HTTPException(404, "Keine zusammengeführte Schreibweise")
    tasks.request("authors")
    return {"ok": True}


@app.get("/api/authors/{key}")
def author_detail(key: str, request: Request):
    c = db.conn()
    data = load(me(request)["id"])
    prog = progress_of(me(request)["id"])
    mine = [public(s) for s in data.values() if db.norm(s["author"]) == key]
    if not mine and not c.execute("SELECT 1 FROM author_catalog WHERE author_norm=?", (key,)).fetchone():
        # Autor nur eines hinzugefügten Einzelbuchs
        if not any(db.norm(abs_mod.primary_author(r["author"])) == key for r in c.execute("SELECT author FROM book WHERE edition_id IS NULL AND author IS NOT NULL")):
            raise HTTPException(404, "Autor nicht gefunden")
    linked = {r["audible_asin"]: r["series_id"] for r in c.execute("SELECT audible_asin, series_id FROM edition WHERE audible_asin IS NOT NULL")}
    watch = {r["asin"] for r in c.execute("SELECT asin FROM watchlist")}
    catalog = [{**dict(r), "series_id": linked.get(r["series_asin"]) if linked.get(r["series_asin"]) in data else None, "watched": r["series_asin"] in watch}
               for r in c.execute("SELECT * FROM author_catalog WHERE author_norm=? ORDER BY book_count DESC", (key,))]
    hide_b = hidden_for(me(request)["id"])[1]
    singles = [{"id": b["id"], "title": b["title"], "lang": b["lang"], "cover": cover_of(b), "runtime_min": b["runtime_min"],
                "finished": prog.get(b["id"], (None, False))[1], "progress": prog.get(b["id"], (None, False))[0], "owned": bool(b["owned"])}
               for b in c.execute("SELECT * FROM book WHERE (owned=1 OR wanted IS NOT NULL) AND edition_id IS NULL AND author IS NOT NULL ORDER BY title")
               if db.norm(abs_mod.primary_author(b["author"])) == key and b["id"] not in hide_b]
    name = mine[0]["author"] if mine else next((abs_mod.primary_author(r["author"]) for r in c.execute("SELECT author FROM book WHERE author IS NOT NULL")
                                                if db.norm(abs_mod.primary_author(r["author"])) == key), key)
    fetched = c.execute("SELECT MIN(fetched_at) f FROM author_fetch WHERE author_norm=?", (key,)).fetchone()["f"]
    return {"key": key, "name": name, "series": sorted(mine, key=lambda s: -s["owned"]), "catalog": catalog,
            "singles": singles, "catalog_fetched": fetched,
            "aliases": [{"key": db.norm(n), "name": n} for n in authors_mod.names_of(key)]}


# ---------- Entdecken, Merkliste, Kalender ----------

_PROMO = re.compile(r"\bbook club\b|^\s*read with jenna|^\s*a (?:novel|memoir)\s*$", re.I)
_SERIES_NO = re.compile(r"^\s*(.+?),\s*(?:book|band|volume|livre|tome)\s*\d+\s*$", re.I)


def _same_title(title: str | None) -> str:
    """Titel ohne Zusätze in Klammern («(Unabridged)»), ohne Werbezusätze («: Oprah's Book Club», «: A Novel») und ohne
    angehängte Reihenangabe («: Serie, Book 2»). Andere Untertitel zählen mit, sonst gelten verschiedene Bände als gleich."""
    t = re.sub(r"[\[(][^\])]*[\])]", " ", title or "").strip()
    while m := re.match(r"^(.+)(?::| - )\s*([^:]+)$", t):
        head, tail = m.group(1).strip(), m.group(2)
        series = _SERIES_NO.match(tail)
        # «Serie: Serie, Book 2» bliebe sonst als blosser Serienname übrig und träfe jeden Band
        if not (_PROMO.search(tail) or (series and db.norm(series.group(1)) != db.norm(head))):
            break
        t = head
    return db.norm(t)


def _annotate(items: list[dict], user_id: int | None = None) -> list[dict]:
    """Bestand, Serie, Merkliste und ob der Benutzer den Titel schon fertig gehört hat."""
    c = db.conn()
    asins, titles = foryou.finished(user_id)
    owned = {r["asin"] for r in c.execute("SELECT asin FROM book WHERE owned=1 AND asin IS NOT NULL")}
    # Auch eine andere Ausgabe (andere ASIN) zählt: gleicher voller Titel und gleicher Hauptautor in derselben Sprache
    have = {(_same_title(r["title"]), db.norm(abs_mod.primary_author(r["author"])), r["lang"])
            for r in c.execute("SELECT title, author, lang FROM book WHERE owned=1 AND title IS NOT NULL AND author IS NOT NULL")}
    linked = {r["audible_asin"]: r["series_id"] for r in c.execute("SELECT audible_asin, series_id FROM edition WHERE audible_asin IS NOT NULL")}
    watch = {r["asin"] for r in c.execute("SELECT asin FROM watchlist")}
    return [{**i, "in_library": i["asin"] in owned or (_same_title(i.get("title")), db.norm(abs_mod.primary_author(i.get("author") or "")), i.get("lang")) in have,
             "series_id": linked.get(i.get("series_asin")),
             "watched": i["asin"] in watch or bool(i.get("series_asin") and i["series_asin"] in watch),
             "heard": i["asin"] in asins or (foryou._head(i.get("title") or ""), db.norm(abs_mod.primary_author(i.get("author") or ""))) in titles}
            for i in items]


@app.get("/api/discover/charts")
def discover_charts(request: Request, kind: str, lang: str, cat: str = "", year: int | None = None):
    """Topliste mit Genre- und Jahresauswahl: Bestseller, Meistgehörtes, Neues und Bestenlisten."""
    try:
        out = charts.get(kind, lang, cat, year)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    except Exception as exc:
        raise HTTPException(502, f"Die Liste ist gerade nicht erreichbar: {exc}"[:300])
    items = [dict(i) for i in out["items"]]
    foryou.fill_series_info(items)
    uid = me(request)["id"]
    return {**out, "items": foryou.mark_fit(_annotate(items, uid), uid)}


@app.get("/api/discover/{kind}/{lang}")
def discover(kind: str, lang: str, request: Request):
    """Toplisten von Audible; jeder Titel trägt, wie gut er zu den Genres des Benutzers passt."""
    if kind not in audible.LISTS or lang not in config.CONTENT_LANGS:
        raise HTTPException(404, "Liste nicht vorhanden")
    try:
        items = [dict(i) for i in audible.discover(kind, lang)]
        foryou.fill_series_info(items)  # Bandzahl und Gesamtlaufzeit der Serie
        return foryou.mark_fit(_annotate(items, me(request)["id"]), me(request)["id"])
    except Exception as exc:
        raise HTTPException(502, f"Audible ist gerade nicht erreichbar: {exc}")


# ---------- Bewertungen ----------

class Rate(BaseModel):
    stars: int | None = None  # None = «nicht bewerten»
    narrator: int | None = Field(default=None, ge=1, le=5)  # ältere Oberflächen: Sterne für den Sprecher zusammen mit dem Buch


def _old_narrator(user_id: int, book_id: int, body: Rate) -> None:
    """Sprechersterne aus einer Oberfläche vor 0.27 (etwa aus der Warteschlange der App) dem Sprecher zuordnen."""
    b = db.conn().execute("SELECT narrator FROM book WHERE id=?", (book_id,)).fetchone()
    if body.narrator and b and (names := voices.names(b["narrator"])):
        voices.answer(user_id, names[0], stars=body.narrator, book_id=book_id)


class VoiceAnswer(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    stars: int | None = Field(default=None, ge=1, le=5)
    clear: bool = False  # Wertung zurücknehmen
    book_id: int | None = None  # Antwort auf die Frage nach diesem Buch, auch ohne Wertung («Jetzt nicht»)
    muted: bool | None = None
    follow: bool | None = None


@app.get("/api/ratings/narrators")
def ratings_narrators(request: Request):
    uid = me(request)["id"]
    hide = hidden_for(uid)[1]
    return {**voices.overview(uid, hide), "questions": voices.questions(uid, hide)}


@app.post("/api/ratings/narrator")
def ratings_narrator(body: VoiceAnswer, request: Request):
    uid = me(request)["id"]
    if body.book_id is not None and body.book_id in hidden_for(uid)[1]:
        raise HTTPException(404, "Nicht gefunden")
    try:
        voices.answer(uid, body.name, stars=body.stars, clear=body.clear, book_id=body.book_id, muted=body.muted)
        if body.follow is not None:
            _follow_voice(uid, body.name, body.follow)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    return {"ok": True}


def _follow_voice(uid: int, name: str, on: bool) -> None:
    """Folgen oder nicht mehr folgen, auch wenn der Name früher anders geschrieben markiert wurde."""
    old = [n for n in notifications.follows(uid)["narrators"] if db.norm(n) == db.norm(name)]
    if on and not old:
        notifications.follow(uid, "narrator", name, True)
        tasks.request("narrators")
    elif not on:
        for n in old:
            notifications.follow(uid, "narrator", n, False)


@app.get("/api/player/book/{book_id}/voice")
def player_voice(book_id: int, request: Request):
    """Nach welchen Sprechern nach diesem Buch zu fragen ist."""
    uid = me(request)["id"]
    follows = {db.norm(n) for n in notifications.follows(uid)["narrators"]}
    return [{**q, "followed": db.norm(q["name"]) in follows} for q in voices.due(uid, book_id)]


@app.get("/api/discover/narrators")
def discover_narrators(request: Request):
    """Noch nicht gehörte Titel mit den Lieblingsstimmen des Benutzers."""
    uid = me(request)["id"]
    out = voices.popular(uid, hidden_for(uid)[1])
    return {"voices": [{**v, "items": _annotate(v["items"], uid)} for v in out["voices"]], "ensembles": _annotate(out["ensembles"], uid)}


@app.get("/api/discover/sample")
def discover_sample(asin: str, lang: str):
    try:
        url = voices.sample(lang, asin)
    except Exception as exc:
        raise HTTPException(502, f"Audible ist gerade nicht erreichbar: {exc}")
    if not url:
        raise HTTPException(404, "Zu diesem Titel gibt es keine Hörprobe")
    return {"url": url}


@app.get("/api/ratings/count")
def ratings_count(request: Request):
    return {"open": ratings.open_count(me(request)["id"])}


@app.get("/api/ratings/open")
def ratings_open(request: Request):
    return ratings.open_list(me(request)["id"])


@app.get("/api/ratings/mine")
def ratings_mine(request: Request):
    return ratings.mine(me(request)["id"])


@app.get("/api/ratings/tags")
def ratings_tags(request: Request):
    try:
        return ratings.top_by_tag(me(request)["id"])
    except Exception as exc:
        raise HTTPException(502, f"Audible ist gerade nicht erreichbar: {exc}")


@app.get("/api/ratings/stats")
def ratings_stats(request: Request, scope: str = "me"):
    return ratings.stats(me(request)["id"], everyone=scope == "all", hide=hidden_for(me(request)["id"])[1])


@app.post("/api/ratings/book/{book_id}")
def ratings_set(book_id: int, body: Rate, request: Request):
    try:
        ratings.set_rating(me(request)["id"], book_id, body.stars)
        _old_narrator(me(request)["id"], book_id, body)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    return {"ok": True}


class Mark(BaseModel):
    finished: bool


class PlayerStart(BaseModel):
    book_id: int


class PlayerTime(BaseModel):
    currentTime: float = Field(default=0, ge=0, le=10_000_000, allow_inf_nan=False)
    timeListened: float = Field(default=0, ge=0, le=86_400, allow_inf_nan=False)


PLAYER_KEYS = {"skipBack", "skipForward", "rewind", "autoNext", "sleepMinutes", "smartFrom", "smartTo", "fade", "tone", "shake", "repeat", "night"}


@app.get("/api/journal")
def journal_list():
    return journal.batches()


@app.get("/api/journal/{batch_id}")
def journal_items(batch_id: int):
    return journal.items(batch_id)


@app.post("/api/journal/{batch_id}/undo")
def journal_undo(batch_id: int):
    try:
        return journal.undo(batch_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.get("/api/gaps")
def gaps_overview():
    return gaps.overview()


@app.get("/api/gaps/{kind}")
def gaps_items(kind: str):
    try:
        return gaps.items(kind)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from None


class GapFill(BaseModel):
    ids: list[int]


@app.delete("/api/books/{book_id}")
def book_remove(book_id: int):
    """Fehlendes Einzelbuch aus ABW entfernen (nur Administratoren)."""
    try:
        library.remove_book(book_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return {"ok": True}


@app.post("/api/gaps/fill")
def gaps_fill(body: GapFill):
    try:
        return gaps.start_fill(body.ids)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from None


@app.get("/api/shelves")
def shelves_list(request: Request):
    return shelves.listing(me(request)["id"])


@app.post("/api/shelves/preview")
def shelves_preview(body: dict, request: Request):
    try:
        return shelves.preview(me(request)["id"], body)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.post("/api/shelves/order")
def shelves_order(body: dict, request: Request):
    shelves.order(me(request)["id"], [int(x) for x in body.get("ids") or []])
    return shelves_list(request)


@app.post("/api/shelves")
def shelves_create(body: dict, request: Request):
    try:
        shelves.save(me(request)["id"], body)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    return shelves_list(request)


@app.put("/api/shelves/{shelf_id}")
def shelves_update(shelf_id: int, body: dict, request: Request):
    try:
        shelves.save(me(request)["id"], body, shelf_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None
    return shelves_list(request)


@app.delete("/api/shelves/{shelf_id}")
def shelves_delete(shelf_id: int, request: Request):
    shelves.delete(me(request)["id"], shelf_id)
    return shelves_list(request)


class GoalIn(BaseModel):
    target: str  # JJJJ-MM-TT


@app.get("/api/goals")
def goals_list(request: Request):
    uid = me(request)["id"]
    return {"show": goals.shown(uid), "goals": goals.status(uid)}


@app.put("/api/goals/{kind}/{ref}")
def goals_put(kind: str, ref: int, body: GoalIn, request: Request):
    try:
        goals.put(me(request)["id"], kind, ref, body.target)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    return goals_list(request)


@app.delete("/api/goals/{kind}/{ref}")
def goals_delete(kind: str, ref: int, request: Request):
    goals.remove(me(request)["id"], kind, ref)
    return goals_list(request)


@app.put("/api/player/settings")
def player_settings_set(body: dict, request: Request):
    """Player-Einstellungen gehören zum Konto, damit Browser, Tablet und App dieselben Werte haben.
    Gespeichert wird nur, was der Player kennt; die Oberfläche ergänzt fehlende Werte mit ihren Standards."""
    keep = {k: v for k, v in body.items() if k in PLAYER_KEYS and isinstance(v, (bool, int, float, dict))}
    raw = json.dumps(keep, ensure_ascii=False)
    if len(raw) > 4000:
        raise HTTPException(400, "Zu viele Daten")
    uid = me(request)["id"]
    if not db.conn().execute("UPDATE user SET player_settings=? WHERE id=?", (raw, uid)).rowcount:
        db.set_setting("player_settings", raw)
    return {"player_settings": _player_settings(uid)}


@app.post("/api/player/start")
def player_start(body: PlayerStart, request: Request):
    if not libraries.book_visible(libraries.allowed(me(request)), body.book_id):
        raise HTTPException(404, "Nicht gefunden")
    try:
        return player.start(me(request)["id"], body.book_id, request.headers)
    except listened.NeedLogin as exc:
        raise HTTPException(409, str(exc)) from exc
    except (ConnectionError, httpx.HTTPError) as exc:
        raise HTTPException(503, "Audiobookshelf nicht erreichbar") from exc


@app.get("/api/player/session/{session_id}/track/{index}")
def player_track(session_id: str, index: int, request: Request):
    player.safe_id(session_id)
    if index < 0 or index > 100000:
        raise HTTPException(404, "Audiotrack nicht gefunden")
    range_header = request.headers.get("range")
    if range_header and (len(range_header) > 100 or not re.fullmatch(r"bytes=\d+-\d*|bytes=-\d+", range_header)):
        raise HTTPException(400, "Ungültiger Byte-Bereich")
    try:
        http = listened._client_for(me(request)["id"])
        try:
            session = player.checked_session(http, session_id)
            if session.get("playMethod") != 0 or index not in [t.get("index") for t in session.get("audioTracks", [])]:
                raise HTTPException(404, "Audiotrack nicht gefunden")
            req = http.build_request("GET", f"/public/session/{session_id}/track/{index}",
                                     headers={"Range": range_header} if range_header else {})
            upstream = http.send(req, stream=True)
            if upstream.status_code not in (200, 206, 416):
                upstream.close()
                raise HTTPException(502, "Audiotrack nicht verfügbar")
        except BaseException:
            http.close()
            raise
    except listened.NeedLogin as exc:
        raise HTTPException(409, str(exc)) from exc
    except (ConnectionError, httpx.HTTPError) as exc:
        raise HTTPException(503, "Audiobookshelf nicht erreichbar") from exc

    def chunks():
        try:
            yield from upstream.iter_bytes(chunk_size=64 * 1024)
        finally:
            upstream.close()
            http.close()

    allowed = ("content-type", "content-length", "content-range", "accept-ranges")
    headers = {k: upstream.headers[k] for k in allowed if k in upstream.headers}
    return StreamingResponse(chunks(), status_code=upstream.status_code, headers=headers)


@app.post("/api/player/session/{session_id}/sync")
def player_sync(session_id: str, body: PlayerTime, request: Request):
    return _player_command(request, session_id, "sync", body)


@app.post("/api/player/session/{session_id}/close")
def player_close(session_id: str, body: PlayerTime, request: Request):
    return _player_command(request, session_id, "close", body)


def _player_command(request: Request, session_id: str, action: str, body: PlayerTime):
    player.safe_id(session_id)
    try:
        player.command(me(request)["id"], session_id, action, body.model_dump())
    except listened.NeedLogin as exc:
        raise HTTPException(409, str(exc)) from exc
    except (ConnectionError, httpx.HTTPError) as exc:
        raise HTTPException(503, "Audiobookshelf nicht erreichbar") from exc
    return {"ok": True}


def _abs_call(fn, *args):
    """Aufruf mit der Audiobookshelf-Sitzung des Benutzers, Fehler als verständliche Antwort."""
    try:
        return fn(*args)
    except listened.NeedLogin as exc:
        raise HTTPException(409, str(exc)) from exc
    except (ConnectionError, httpx.HTTPError) as exc:
        raise HTTPException(503, "Audiobookshelf nicht erreichbar") from exc


class PlayerBookmark(BaseModel):
    time: float = Field(ge=0, le=10_000_000, allow_inf_nan=False)
    title: str = Field(default="", max_length=200)


class PlayerShare(BaseModel):
    book_id: int
    start: float = Field(ge=0, le=10_000_000, allow_inf_nan=False)
    seconds: int = Field(ge=5, le=player.SHARE_MAX)


@app.get("/api/player/book/{book_id}")
def player_book(book_id: int, request: Request):
    return _abs_call(player.info, me(request)["id"], book_id)


@app.get("/api/player/book/{book_id}/ebook-text")
def player_ebook_text(book_id: int, request: Request):
    """Text des EPUB für das Mitlesen in der App, gepackt (ganze Bücher sind einige MB gross)."""
    me(request)
    data = json.dumps(readalong.book_text(book_id), ensure_ascii=False, separators=(",", ":")).encode()
    if "gzip" in (request.headers.get("accept-encoding") or ""):
        return Response(gzip.compress(data, 6), media_type="application/json", headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
    return Response(data, media_type="application/json")


@app.get("/api/player/book/{book_id}/sessions")
def player_sessions(book_id: int, request: Request):
    """Verlauf im Player und Frage am Morgen «Eingeschlafen?»: Hörsitzungen mit Anfang und Ende."""
    return {"sessions": _abs_call(player.sessions, me(request)["id"], book_id)}


@app.get("/api/player/shelf")
def player_shelf(request: Request):
    """Listen für Android Auto in der App: Weiterhören und Als Nächstes."""
    return player.shelf(me(request)["id"])


@app.get("/api/player/book/{book_id}/queue")
def player_queue(book_id: int, request: Request):
    """«Als Nächstes» im Player: weitere Bände derselben Serie, danach die anderen Serien von «To Read»."""
    return {"next": player.queue(me(request)["id"], book_id)}


@app.post("/api/player/book/{book_id}/bookmarks")
def player_bookmark_add(book_id: int, body: PlayerBookmark, request: Request):
    _abs_call(player.add_bookmark, me(request)["id"], book_id, body.time, body.title)
    return {"ok": True}


@app.delete("/api/player/book/{book_id}/bookmarks/{time}")
def player_bookmark_delete(book_id: int, time: int, request: Request):
    _abs_call(player.delete_bookmark, me(request)["id"], book_id, time)
    return {"ok": True}


@app.post("/api/player/book/{book_id}/finished")
def player_finished(book_id: int, request: Request):
    """Nach dem Buchende: Stand übernehmen, nächstes Buch nennen."""
    return _abs_call(player.finished, me(request)["id"], book_id)


@app.post("/api/player/book/{book_id}/rate")
def player_rate(book_id: int, body: Rate, request: Request):
    _abs_call(player.rate, me(request)["id"], book_id, body.stars)
    _old_narrator(me(request)["id"], book_id, body)
    return {"ok": True}


class PlayerOffline(BaseModel):
    session: str = Field(min_length=20, max_length=44)
    startTime: float = Field(default=0, ge=0, le=10_000_000, allow_inf_nan=False)
    currentTime: float = Field(ge=0, le=10_000_000, allow_inf_nan=False)
    timeListened: float = Field(default=0, ge=0, le=7 * 86_400, allow_inf_nan=False)
    startedAt: int = Field(ge=1_500_000_000_000, le=4_000_000_000_000)
    updatedAt: int = Field(ge=1_500_000_000_000, le=4_000_000_000_000)
    finished: bool = False


@app.get("/api/player/offline/plan")
def player_offline_plan(request: Request, current: int | None = None, have: str = ""):
    """Android-App: welche Bücher sie für offline bereithält (aktuelles Buch, nächste Bände, nächste Serie)."""
    if len(have) > 4000 or not re.fullmatch(r"(\d{1,9}(,\d{1,9})*)?", have):
        raise HTTPException(400, "Ungültige Liste")
    return player.offline_plan(me(request)["id"], current, [int(x) for x in have.split(",") if x])


@app.get("/api/player/book/{book_id}/download")
def player_download(book_id: int, request: Request):
    return _abs_call(player.download, me(request)["id"], book_id)


@app.get("/api/player/book/{book_id}/file/{index}")
def player_file(book_id: int, index: int, request: Request):
    """Eine Audiodatei zum Herunterladen, mit Byte-Bereichen, damit die App abgebrochene Downloads fortsetzt."""
    if index < 0 or index > 100000:
        raise HTTPException(404, "Audiotrack nicht gefunden")
    range_header = request.headers.get("range")
    if range_header and (len(range_header) > 100 or not re.fullmatch(r"bytes=\d+-\d*", range_header)):
        raise HTTPException(400, "Ungültiger Byte-Bereich")
    uid = me(request)["id"]
    path, mime, tag = _abs_call(player.file_source, uid, book_id, index)
    etag = f'"{tag}"'
    # Fortsetzen nur bei unveränderter Datei; sonst setzte der Download die neue Datei an den Anfang der alten
    if_match = request.headers.get("if-match")
    if if_match and if_match.strip() not in ("*", etag):
        raise HTTPException(412, "Datei hat sich geändert")
    if_range = request.headers.get("if-range")
    if range_header and if_range and if_range.strip() != etag:
        range_header = None
    try:
        http = listened._client_for(uid)
        try:
            upstream = http.send(http.build_request("GET", path, headers={"Range": range_header} if range_header else {}), stream=True)
            if upstream.status_code not in (200, 206, 416):
                upstream.close()
                raise HTTPException(502, "Audiodatei nicht verfügbar")
        except BaseException:
            http.close()
            raise
    except listened.NeedLogin as exc:
        raise HTTPException(409, str(exc)) from exc
    except (ConnectionError, httpx.HTTPError) as exc:
        raise HTTPException(503, "Audiobookshelf nicht erreichbar") from exc

    def chunks():
        try:
            yield from upstream.iter_bytes(chunk_size=256 * 1024)
        finally:
            upstream.close()
            http.close()

    headers = {k: upstream.headers[k] for k in ("content-length", "content-range", "accept-ranges") if k in upstream.headers}
    return StreamingResponse(chunks(), status_code=upstream.status_code, media_type=mime, headers=headers | {"etag": etag})


@app.post("/api/player/book/{book_id}/offline")
def player_offline(book_id: int, body: PlayerOffline, request: Request):
    """Offline gehörte Zeit und Position nachtragen, sobald die App wieder Netz hat."""
    _abs_call(player.offline_progress, me(request)["id"], book_id, body.model_dump(), request.headers)
    return {"ok": True}


@app.post("/api/player/share")
def player_share(body: PlayerShare, request: Request):
    return player.share_create(me(request)["id"], body.book_id, body.start, body.seconds)


@app.get("/api/player/share/{token}")
def player_share_info(token: str):
    return player.share_info(token)


@app.get("/api/player/share/{token}/audio")
def player_share_audio(token: str):
    try:
        path = player.share_audio(token)
    except (ConnectionError, httpx.HTTPError) as exc:
        raise HTTPException(503, "Audiobookshelf nicht erreichbar") from exc
    return FileResponse(path, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=3600"})


@app.get("/api/player/book/{book_id}/sample")
def player_sample(book_id: int):
    """30 Sekunden ab dem zweiten Kapitel, ohne Hörsitzung und ohne Spur im Hörverlauf."""
    try:
        path = player.sample(book_id)
    except (ConnectionError, httpx.HTTPError) as exc:
        raise HTTPException(503, "Audiobookshelf nicht erreichbar") from exc
    return FileResponse(path, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=3600"})


@app.get("/api/listened")
def listened_status(request: Request):
    return listened.status(me(request)["id"])


@app.post("/api/books/{book_id}/listened")
def listened_mark(book_id: int, body: Mark, request: Request):
    """Als gehört oder nicht gehört markieren, wird nach Audiobookshelf übertragen."""
    try:
        return listened.mark(me(request)["id"], book_id, body.finished)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except listened.NeedLogin as exc:
        raise HTTPException(409, str(exc))
    except (ConnectionError, httpx.HTTPError) as exc:
        raise HTTPException(503, f"Audiobookshelf hat den Hörstand nicht übernommen: {exc}")


@app.delete("/api/ratings/book/{book_id}")
def ratings_clear(book_id: int, request: Request):
    ratings.clear(me(request)["id"], book_id)
    return {"ok": True}


@app.post("/api/ratings/edition/{edition_id}")
def ratings_series(edition_id: int, body: Rate, request: Request):
    try:
        return {"rated": ratings.set_series(me(request)["id"], edition_id, body.stars)}
    except ValueError as exc:
        raise HTTPException(400, str(exc))


class ToRead(BaseModel):
    kind: str  # edition (ganze Serie) oder book
    id: int
    list: int | None = None  # ohne Angabe die Standardliste


class ToReadOrder(BaseModel):
    keys: list[str]
    list_id: int | None = None


@app.get("/api/toread")
def toread_overview(request: Request, list: int | None = None):
    """Eine Wiedergabeliste; ohne Angabe die aktuelle."""
    try:
        return toread.overview(me(request)["id"], list)
    except LookupError as exc:
        raise HTTPException(404, str(exc))


class PlayList(BaseModel):
    name: str | None = None
    std: bool | None = None  # nur einschalten; ausschalten geht, indem eine andere Liste Standard wird
    keep: bool | None = None
    timed: bool | None = None
    t_from: int | None = None
    t_to: int | None = None
    mirror: bool | None = None


def _lists(request: Request, do) -> dict:
    uid = me(request)["id"]
    try:
        do(uid)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    return lists.overview(uid)


@app.get("/api/lists")
def lists_overview(request: Request):
    return lists.overview(me(request)["id"])


@app.post("/api/lists")
def lists_create(body: PlayList, request: Request):
    new = []
    out = _lists(request, lambda uid: new.append(lists.create(uid, body.model_dump())))
    return {**out, "id": new[0]}


@app.post("/api/lists/seen")
def lists_seen(request: Request):
    """Hinweis auf Änderungen in Audiobookshelf gelesen."""
    return _lists(request, lambda uid: db.conn().execute("DELETE FROM playlist_note WHERE user_id=?", (uid,)))


@app.post("/api/lists/{list_id}/play")
def lists_play(list_id: int, request: Request):
    """Aus dieser Liste gestartet: Sie ist jetzt die aktuelle."""
    return _lists(request, lambda uid: lists.played(uid, list_id))


@app.patch("/api/lists/{list_id}")
def lists_update(list_id: int, body: PlayList, request: Request):
    out = _lists(request, lambda uid: lists.update(uid, list_id, body.model_dump()))
    listmirror.touch(me(request)["id"])
    return out


@app.delete("/api/lists/{list_id}")
def lists_delete(list_id: int, request: Request):
    out = _lists(request, lambda uid: lists.delete(uid, list_id))
    listmirror.touch(me(request)["id"])
    return out


@app.get("/api/toread/keys")
def toread_keys(request: Request):
    return toread.keys(me(request)["id"])


@app.get("/api/toread/asins")
def toread_asins(request: Request):
    return toread.asins(me(request)["id"])


class Recommend(BaseModel):
    book_id: int
    to: list[int]


class Decide(BaseModel):
    action: str  # top, bottom oder no
    list: int | None = None


@app.get("/api/toread/heard")
def toread_heard(request: Request):
    return toread.heard(me(request)["id"])


@app.get("/api/toread/users")
def toread_users(request: Request):
    return toread.users(me(request)["id"])


class RecRules(BaseModel):
    mode: str
    allow: list[list[int]] | None = None


@app.get("/api/recommend/rules")
def recommend_rules():
    return toread.rules()


@app.put("/api/recommend/rules")
def recommend_rules_save(body: RecRules):
    try:
        toread.set_rules(body.mode, body.allow)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return toread.rules()


@app.post("/api/toread/recommend")
def toread_recommend(body: Recommend, request: Request):
    try:
        return {"sent": toread.recommend(me(request)["id"], body.book_id, body.to)}
    except LookupError as exc:
        raise HTTPException(404, str(exc))


@app.post("/api/toread/rec/{key}")
def toread_rec_decide(key: str, body: Decide, request: Request):
    try:
        toread.decide_rec(me(request)["id"], key, body.action, body.list)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    return {"ok": True}


@app.post("/api/toread/suggest/{edition_id}")
def toread_suggest_decide(edition_id: int, body: Decide, request: Request):
    try:
        toread.decide_suggestion(me(request)["id"], edition_id, body.action, body.list)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    return {"ok": True}


@app.post("/api/toread")
def toread_add(body: ToRead, request: Request):
    try:
        return {"added": toread.add(me(request)["id"], body.kind, body.id, list_id=body.list)}
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except LookupError as exc:
        raise HTTPException(404, str(exc))


@app.delete("/api/toread/{kind}/{ref_id}")
def toread_remove(kind: str, ref_id: int, request: Request, list: int | None = None):
    """Von einer Liste nehmen; ohne Angabe von allen."""
    toread.remove(me(request)["id"], kind, ref_id, list_id=list)
    return {"ok": True}


@app.put("/api/toread/order")
def toread_order(body: ToReadOrder, request: Request):
    try:
        toread.reorder(me(request)["id"], body.keys, body.list_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    return {"ok": True}


@app.get("/api/discover/foryou")
def discover_foryou(request: Request):
    """Was Audible zu den zuletzt gehörten Büchern des angemeldeten Benutzers vorschlägt."""
    try:
        out = foryou.suggestions(me(request)["id"])
    except Exception as exc:
        raise HTTPException(502, f"Audible ist gerade nicht erreichbar: {exc}")
    return {**out, "items": _annotate(out["items"], me(request)["id"])}


@app.get("/api/discover/search")
def discover_search(request: Request, q: str = "", lang: str = "all"):
    """Freie Suche im Audible-Katalog; «all» fragt die Stores aller Sprachen in Gebrauch."""
    langs = tuple(config.LANGS) if lang == "all" else (lang,)
    if any(l not in config.CONTENT_LANGS for l in langs):
        raise HTTPException(404, "Sprache nicht vorhanden")
    try:
        found = [audible.search(q, l) for l in langs]
    except Exception as exc:
        raise HTTPException(502, f"Audible ist gerade nicht erreichbar: {exc}")
    # Bei beiden Sprachen abwechselnd mischen, damit die besten Treffer beider Marktplätze oben stehen
    out, seen = [], set()
    for i in range(max((len(f) for f in found), default=0)):
        for f in found:
            if i < len(f) and (f[i]["asin"], f[i]["lang"]) not in seen:
                seen.add((f[i]["asin"], f[i]["lang"]))
                out.append(dict(f[i]))
    foryou.fill_series_info(out)
    return _annotate(out, me(request)["id"])


@app.get("/api/discover/authors")
def discover_authors(request: Request):
    """Serien deiner meistgehörten Autoren, die noch nicht in der Bibliothek sind."""
    c = db.conn()
    weight = Counter()
    names = {}
    prog = progress_of(me(request)["id"])
    elsewhere = lists.elsewhere(me(request)["id"])  # nur über andere Listen gehört: zählt nicht als eigener Geschmack
    for b in c.execute("SELECT id, author FROM book WHERE owned=1 AND author IS NOT NULL"):
        n = abs_mod.primary_author(b["author"])
        names[db.norm(n)] = n
        weight[db.norm(n)] += 1 + 2 * (prog.get(b["id"], (None, False))[1] and b["id"] not in elsewhere)
    watch = {r["asin"] for r in c.execute("SELECT asin FROM watchlist")}
    rows = c.execute(
        "SELECT * FROM author_catalog WHERE book_count >= 2 AND series_asin NOT IN (SELECT audible_asin FROM edition WHERE audible_asin IS NOT NULL)").fetchall()
    out = [{**dict(r), "author": names.get(r["author_norm"], ""), "score": weight.get(r["author_norm"], 0),
            "watched": r["series_asin"] in watch} for r in rows if r["author_norm"] in names]
    out = sorted(out, key=lambda r: (-r["score"], -r["book_count"]))[:120]
    foryou.fill_series_info(out)  # Gesamtlaufzeit der Serie
    return out


class Watch(BaseModel):
    asin: str
    lang: str | None = None
    title: str | None = None
    author: str | None = None
    series: str | None = None
    cover_url: str | None = None
    kind: str = "book"


@app.get("/api/watchlist")
def watchlist(request: Request):
    """Alles Hinzugefügte mit seinem Stand. «mine» zeigt, ob der Eintrag vom angemeldeten Benutzer stammt."""
    u = me(request)
    return [{**w, "mine": (w["user_id"] or 1) == u["id"], "removable": u["role"] == "admin" or (w["user_id"] or 1) == u["id"]}
            for w in library.listing()]


@app.post("/api/watchlist")
def watch_add(w: Watch, request: Request):
    """Hinzufügen: als fehlend in die Bibliothek aufnehmen und mit Vorrang suchen."""
    try:
        return library.add(w.model_dump(), me(request)["id"], ask=True)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.delete("/api/watchlist/{asin}")
def watch_del(asin: str, request: Request):
    try:
        library.remove(asin, me(request))
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    return {"ok": True}


class PickDecide(Watch):
    series_asin: str | None = None
    action: str
    list: int | None = None


@app.get("/api/toread/picks")
def toread_picks(request: Request):
    """Drei Serien aus «Für dich» für unter die Liste (verschiedene Genres, eine «Mal was anderes»)."""
    try:
        return toread.picks(me(request)["id"])
    except Exception as exc:
        raise HTTPException(502, f"Audible ist gerade nicht erreichbar: {exc}")


@app.post("/api/toread/picks/decide")
def toread_picks_decide(body: PickDecide, request: Request):
    try:
        d = body.model_dump()
        return toread.decide_pick(me(request)["id"], d, d.pop("action"), d.pop("list", None))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except LookupError as exc:
        raise HTTPException(404, str(exc))


@app.get("/api/lists/{list_id}/suggest")
def lists_suggest(list_id: int, request: Request):
    """Vorschläge, die zu dieser Liste passen: aus dem, was darauf steht oder von ihr gehört wurde."""
    try:
        return listfit.suggestions(me(request)["id"], list_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc))


@app.post("/api/lists/{list_id}/suggest")
def lists_suggest_decide(list_id: int, body: PickDecide, request: Request):
    """Vorschlag zuoberst oder zuunterst auf diese Liste setzen oder nur für sie ablehnen."""
    uid, d = me(request)["id"], body.model_dump()
    d.pop("list", None)
    try:
        if (action := d.pop("action")) == "no":
            listfit.dismiss(uid, list_id, d)
            return {"ok": True}
        return toread.decide_pick(uid, d, action, list_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except LookupError as exc:
        raise HTTPException(404, str(exc))


@app.post("/api/toread/discover")
def toread_discover(body: Watch, request: Request, list: int | None = None):
    """«Auf die Liste» unter Entdecken: Serie oder Buch einreihen, wenn nötig vorher in die Bibliothek aufnehmen."""
    try:
        return toread.from_discover(me(request)["id"], body.model_dump(), list)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except LookupError as exc:
        raise HTTPException(404, str(exc))


@app.get("/api/calendar.ics")
def calendar_ics(request: Request, lang: str = "all", scope: str = "followed", past: int = icsfeed.PAST_DEFAULT):
    try:
        entries = icsfeed.select(calendar(me(request)["id"], past=past), me(request)["id"], lang, scope)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    ui = i18n.pick(request.query_params.get("ui"))
    return Response(icsfeed.build(entries, "AudioBook Wizarrd", ui), media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": 'inline; filename="audiobook-wizarrd.ics"', "Cache-Control": "no-store"})


@app.get("/api/invite/{code}")
def invite_get(code: str):
    try:
        return invites.get(code)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/invite/{code}/qr.svg")
def invite_qr(code: str, what: str = "abw"):
    try:
        inv = invites.get(code)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    url = inv["abw"] if what == "abw" else inv["abs"] if what == "abs" else ""
    if not url:
        raise HTTPException(404, "Adresse nicht eingerichtet")
    return Response(invites.qr_svg(url), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@app.get("/api/invites")
def invite_list():
    return {"items": invites.listing(), **invites.urls()}


class InviteNew(BaseModel):
    name: str


@app.post("/api/invites")
def invite_new(body: InviteNew, request: Request):
    try:
        return invites.create(body.name, me(request)["id"])
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.delete("/api/invites/{code}")
def invite_delete(code: str):
    invites.delete(code)
    return {"ok": True}


@app.get("/api/feed.atom")
def feed_atom(request: Request):
    """Meldungen des Benutzers als Atom-Feed (Schlüssel wie beim Kalender-Abo)."""
    ui = i18n.pick(request.query_params.get("ui"))
    return Response(atomfeed.build(me(request)["id"], ui), media_type="application/atom+xml; charset=utf-8", headers={"Cache-Control": "no-store"})


@app.post("/api/mcp")
async def mcp_endpoint(request: Request):
    """MCP-Server (Streamable HTTP, JSON-Antworten). Anmeldung mit API-Schlüssel, Rechte des Benutzers."""
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return JSONResponse(mcp._err(None, -32700, "Invalid JSON"), status_code=400)
    user = me(request)
    # KI-Assistenten schicken meist keine Sprache: dann Englisch statt Deutsch
    h = request.headers
    to = i18n.pick(request.query_params.get("lang") or h.get("x-abw-lang") or h.get("accept-language"), "en")
    msgs = body if isinstance(body, list) else [body]
    from starlette.concurrency import run_in_threadpool
    out = [r for m in msgs if isinstance(m, dict) and (r := await run_in_threadpool(mcp.handle, m, user, load, calendar, to)) is not None]
    if not out:
        return Response(status_code=202)
    return JSONResponse(out if isinstance(body, list) else out[0])


@app.get("/api/mcp")
def mcp_get():
    # Kein Server-Sent-Events-Strom: Antworten kommen direkt auf POST
    return Response(status_code=405, headers={"Allow": "POST"})


class McpSettings(BaseModel):
    write: bool | None = None
    pick: bool | None = None
    pick_daily: int | None = None


@app.get("/api/mcp/settings")
def mcp_settings(request: Request):
    return {"write": mcp.writable(), "pick": mcp.writable("mcp_pick"), "pick_daily": int(db.setting("mcp_pick_daily") or 0),
            "picks_today": mcp.picks_today(), "tools": [t["name"] for t in mcp.tool_list(me(request))]}


@app.post("/api/mcp/settings")
def mcp_settings_set(body: McpSettings, request: Request):
    if body.write is not None:
        db.set_setting("mcp_write", "1" if body.write else "0")
    if body.pick is not None:
        db.set_setting("mcp_pick", "1" if body.pick else "0")
    if body.pick_daily is not None:
        db.set_setting("mcp_pick_daily", str(max(0, min(body.pick_daily, 100))))
    return mcp_settings(request)


@app.get("/api/metrics")
def metrics_prom(request: Request):
    """Kennzahlen im Prometheus-Format (mit API-Schlüssel eines Administrators)."""
    # Prometheus schickt keine Sprache: dann Englisch statt Deutsch
    h = request.headers
    to = i18n.pick(request.query_params.get("lang") or h.get("x-abw-lang") or h.get("accept-language"), "en")
    return Response(metrics.prometheus(to), media_type="text/plain; version=0.0.4; charset=utf-8")


@app.get("/api/metrics.json")
def metrics_json():
    """Dieselben Kennzahlen als JSON, z. B. für einen REST-Sensor in Home Assistant."""
    return metrics.collect()


@app.get("/api/calendar/feed")
def calendar_feed(request: Request):
    """Schlüssel für das Kalender-Abo; die Oberfläche baut daraus den Link."""
    return {"token": auth.feed_token(me(request)["id"])}


@app.post("/api/calendar/feed")
def calendar_feed_renew(request: Request):
    return {"token": auth.feed_token(me(request)["id"], renew=True)}


@app.get("/api/me/apikeys")
def apikey_list(request: Request):
    return auth.api_keys(me(request)["id"])


class ApiKeyNew(BaseModel):
    name: str = ""
    scope: str | None = None  # «metrics»: nur Kennzahlen (nur Administratoren, die Kennzahlen sind ihnen vorbehalten)


@app.post("/api/me/apikeys")
def apikey_create(body: ApiKeyNew, request: Request):
    user = me(request)
    if body.scope and (body.scope not in auth.SCOPES or user["role"] != "admin"):
        raise HTTPException(403, "Das darf nur ein Administrator.")
    return {"key": auth.create_api_key(user["id"], body.name, body.scope), "keys": auth.api_keys(user["id"])}


@app.delete("/api/me/apikeys/{key_id}")
def apikey_delete(key_id: int, request: Request):
    if not auth.delete_api_key(me(request)["id"], key_id):
        raise HTTPException(404, "Schlüssel nicht gefunden")
    return auth.api_keys(me(request)["id"])


@app.get("/api/calendar")
def calendar_view(request: Request, past: int = 0):
    return calendar(me(request)["id"], past=past)


def calendar(user_id: int | None = None, past: int = 0) -> list[dict]:
    """Angekündigte Bände, früheste zuerst. Mit Benutzer nur aus den Bibliotheken, die er sieht.
    past: zusätzlich die in so vielen Tagen davor erschienenen Bände (state sagt, ob im Bestand, fehlend oder unterwegs),
    damit ein Termin nach dem Erscheinen nicht aus Kalender und Abo verschwindet; negativ heisst alle."""
    since = "" if past < 0 else (date.today() - timedelta(days=past)).isoformat() if past else None
    today = date.today().isoformat()
    out = []
    for s in load(user_id).values():
        for e in s["editions"]:
            for b, st in zip(e["_books"], e["_states"]):
                released = since is not None and st != "ignored" and since <= (b["release_date"] or "") <= today
                if st == "upcoming" or released:
                    out.append({"series_id": s["id"], "series": e["name"], "lang": e["lang"], "monitored": e["monitored"],
                                "title": titles.display(b["title"], e["name"]), "sequence": b["sequence"],
                                "release_date": None if open_date(b["release_date"]) else b["release_date"], "state": st,
                                "cover": cover_of(b), "author": abs_mod.primary_author(b["author"]), "asin": b["asin"]})
    return sorted(out, key=lambda x: x["release_date"] or "9999")


@app.get("/api/missing")
def missing(request: Request):
    """Fehlende, schon erschienene Bände aller Serien, neueste zuerst (wie «Wanted» in Sonarr). Bände, die die
    Automatik sucht oder deren Suche fehlschlug, gehören dazu (state sagt, welcher Fall).

    group ordnet nicht überwachte Fassungen ein: «other_lang», wenn die Serie in einer anderen Sprache im Bestand ist
    (owned_langs nennt sie), sonst «off» (von Hand abgeschaltet oder ohne Band im Bestand)."""
    off = {r[0] for r in db.conn().execute("SELECT id FROM edition WHERE monitored=0")}
    out = []
    for s in load(me(request)["id"]).values():
        have = sorted({e["lang"] for e in s["editions"] if e["owned"]})
        for e in s["editions"]:
            others = [lang for lang in have if lang != e["lang"]]
            group = "monitored" if e["monitored"] else "other_lang" if others and e["id"] not in off else "off"
            for b, st in zip(e["_books"], e["_states"]):
                if st in ("missing", "searching", "failed"):
                    out.append({"id": b["id"], "series_id": s["id"], "series": e["name"], "lang": e["lang"], "monitored": e["monitored"], "state": st,
                                "group": group, "owned_langs": others,
                                "title": titles.display(b["title"], e["name"]), "sequence": b["sequence"],
                                "release_date": b["release_date"], "runtime_min": b["runtime_min"], "narrator": b["narrator"],
                                "cover": cover_of(b), "author": abs_mod.primary_author(b["author"]), "asin": b["asin"]})
    return sorted(out, key=lambda x: x["release_date"] or "", reverse=True)


# ---------- Aufgaben, Statistik ----------

@app.get("/api/tasks")
def task_list():
    return tasks.overview()


@app.post("/api/tasks/{key}/run")
def task_run(key: str):
    if key not in tasks.TASKS:
        raise HTTPException(404, "Aufgabe nicht vorhanden")
    tasks.request(key)
    return {"ok": True}


@app.get("/api/stats")
def stats(request: Request):
    c = db.conn()
    data = load(me(request)["id"])
    hide_b = hidden_for(me(request)["id"])[1]
    excl = f" AND b.id NOT IN ({','.join(map(str, sorted(hide_b)))})" if hide_b else ""  # nur Zahlen, aus der Datenbank
    tot = {}
    for lang in config.CONTENT_LANGS:
        # «Gehört» zählt für den angemeldeten Benutzer
        r = c.execute("SELECT COUNT(*) n, COALESCE(SUM(b.runtime_min),0) m, COALESCE(SUM(b.size),0) s, COALESCE(SUM(p.finished),0) f, COALESCE(SUM(b.epub),0) eb,"
                      " COALESCE(SUM(CASE WHEN p.finished=1 THEN b.runtime_min END),0) fm FROM book b"
                      " LEFT JOIN user_progress p ON p.book_id=b.id AND p.user_id=? WHERE b.owned=1 AND b.lang=?" + excl, (me(request)["id"], lang)).fetchone()
        tot[lang] = {"books": r["n"], "hours": round(r["m"] / 60), "gb": round(r["s"] / 1e9), "finished": r["f"], "epub": r["eb"],
                     "finished_hours": round(r["fm"] / 60),
                     "series": sum(1 for s in data.values() for e in s["editions"] if e["lang"] == lang and e["owned"]),
                     "missing": sum(e["missing"] for s in data.values() for e in s["editions"] if e["lang"] == lang and e["monitored"]),
                     "upcoming": sum(e["upcoming"] for s in data.values() for e in s["editions"] if e["lang"] == lang and e["monitored"])}
    status = Counter(s["primary"] for s in data.values())
    added = [dict(r) for r in c.execute(
        "SELECT substr(added_at,1,7) month, lang, COUNT(*) n FROM book b WHERE owned=1 AND added_at IS NOT NULL" + excl + " GROUP BY 1,2 ORDER BY 1")]
    # Autoren und Serien: eine Serie zählt mit der mittleren Laufzeit ihrer Fassungen, nicht mit
    # der Summe. Jeder Band einer Serie wiegt darum 1 / Anzahl Fassungen mit Laufzeit im Bestand; Einzelbücher ganz.
    weight = series_weights(c)
    rows = c.execute("SELECT b.author, b.narrator, b.runtime_min, e.series_id FROM book b"
                     " LEFT JOIN edition e ON e.id=b.edition_id WHERE b.owned=1" + excl).fetchall()
    authors = Counter()
    narrators = Counter()
    spelled: dict[str, Counter] = {}  # «Pirateaba» und «pirateaba» sind dieselbe Person: nach db.norm zusammenfassen

    def person(name: str) -> str:
        n = abs_mod.primary_author(name)
        spelled.setdefault(db.norm(n), Counter())[n] += 1
        return db.norm(n)
    for b in rows:
        mins = b["runtime_min"] or 0
        if b["author"]:
            authors[person(b["author"])] += mins / weight.get(b["series_id"], 1) / 60
        if b["narrator"]:
            narrators[person(b["narrator"])] += mins / 60  # Sprecher je Fassung verschieden: Summe
    files = c.execute("SELECT SUM(num_files=1) single, SUM(num_files>1) multi FROM book b WHERE owned=1" + excl).fetchone()
    longest = sorted(data.values(), key=lambda s: -s["hours"])[:10]
    return {
        "totals": tot, "series_total": len(data), "status": [{"key": k, "n": status[k]} for k in PRIORITY if status[k]],
        "singles": c.execute("SELECT COUNT(*) FROM book b WHERE owned=1 AND edition_id IS NULL" + excl).fetchone()[0],
        "added": added, "files": {"single": files["single"] or 0, "multi": files["multi"] or 0},
        "top_authors": [{"name": spelled[k].most_common(1)[0][0], "hours": round(v)} for k, v in authors.most_common(10)],
        "top_narrators": [{"name": spelled[k].most_common(1)[0][0], "hours": round(v)} for k, v in narrators.most_common(10)],
        "longest_series": [{"id": s["id"], "name": s["name"], "hours": s["hours"], "editions": s["hours_editions"]} for s in longest],
        "without_audible": sum(1 for s in data.values() if "unknown" in s["flags"]),
        "activity": activity.overview(),
        "wished": wished_stats(c, data) if me(request)["role"] == "admin" else None,
    }


def _wished_books(c, owned_only: bool):
    """Bücher mit Wünschenden (wie der Tag «Gewünscht von»): [(Buch, Namen)] mit Serie und Einzelbuch-Schlüssel."""
    rows = {r["id"]: r for r in c.execute(
        "SELECT b.id, b.runtime_min, b.author, e.series_id FROM book b LEFT JOIN edition e ON e.id=b.edition_id"
        " WHERE b.owned=1" + ("" if owned_only else " OR b.wanted IS NOT NULL"))}
    return [(rows[bid], names) for bid, names in library.wishers(rows).items()]


def _single_key(author: str | None) -> str:
    return db.norm(abs_mod.primary_author(author or "") or "Unbekannt") or "unbekannt"  # wie single_groups


def wished_stats(c, data: dict | None = None) -> list[dict]:
    """Wer welchen Teil des Bestands gewünscht hat, wie der Tag «Gewünscht von» in Audiobookshelf (ganze Serie,
    nur Benutzer mit Audiobookshelf-Konto). Bücher und Stunden je Fassung, Serien als Karten, dazu die Liste der
    Serien und Einzelbuch-Karten zum Aufklappen."""
    data = data if data is not None else load()
    authors = {}
    per: dict[str, dict] = {}
    for b, names in _wished_books(c, owned_only=True):
        for n in names:
            x = per.setdefault(n, {"books": 0, "minutes": 0, "series": Counter(), "singles": Counter()})
            x["books"] += 1
            x["minutes"] += b["runtime_min"] or 0
            if b["series_id"]:
                x["series"][b["series_id"]] += 1
            else:
                key = _single_key(b["author"])
                authors.setdefault(key, abs_mod.primary_author(b["author"] or "") or "Unbekannt")
                x["singles"][key] += 1
    out = []
    for n, x in per.items():
        items = [{"kind": "series", "id": sid, "key": str(sid), "name": data[sid]["name"] if sid in data else f"Serie {sid}", "books": k}
                 for sid, k in x["series"].items()]
        items += [{"kind": "single", "id": None, "key": key, "name": f"{authors[key]} – Einzelbücher", "books": k} for key, k in x["singles"].items()]
        out.append({"name": n, "books": x["books"], "hours": round(x["minutes"] / 60), "series": len(x["series"]),
                    "items": sorted(items, key=lambda i: (-i["books"], db.norm(i["name"])))})
    return sorted(out, key=lambda x: (-x["books"], x["name"]))


@app.get("/api/library/wished")
def library_wished():
    """Wer welche Serie und Einzelbuch-Karte gewünscht hat, für den Filter der Serienansicht. Nur Administratoren
    (steht nicht in USER_READ)."""
    series: dict[int, set] = defaultdict(set)
    singles: dict[str, set] = defaultdict(set)
    for b, names in _wished_books(db.conn(), owned_only=False):
        (series[b["series_id"]] if b["series_id"] else singles[_single_key(b["author"])]).update(names)
    return {"series": {k: sorted(v) for k, v in series.items()}, "singles": {k: sorted(v) for k, v in singles.items()}}


@app.get("/api/listening")
def listening_overview(request: Request, period: str = "week", offset: int = 0, user: str = ""):
    """Hörverlauf: Administratoren sehen alle Konten, Benutzer nur ihr eigenes verknüpftes Audiobookshelf-Konto."""
    if period not in ("week", "month", "year"):
        raise HTTPException(400, "Zeitraum week, month oder year")
    u = me(request)
    if u["role"] == "admin":
        return listening.overview(period, offset, user)
    row = db.conn().execute("SELECT abs_user_id FROM user WHERE id=?", (u["id"],)).fetchone()
    return listening.overview(period, offset, only=(row["abs_user_id"] if row else None) or "")


@app.get("/api/wrapped")
def wrapped_view(request: Request, year: int = 0, user: str = "", month: int = 0):
    """Jahres- oder Monatsrückblick (month 1–12). Benutzer sehen ihr eigenes Konto, Administratoren jedes oder alle zusammen (user leer)."""
    u = me(request)
    if u["role"] == "admin":
        who = user or None
    else:
        row = db.conn().execute("SELECT abs_user_id FROM user WHERE id=?", (u["id"],)).fetchone()
        who = (row["abs_user_id"] if row else None) or ""
        if not who:
            raise HTTPException(404, "Dein Zugang ist mit keinem Audiobookshelf-Konto verknüpft")
    avail = wrapped.years(who)
    year = year or (avail[0] if avail else date.today().year)
    try:
        return {**wrapped.build(year, who, month=month), "years": avail, "months_avail": wrapped.months(who)}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


# Fertige Collage aus dem Browser, kurz aufbewahrt: Die App lädt Dateien nur über eine Adresse des Servers herunter.
_collages: dict[str, tuple[int, float, bytes]] = {}


@app.post("/api/wrapped/image")
async def wrapped_image_put(request: Request):
    """PNG der Collage ablegen; liefert die Adresse zum Herunterladen (10 Minuten gültig, nur für denselben Benutzer)."""
    u = me(request)
    body = await request.body()
    if not body.startswith(b"\x89PNG") or len(body) > 12_000_000:
        raise HTTPException(400, "Kein gültiges Bild")
    now = time.time()
    for k in [k for k, v in _collages.items() if v[1] < now]:
        _collages.pop(k, None)
    while len(_collages) >= 20:
        _collages.pop(next(iter(_collages)))
    token = secrets.token_urlsafe(12)
    _collages[token] = (u["id"], now + 600, body)
    return {"url": f"/api/wrapped/image/{token}"}


@app.get("/api/wrapped/image/{token}")
def wrapped_image_get(request: Request, token: str):
    u = me(request)
    hit = _collages.get(token)
    if not hit or hit[0] != u["id"] or hit[1] < time.time():
        raise HTTPException(404, "Das Bild ist abgelaufen, bitte neu erzeugen")
    return Response(hit[2], media_type="image/png", headers={"Content-Disposition": 'attachment; filename="abw-rueckblick.png"'})


# ---------- Cover und Oberfläche ----------

@lru_cache(maxsize=512)
def _cover(item_id: str):
    return abs_mod.cover(item_id)


@app.get("/api/cover/{item_id}")
def cover(item_id: str):
    try:
        data, ctype = _cover(item_id)
    except Exception:
        raise HTTPException(404, "Kein Cover")
    return Response(data, media_type=ctype, headers={"Cache-Control": "public, max-age=604800"})


def _vpn_visible() -> bool:
    """Optional Gluetun control UI. Off unless ABW_VPN=1 and the extension package is present."""
    if os.environ.get("ABW_VPN", "0").strip() != "1":
        return False
    try:
        import abw_vpn  # noqa: F401
    except ImportError:
        return False
    return True


def _load_vpn_module() -> None:
    try:
        from abw_vpn import attach
    except ImportError:
        return
    attach(app)


_load_vpn_module()


if (config.STATIC_DIR / "assets").exists():
    app.mount("/assets", StaticFiles(directory=config.STATIC_DIR / "assets"), name="assets")


@app.get("/{path:path}")
def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404)
    f = config.STATIC_DIR / path
    if path and f.is_file() and config.STATIC_DIR in f.resolve().parents:
        if path == "sw.js":  # Service Worker immer frisch, damit neue Fassungen sofort greifen
            return FileResponse(f, media_type="text/javascript", headers={"Cache-Control": "no-cache"})
        if path.endswith(".webmanifest"):
            return FileResponse(f, media_type="application/manifest+json")
        return FileResponse(f)
    index = config.STATIC_DIR / "index.html"
    if not index.exists():
        raise HTTPException(503, "Oberfläche ist nicht gebaut")
    # Ohne Cache-Control hält der Browser oder WebView die Seite nach Gutdünken für frisch und lädt nach einem Update die alte Fassung
    return FileResponse(index, headers={"Cache-Control": "no-cache"})
