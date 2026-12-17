"""Ablageregeln: in welche Bibliothek eine neu hinzugefügte Serie (oder ein Einzelbuch) kommt.

Jede Bibliothek kann Bedingungen haben: Feld (Genre, Tag, Autor, Sprecher, Text in Titel und Beschreibung), Art
(eines davon, alle davon, keines davon) und Werte. Eine Bibliothek passt, wenn sie Bedingungen hat und alle erfüllt sind.
Bibliotheken dürfen sich überschneiden. Die Sprache ergibt sich aus der Bibliothek selbst.

Entscheid beim Hinzufügen, nur unter den Bibliotheken, die der Benutzer sieht:
- genau eine passt: dorthin,
- mehrere passen: die erste in der Rangfolge,
- keine passt: die Hauptbibliothek der Sprache (sieht der Benutzer sie nicht, seine erste eigene).
In beiden Fällen entscheidet ein Administrator: Fügt er selbst hinzu, bekommt er die Auswahl gleich angezeigt, sonst
geht an alle Administratoren die Meldung «Bibliothek prüfen». Ändern können die Bibliothek nur Administratoren.
Liegt schon ein Band der Serie im Bestand, gilt die Bibliothek der Serie, die Regeln greifen nicht.
Ohne Regeln für eine Sprache bleibt alles wie bisher (Hauptbibliothek, sonst die erste eigene Bibliothek).
"""
import json
import time
from collections import Counter
from datetime import datetime, timezone

from . import config, db, libraries

KEY = "placement_rules"
FIELDS = ("genre", "tag", "author", "narrator", "text")
MODES = ("any", "all", "none")


def load() -> dict:
    """{"order": [Bibliothek, …], "rules": {Bibliothek: [Bedingung, …]}}."""
    try:
        v = json.loads(db.stored(KEY) or "{}")
    except ValueError:
        v = {}
    order = [str(x) for x in v.get("order") or [] if isinstance(x, str)]
    rules = {str(k): clean_conds(x) for k, x in (v.get("rules") or {}).items()} if isinstance(v.get("rules"), dict) else {}
    return {"order": order, "rules": {k: x for k, x in rules.items() if x}}


def clean_conds(rows) -> list[dict]:
    """Nur gültige Bedingungen mit mindestens einem Wert."""
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or r.get("field") not in FIELDS or r.get("mode") not in MODES:
            continue
        values = [str(x).strip() for x in r.get("values") or [] if str(x).strip()]
        if values:
            out.append({"field": r["field"], "mode": r["mode"], "values": list(dict.fromkeys(values))})
    return out


def save(value: dict) -> dict:
    known = set(config.LIBS)
    order = [x for x in dict.fromkeys(str(x) for x in value.get("order") or []) if x in known]
    rules = {k: clean_conds(x) for k, x in (value.get("rules") or {}).items() if k in known}
    out = {"order": order, "rules": {k: x for k, x in rules.items() if x}}
    db.set_setting(KEY, json.dumps(out) if out["order"] or out["rules"] else "")
    return out


def ranked(lang: str, rules: dict | None = None) -> list[str]:
    """Bibliotheken einer Sprache in der Rangfolge: zuerst die festgelegte, dann die übrigen wie eingestellt."""
    rules = rules or load()
    ids = [x["id"] for x in config.LIBS.values() if x["lang"] == lang]
    return [x for x in rules["order"] if x in ids] + [x for x in ids if x not in rules["order"]]


def active(lang: str, rules: dict | None = None) -> bool:
    rules = rules or load()
    return any(config.LIBS.get(k, {}).get("lang") == lang for k in rules["rules"])


# --- Merkmale einer Serie oder eines Buchs ---

def _asins(lang: str, series_id: int | None, book_id: int | None) -> list[dict]:
    c = db.conn()
    if series_id:
        rows = c.execute("SELECT b.asin, b.title, b.author, b.narrator FROM book b JOIN edition e ON e.id=b.edition_id"
                         " WHERE e.series_id=? AND e.lang=? AND length(b.asin)=10 ORDER BY b.owned DESC, b.seq IS NULL, b.seq LIMIT 3",
                         (series_id, lang)).fetchall()
    else:
        rows = c.execute("SELECT asin, title, author, narrator FROM book WHERE id=?", (book_id,)).fetchall()
    return [dict(r) for r in rows]


def features(lang: str, series_id: int | None = None, book_id: int | None = None, fetch: bool = True,
             known_tags: set[str] | None = None) -> dict:
    """Genres (alle Ebenen der Audible-Kategorien, deutsche Namen wie im Bibliotheksfilter), Tags, Autoren, Sprecher und
    Text (Serienname, Titel, Untertitel, Beschreibung) der ersten drei Bände. Fehlende Audible-Angaben werden geholt
    (ohne `fetch` nur der Zwischenspeicher). `known_tags`: schon berechnete Tags (Bibliotheksfilter), spart die Erkennung."""
    from . import goodreads, librarytags, tags
    books = _asins(lang, series_id, book_id)
    asins = [b["asin"] for b in books if b["asin"]]
    try:
        desc = tags.fetch(lang, asins) if fetch else librarytags._cached(lang, asins)
    except Exception:  # noqa: BLE001 - Audible nicht erreichbar: was im Zwischenspeicher liegt
        desc = librarytags._cached(lang, asins)
    gr = goodreads.cached(lang, asins)
    per_book, text = [], []
    for a in asins:
        d = desc.get(a)
        if not d:
            continue
        genres = {librarytags.GENRE_NAME.get(n, n) for lad in d["ladders"] for n in lad[:2]}
        if known_tags is None:
            t = tags.detect(d["title"], d["subtitle"], d["ladders"], d["summary"])
            per_book.append((genres, t["title"] | t["category"] | set(gr.get(a, [])), t["summary"]))
        else:
            per_book.append((genres, set(), set()))
        text += [d["title"] or "", d["subtitle"] or "", d["summary"] or ""]
    m = librarytags._merge(per_book) if per_book else {"genres": [], "tags": []}
    if series_id:
        row = db.conn().execute("SELECT name FROM edition WHERE series_id=? AND lang=? LIMIT 1", (series_id, lang)).fetchone()
        if row:
            text.append(row["name"] or "")
    text += [b["title"] or "" for b in books]
    return {"genre": set(m["genres"]), "tag": set(m["tags"]) if known_tags is None else set(known_tags),
            "author": " | ".join(db.norm(b["author"]) for b in books if b["author"]),
            "narrator": " | ".join(db.norm(b["narrator"]) for b in books if b["narrator"]),
            "text": " ".join(text).lower()}


def _hit(field: str, value: str, feat: dict) -> bool:
    if field in ("genre", "tag"):
        return value.casefold() in {x.casefold() for x in feat[field]}
    if field in ("author", "narrator"):
        key = db.norm(value)
        return bool(key) and key in feat[field]
    return value.lower() in feat["text"]


def matches(conds: list[dict], feat: dict) -> bool:
    if not conds:
        return False
    for c in conds:
        hits = [_hit(c["field"], v, feat) for v in c["values"]]
        if (c["mode"] == "any" and not any(hits)) or (c["mode"] == "all" and not all(hits)) or (c["mode"] == "none" and any(hits)):
            return False
    return True


# --- Entscheid ---

def decide(user: dict | None, lang: str, series_id: int | None = None, book_id: int | None = None, feat: dict | None = None) -> dict:
    """{"library": Bibliothek oder None (= wie bisher), "options": Auswahl, "matched": passende, "ask": Rückfrage nötig}."""
    rules = load()
    ok = libraries.allowed(user)
    visible = [x for x in ranked(lang, rules) if ok is None or x in ok]
    if not active(lang, rules) or len(visible) < 2:
        return {"library": libraries.default_for(user, lang), "options": [], "matched": [], "ask": False}
    feat = feat if feat is not None else features(lang, series_id, book_id)
    matched = [x for x in visible if matches(rules["rules"].get(x, []), feat)]
    if len(matched) == 1:
        return {"library": matched[0], "options": [], "matched": matched, "ask": False}
    if matched:
        return {"library": matched[0], "options": matched, "matched": matched, "ask": True}
    main = config.main_lib(lang)
    return {"library": main if main in visible else visible[0], "options": visible, "matched": [], "ask": True}


def preview(lang: str, conds: list[dict]) -> int:
    """Wie viele Serien dieser Sprache im Bestand die Bedingungen erfüllen (nur aus dem Zwischenspeicher, ohne Audible)."""
    from . import librarytags
    known = librarytags.of_library()["series"]
    rows = db.conn().execute("SELECT DISTINCT e.series_id FROM edition e WHERE e.lang=? AND EXISTS"
                             " (SELECT 1 FROM book b WHERE b.edition_id=e.id AND b.owned=1)", (lang,)).fetchall()
    return sum(matches(conds, features(lang, r["series_id"], fetch=False, known_tags=set((known.get(r["series_id"]) or {}).get("tags") or [])))
               for r in rows)


def values() -> dict:
    """Werte zum Anklicken: alle Genres (beide Ebenen) und Tags, die im Zwischenspeicher vorkommen."""
    from . import librarytags
    genres: Counter = Counter()
    for r in db.conn().execute("SELECT value FROM cache WHERE key LIKE 'desc:%'"):
        try:
            for lad in json.loads(r["value"]).get("ladders") or []:
                for n in lad[:2]:
                    genres[librarytags.GENRE_NAME.get(n, n)] += 1
        except ValueError:
            continue
    lib = librarytags.of_library()
    tags = Counter(t for part in ("series", "singles") for x in lib.get(part, {}).values() for t in x.get("tags") or [])
    return {"genre": sorted(genres, key=str.casefold), "tag": sorted(tags, key=str.casefold)}


# --- Namen, Meldung, Wahl ---

_names: dict = {"at": 0.0, "map": {}}


def lib_name(lib: str) -> str:
    """Name der Bibliothek in Audiobookshelf, zehn Minuten zwischengespeichert; ohne Verbindung die ID."""
    if time.time() - _names["at"] > 600:
        from . import abs as abs_mod
        try:
            with abs_mod._client() as http:
                rows = http.get("/api/libraries", timeout=10).raise_for_status().json().get("libraries", [])
            _names["map"] = {x["id"]: x["name"] for x in rows}
        except Exception:  # noqa: BLE001 - dann eben die ID
            pass
        _names["at"] = time.time()
    return _names["map"].get(lib) or lib


def _title(choose: dict) -> tuple[str, str]:
    c = db.conn()
    if choose.get("series_id"):
        r = c.execute("SELECT name FROM edition WHERE series_id=? AND lang=? LIMIT 1", (choose["series_id"], choose["lang"])).fetchone()
        return (r["name"] if r else "?"), f"/serie/{choose['series_id']}"
    r = c.execute("SELECT title, author FROM book WHERE id=?", (choose.get("book_id"),)).fetchone()
    from . import abs as abs_mod
    return (r["title"] if r else "?"), f"/autor/{db.norm(abs_mod.primary_author(r['author'] if r else ''))}"


def notify(user_id: int, choose: dict) -> None:
    """Meldung «Bibliothek prüfen» an alle Administratoren (ohne Benutzerkonten an den ersten Benutzer)."""
    from . import notifications
    c = db.conn()
    name, link = _title(choose)
    where = lib_name(choose["current"]) if choose.get("current") else "?"
    who = c.execute("SELECT name FROM user WHERE id=?", (user_id,)).fetchone()
    who = who["name"] if who else "?"
    body = (f"«{name}» liegt vorläufig in «{where}». Es passen mehrere Bibliotheken. Hinzugefügt von {who}." if choose["matched"]
            else f"«{name}» liegt vorläufig in «{where}». Keine Ablageregel passt. Hinzugefügt von {who}.")
    ref = f"s{choose['series_id']}" if choose.get("series_id") else f"b{choose.get('book_id')}"
    admins = tuple(r["id"] for r in c.execute("SELECT id FROM user WHERE role='admin'")) or (1,)
    notifications.emit("placement", "Bibliothek prüfen", body, link, f"placement:{ref}:{choose['lang']}", users=admins)


def options(user: dict | None, lang: str) -> list[dict]:
    ok = libraries.allowed(user)
    return [{"id": x, "name": lib_name(x)} for x in ranked(lang) if ok is None or x in ok]


def choose(user: dict | None, lang: str, lib: str, series_id: int | None = None, book_id: int | None = None) -> None:
    """Bibliothek einer Serie (Fassung in dieser Sprache) oder eines Einzelbuchs festlegen, solange nichts davon im
    Bestand liegt. Bücher im Bestand verschieben wäre ein Umzug von Dateien; den gibt es hier nicht."""
    x = config.LIBS.get(lib)
    ok = libraries.allowed(user)
    if not x or x["lang"] != lang or (ok is not None and lib not in ok):
        raise ValueError("Diese Bibliothek gibt es nicht oder du siehst sie nicht")
    c = db.conn()
    if series_id:
        eds = [r["id"] for r in c.execute("SELECT id FROM edition WHERE series_id=? AND lang=?", (series_id, lang))]
        if not eds:
            raise LookupError("Serie nicht gefunden")
        marks = ",".join("?" * len(eds))
        if c.execute(f"SELECT 1 FROM book WHERE edition_id IN ({marks}) AND owned=1", eds).fetchone():
            raise PermissionError("Von dieser Serie liegen schon Bände im Bestand; sie bleibt in ihrer Bibliothek")
        c.execute(f"UPDATE edition SET library=? WHERE id IN ({marks})", (lib, *eds))
        c.execute(f"UPDATE book SET library=NULL WHERE edition_id IN ({marks}) AND owned=0", eds)
    elif book_id:
        r = c.execute("SELECT owned, lang FROM book WHERE id=?", (book_id,)).fetchone()
        if not r or r["lang"] != lang:
            raise LookupError("Buch nicht gefunden")
        if r["owned"]:
            raise PermissionError("Das Buch liegt schon im Bestand; es bleibt in seiner Bibliothek")
        c.execute("UPDATE book SET library=? WHERE id=?", (lib, book_id))
    ref = f"s{series_id}" if series_id else f"b{book_id}"
    c.execute("UPDATE notification SET read_at=COALESCE(read_at, ?) WHERE kind='placement' AND dedupe=?",
              (datetime.now(timezone.utc).isoformat(), f"placement:{ref}:{lang}"))
