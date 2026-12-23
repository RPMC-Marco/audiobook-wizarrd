"""Sprecher bewerten, unabhängig vom Buch: eine Wertung (1 bis 5) je Benutzer und Sprecher.

Gefragt wird nach dem Fertighören selten:
- erste Serie mit einem Sprecher: beim ersten Buch und beim letzten Band, also höchstens zweimal (war das erste Buch
  schon der letzte Band, erst wieder nach SPACING weiteren Bänden),
- jede weitere Serie (oder jedes Einzelbuch) mit ihm: nur beim ersten Buch,
- höchstens MAX_ASKS-mal je Sprecher, nie bei stummgeschalteten Sprechern, Hörspielen oder mehr als MAX_VOICES Sprechern.
"""
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from . import audible, config, db, variants

SPACING = 5
MAX_ASKS = 4
PER_SERIES = 2
MAX_VOICES = 2
LIKED = 4  # ab dieser Wertung gilt ein Sprecher als beliebt
OPEN_DAYS = 30  # so lange bleibt eine Frage unter «Bewerten» stehen
TOP_VOICES = 8
PER_VOICE = 12
ENSEMBLES = 18
NOBODY = {"", "n a", "na", "various", "various narrators", "diverse", "unknown", "unbekannt", "full cast", "ensemble", "divers"}
DRAMA_VARIANTS = ("Hörspiel", "BBC-Hörspiel", "GraphicAudio")
BOOK_SQL = ("SELECT b.id, b.asin, b.lang, b.title, b.subtitle, b.author, b.narrator, b.sequence, b.seq, b.edition_id, b.owned, b.release_date,"
            " b.runtime_min, b.cover_url, b.abs_item_id, b.audible_rating, b.audible_ratings, e.name series, e.audible_asin, e.series_id, e.drama, e.variant"
            " FROM book b LEFT JOIN edition e ON e.id=b.edition_id")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def names(text: str | None) -> list[str]:
    """Einzelne Sprecher eines Buchs, jeder einmal."""
    out: dict[str, str] = {}
    for n in re.split(r",|;|&| and | und | et ", text or ""):
        n = " ".join(n.split())
        if db.norm(n) not in NOBODY:
            out.setdefault(db.norm(n), n)
    return list(out.values())


def is_ensemble(b) -> bool:
    """Hörspiel oder mehr als zwei Sprecher: Die einzelne Stimme lässt sich dort nicht bewerten."""
    return bool(b["drama"]) or (b["variant"] or "") in DRAMA_VARIANTS or variants.is_drama(b["title"], b["narrator"]) or len(names(b["narrator"])) > MAX_VOICES


def ratings_of(user_id: int | None) -> dict[str, int]:
    """Normierter Name -> Wertung (nur bewertete Sprecher)."""
    return {r["norm"]: r["stars"] for r in db.conn().execute(
        "SELECT norm, stars FROM narrator_rating WHERE user_id=? AND stars IS NOT NULL", (user_id,))}


# ---------- Wann gefragt wird ----------

def _is_last(b) -> bool:
    """Letzter erschienener Band seiner Fassung (angekündigte Bände zählen erst nach dem Erscheinen)."""
    if not b["edition_id"] or b["seq"] is None:
        return False
    top = db.conn().execute("SELECT MAX(seq) FROM book WHERE edition_id=? AND ignored IS NOT 1 AND (owned=1 OR release_date IS NULL OR release_date<=?)",
                            (b["edition_id"], date.today().isoformat())).fetchone()[0]
    return top is None or b["seq"] >= top


def _heard_since(user_id: int, b, seq: float) -> int:
    """Gehörte Bände der Serie nach Band `seq`, der gerade gehörte zählt mit."""
    got = {r[0] for r in db.conn().execute("SELECT b.seq FROM user_progress p JOIN book b ON b.id=p.book_id WHERE p.user_id=? AND p.finished=1"
                                           " AND b.edition_id=? AND b.seq>?", (user_id, b["edition_id"], seq))}
    return len(got | ({b["seq"]} if b["seq"] > seq else set()))


def _known_here(user_id: int, b, key: str) -> bool:
    """Hat der Benutzer in dieser Serie schon einen anderen Band mit diesem Sprecher fertig gehört?"""
    if not b["edition_id"]:
        return False
    return any(key in {db.norm(n) for n in names(r[0])} for r in db.conn().execute(
        "SELECT b.narrator FROM user_progress p JOIN book b ON b.id=p.book_id WHERE p.user_id=? AND p.finished=1 AND b.edition_id=? AND b.id<>?",
        (user_id, b["edition_id"], b["id"])))


def due(user_id: int, book_id: int) -> list[dict]:
    """Sprecher, nach denen nach dem Hören dieses Buchs zu fragen ist. `asks`: wie oft schon gefragt wurde."""
    c = db.conn()
    b = c.execute(f"{BOOK_SQL} WHERE b.id=?", (book_id,)).fetchone()
    if not b or is_ensemble(b):
        return []
    out = []
    for name in names(b["narrator"]):
        key = db.norm(name)
        row = c.execute("SELECT stars, muted FROM narrator_rating WHERE user_id=? AND norm=?", (user_id, key)).fetchone()
        asks = c.execute("SELECT book_id, edition_id, end_seq FROM narrator_ask WHERE user_id=? AND norm=? ORDER BY id", (user_id, key)).fetchall()
        if (row and row["muted"]) or len(asks) >= MAX_ASKS or any(a["book_id"] == book_id for a in asks):
            continue
        here = [a for a in asks if b["edition_id"] and a["edition_id"] == b["edition_id"]]
        if here:  # in dieser Serie schon gefragt: nur in der ersten Serie nochmals, beim letzten Band
            if len(here) >= PER_SERIES or asks[0]["edition_id"] != b["edition_id"] or not _is_last(b):
                continue
            if here[0]["end_seq"] is not None and _heard_since(user_id, b, here[0]["end_seq"]) < SPACING:
                continue
        elif (asks or (row and row["stars"])) and _known_here(user_id, b, key):  # Stimme bekannt und nicht das erste Buch dieser Serie
            continue
        out.append({"name": name, "stars": row["stars"] if row else None, "asks": len(asks), "last": len(asks) + 1 >= MAX_ASKS, "book_id": book_id})
    return out


def answer(user_id: int, name: str, *, stars: int | None = None, clear: bool = False, book_id: int | None = None, muted: bool | None = None) -> None:
    """Wertung, Rückfrage oder Stummschalten speichern. Mit book_id zählt die Frage nach diesem Buch als gestellt,
    auch ohne Wertung («Jetzt nicht»). Mehrfach gesendete Antworten zählen einmal."""
    name = " ".join(name.split())[:200]
    key = db.norm(name)
    if key in NOBODY:
        raise ValueError("Bitte den Namen des Sprechers angeben")
    if stars is not None and not 1 <= stars <= 5:
        raise ValueError("Sterne müssen zwischen 1 und 5 liegen")
    c = db.conn()
    if book_id is not None:
        b = c.execute(f"{BOOK_SQL} WHERE b.id=?", (book_id,)).fetchone()
        if not b or key not in {db.norm(n) for n in names(b["narrator"])}:
            raise LookupError("Dieser Sprecher gehört nicht zum Buch")
        c.execute("INSERT OR IGNORE INTO narrator_ask(user_id, norm, book_id, edition_id, end_seq, at) VALUES(?,?,?,?,?,?)",
                  (user_id, key, book_id, b["edition_id"], b["seq"] if _is_last(b) else None, _now()))
    if stars is None and not clear and muted is None:
        return
    c.execute("INSERT OR IGNORE INTO narrator_rating(user_id, norm, name, updated) VALUES(?,?,?,?)", (user_id, key, name, _now()))
    if stars is not None or clear:
        c.execute("UPDATE narrator_rating SET stars=?, updated=? WHERE user_id=? AND norm=?", (stars, _now(), user_id, key))
    if muted is not None:
        c.execute("UPDATE narrator_rating SET muted=? WHERE user_id=? AND norm=?", (int(muted), user_id, key))


# ---------- Bewertungen › Sprecher ----------

def _heard(user_id: int, hide: set[int] = frozenset()) -> list:
    return [r for r in db.conn().execute(f"SELECT x.*, p.updated heard_at FROM ({BOOK_SQL}) x JOIN user_progress p ON p.book_id=x.id"
                                         " WHERE p.user_id=? AND p.finished=1 ORDER BY p.updated DESC", (user_id,)) if r["id"] not in hide]


def overview(user_id: int, hide: set[int] = frozenset()) -> dict:
    """Alle Sprecher gehörter Bücher: bewertete nach Beliebtheit, dazu die noch nicht bewerteten nach Anzahl Bücher."""
    from . import notifications
    follows = {db.norm(n) for n in notifications.follows(user_id)["narrators"]}
    acc: dict[str, dict] = {}
    for r in _heard(user_id, hide):
        if is_ensemble(r):
            continue
        for n in names(r["narrator"]):
            a = acc.setdefault(db.norm(n), {"name": n, "books": 0, "groups": set(), "heard": {}, "sample": None})
            a["books"] += 1
            if r["edition_id"]:
                a["groups"].add(r["edition_id"])
            # Gehörte Serien (Einzelbücher mit ihrem Titel), zuletzt gehörte zuerst
            a["heard"].setdefault(r["series_id"] or f"b{r['id']}", {"name": r["series"] or r["title"], "series_id": r["series_id"]})
            if r["owned"] and r["abs_item_id"] and (not a["sample"] or not a["sample"][1] and len(names(r["narrator"])) == 1):
                a["sample"] = (r["id"], len(names(r["narrator"])) == 1)  # am liebsten ein Buch, das die Stimme allein liest
    own = {r["norm"]: r for r in db.conn().execute("SELECT * FROM narrator_rating WHERE user_id=?", (user_id,))}
    out = []
    for key in {*acc, *(k for k, r in own.items() if r["stars"])}:
        a, r = acc.get(key), own.get(key)
        out.append({"name": a["name"] if a else r["name"], "books": a["books"] if a else 0, "series": len(a["groups"]) if a else 0,
                    "heard": sorted(a["heard"].values(), key=lambda x: x["series_id"] is None) if a else [],
                    "sample": a["sample"][0] if a and a["sample"] else None,
                    "stars": r["stars"] if r else None, "muted": bool(r and r["muted"]), "followed": key in follows})
    out.sort(key=lambda x: (-(x["stars"] or 0), -x["books"], x["name"]))
    return {"rated": [x for x in out if x["stars"]], "open": [x for x in out if not x["stars"]]}


def questions(user_id: int, hide: set[int] = frozenset()) -> list[dict]:
    """Offene Fragen zu kürzlich fertig gehörten Büchern (auch solchen aus anderen Playern), je Sprecher eine."""
    since = (datetime.now(timezone.utc) - timedelta(days=OPEN_DAYS)).isoformat()
    out: dict[str, dict] = {}
    for r in _heard(user_id, hide):
        if (r["heard_at"] or "") < since:
            break
        for q in due(user_id, r["id"]):
            out.setdefault(db.norm(q["name"]), {**q, "title": r["title"]})
    return list(out.values())


# ---------- Entdecken › Beliebte Sprecher ----------

def _catalog(name: str, lang: str) -> list[dict]:
    """Beliebteste Titel eines Sprechers bei Audible, eine Woche zwischengespeichert."""
    def fetch():
        d = audible._get(lang, "/1.0/catalog/products", narrator=name, num_results=50, products_sort_by="BestSellers",
                         response_groups=audible.GROUPS)
        want = db.norm(name)
        return [b for p in d.get("products", []) if (b := audible.brief(p, lang))["asin"] and b["title"] and b["language"] == config.AUDIBLE_LANG[lang]
                and any(db.norm(n.get("name")) == want for n in p.get("narrators") or [])]
    try:
        return audible._cached(f"voice:{lang}:{db.norm(name)}", 24 * 7, fetch)
    except Exception:  # noqa: BLE001 - Audible kurz weg: dann nur Titel aus dem Bestand
        return []


def _item(r) -> dict:
    """Buch aus ABW in derselben Form wie ein Titel von Audible."""
    return {"asin": r["asin"], "lang": r["lang"], "title": r["title"], "subtitle": r["subtitle"], "author": r["author"], "narrator": r["narrator"],
            "series": r["series"], "sequence": r["sequence"], "series_asin": r["audible_asin"], "release_date": r["release_date"],
            "runtime_min": r["runtime_min"], "cover_url": r["cover_url"] or (f"/api/cover/{r['abs_item_id']}" if r["abs_item_id"] else None), "language": config.AUDIBLE_LANG.get(r["lang"]),
            "rating": r["audible_rating"], "ratings": r["audible_ratings"], "genres": [], "drama": r["drama"], "variant": r["variant"]}


def popular(user_id: int, hide: set[int] = frozenset()) -> dict:
    """Noch nicht begonnene Titel mit beliebten Stimmen: je Sprecher eine Liste, Hörspiele und Ensembles getrennt."""
    from . import foryou
    c = db.conn()
    liked = [x for x in overview(user_id, hide)["rated"] if x["stars"] >= LIKED]
    if not liked:
        return {"voices": [], "ensembles": []}
    norms = {db.norm(x["name"]): x["name"] for x in liked}
    books = [r for r in c.execute(BOOK_SQL) if r["id"] not in hide]
    started = {r[0] for r in c.execute("SELECT book_id FROM user_progress WHERE user_id=? AND (finished=1 OR progress>0)", (user_id,))}
    done_series = {r["edition_id"] for r in books if r["id"] in started and r["edition_id"]}
    done_asins = {r["asin"] for r in books if r["id"] in started or r["edition_id"] in done_series} - {None}
    done_asins |= {r["audible_asin"] for r in books if r["edition_id"] in done_series} - {None}
    langs: dict[str, set] = defaultdict(set)
    for r in books:
        if r["id"] in started:
            for n in names(r["narrator"]):
                langs[db.norm(n)].add(r["lang"])
    pool = [_item(r) for r in books if r["asin"] and r["id"] not in started and r["edition_id"] not in done_series
            and {db.norm(n) for n in names(r["narrator"])} & norms.keys()]
    have = {r["asin"] for r in c.execute("SELECT asin FROM book WHERE asin IS NOT NULL")}
    known = {r["audible_asin"] for r in c.execute("SELECT audible_asin FROM edition WHERE audible_asin IS NOT NULL")}
    jobs = [(x["name"], lang) for x in liked[:TOP_VOICES] for lang in sorted(langs[db.norm(x["name"])]) if lang in config.CONTENT_LANGS]
    with ThreadPoolExecutor(4) as ex:
        for found in ex.map(lambda j: _catalog(*j), jobs):
            pool += [{**i, "drama": None, "variant": None} for i in found
                     if i["asin"] not in have and i["asin"] not in done_asins and i["series_asin"] not in done_asins]
    solo: dict[str, dict] = {k: {} for k in norms}
    ensembles: dict = {}

    def put(box: dict, i: dict) -> None:
        """Von einer Serie den frühesten Band."""
        key = i["series_asin"] or i["asin"]
        cur = box.get(key)
        a, b = db.parse_seq(i["sequence"]), db.parse_seq(cur["sequence"]) if cur else None
        if cur is None or (a is not None and (b is None or a < b)):
            box[key] = i

    for i in pool:
        hit = [norms[k] for k in map(db.norm, names(i["narrator"])) if k in norms]
        i["present"] = i["asin"] in have or i["series_asin"] in known
        if is_ensemble(i):
            put(ensembles, {**i, "voices": hit})
        else:
            for n in hit:
                put(solo[db.norm(n)], i)

    def best(box: dict, limit: int) -> list[dict]:
        lst = sorted(box.values(), key=lambda i: (-len(i.get("voices") or []), -foryou.rating_bonus(i.get("rating"), i.get("ratings")), -(i.get("ratings") or 0)))
        return [{k: v for k, v in i.items() if k not in ("drama", "variant")} for i in lst[:limit]]
    voices = [{**x, "items": best(solo[db.norm(x["name"])], PER_VOICE)} for x in liked]
    return {"voices": [v for v in voices if v["items"]][:TOP_VOICES], "ensembles": best(ensembles, ENSEMBLES)}


SAMPLE = re.compile(r"https://[a-z0-9.-]+\.(?:audible\.[a-z.]+|media-amazon\.com|cloudfront\.net)/", re.I)


def sample(lang: str, asin: str) -> str | None:
    """Adresse der Hörprobe bei Audible, einen Tag zwischengespeichert."""
    if lang not in config.CONTENT_LANGS or not audible.ASIN_OK.match(asin or ""):
        return None
    url = audible._cached(f"sample:{lang}:{asin}", 24, lambda: (audible._get(
        lang, f"/1.0/catalog/products/{asin}", response_groups="sample").get("product") or {}).get("sample_url"))
    return url if url and SAMPLE.match(url) else None


# ---------- Übernahme der früheren Sprechersterne je Buch ----------

def migrate(c) -> None:
    """Bis 0.26 hingen die Sterne für den Sprecher am Buch. Einmalig: Schnitt je Sprecher (dem erstgenannten) übernehmen."""
    if c.execute("SELECT 1 FROM setting WHERE key='mig:narrator_rating'").fetchone():
        return
    acc: dict = defaultdict(list)
    for r in c.execute("SELECT r.user_id, r.narrator_stars, r.updated, b.id, b.narrator, b.edition_id FROM rating r JOIN book b ON b.id=r.book_id"
                       " WHERE r.narrator_stars IS NOT NULL ORDER BY r.updated").fetchall():
        if names(r["narrator"]):
            acc[(r["user_id"], names(r["narrator"])[0])].append(r)
    for (uid, name), rows in acc.items():
        stars = int(sum(r["narrator_stars"] for r in rows) / len(rows) + 0.5)
        c.execute("INSERT OR IGNORE INTO narrator_rating(user_id, norm, name, stars, updated) VALUES(?,?,?,?,?)",
                  (uid, db.norm(name), name, stars, rows[-1]["updated"]))
        c.execute("INSERT OR IGNORE INTO narrator_ask(user_id, norm, book_id, edition_id, end_seq, at) VALUES(?,?,?,?,NULL,?)",
                  (uid, db.norm(name), rows[0]["id"], rows[0]["edition_id"], rows[0]["updated"]))
    c.execute("INSERT INTO setting(key, value) VALUES('mig:narrator_rating', '1')")
