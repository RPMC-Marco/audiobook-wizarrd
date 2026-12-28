"""Toplisten unter «Entdecken»: Bestseller und Meistgehörtes von Audibles eigenen Charts-Seiten, dazu Bestenlisten
(Audible «Best of the Year», Audie Awards, Goodreads Choice Awards).

Die Katalog-Schnittstelle kennt zwar «BestSellers», liefert dort aber meist eben erschienene Titel ohne Bewertungen; die
echten Verkaufslisten stehen nur auf der Webseite. Von den Seiten liest ABW nur, welche Titel in welcher Reihenfolge
stehen; alle Angaben kommen danach aus dem Katalog. Antwortet eine Charts-Seite nicht, gilt ersatzweise die Liste der
Schnittstelle ohne kaum bewertete Titel (`fallback`).
"""
import html
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from urllib.parse import urlsplit

import httpx

from . import audible, config, db

CHARTS = {"bestseller": "/charts/best", "gehoert": "/charts/most-listened"}
AWARDS = ("jahr", "audie", "goodreads")  # nur englische Titel
ENGLISH = ("gehoert", *AWARDS)  # Meistgehörtes zeigt Audible nur im US-Store, nicht auf audible.de und audible.fr
KINDS = (*CHARTS, "neu", *AWARDS)
MIN_VOTES = 20  # Ersatzliste: darunter ist ein Titel kein Bestseller
AUDIE_INDEX = "https://www.audiopub.org/audie-awards-winners"
AUDIE_FROM = 2021  # ältere Seiten sind anders aufgebaut
GOODREADS = "https://www.goodreads.com/choiceawards/"
GOODREADS_FROM = 2011
YEAR_FROM = 2023
NEW_DAYS = 60  # so lange gilt ein Titel als neu erschienen
YEAR_CATS = {"fiction": "Fiction", "mystery-thriller": "Mystery & Thriller", "sci-fi-fantasy": "Sci-Fi & Fantasy", "romance": "Romance",
             "romantasy": "Romantasy", "horror": "Horror", "young-adult": "Young Adult", "kids-family": "Kids & Family", "nonfiction": "Nonfiction",
             "bios-memoirs": "Bios & Memoirs", "celeb-memoirs": "Celebrity Memoirs", "well-being": "Well-Being"}

DOWN_S = 600  # so lange fragt ABW eine Charts-Seite nach einer Störung nicht erneut
_down: dict[str, float] = {}

_http = httpx.Client(timeout=30, follow_redirects=True,
                     headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) abw", "Accept-Language": "en,de;q=0.8,fr;q=0.7"})


def _page(url: str) -> str | None:
    """Seite holen; None, wenn es sie nicht gibt. Audible schickt Besucher aus anderen Ländern in deren Store: dann
    einmal die Startseite mit der Länderwahl öffnen (das Cookie merkt sie sich) und die Seite erneut holen."""
    host, chosen = urlsplit(url).hostname, False
    for attempt in range(3):
        try:
            r = _http.get(url)
        except httpx.TimeoutException:
            continue
        if r.status_code in (429, 500, 502, 503):
            time.sleep(1.5 * (attempt + 1))
            continue
        if r.status_code == 404:
            return None
        r.raise_for_status()
        if r.url.host == host:
            return r.text
        if chosen:
            break
        chosen = True
        _http.get(f"https://{host}/", params={"ipRedirectOverride": "true"})
    raise RuntimeError(f"{host} antwortet nicht mit der gewünschten Seite")


def _unique(found) -> list[str]:
    return list(dict.fromkeys(found))


def _items(lang: str, asins: list[str]) -> list[dict]:
    """Angaben zu den Titeln aus dem Katalog, in der Reihenfolge der Liste, nur in der Sprache des Stores."""
    got = {}
    for i in range(0, len(asins), 50):
        d = audible._get(lang, "/1.0/catalog/products", asins=",".join(asins[i:i + 50]), response_groups=audible.GROUPS + ",category_ladders")
        got.update({p["asin"]: audible.brief(p, lang) for p in d.get("products", []) if p.get("asin") and p.get("title")})
    return [got[a] for a in asins if a in got and got[a]["language"] == config.AUDIBLE_LANG[lang]]


# ---------- Charts ----------

def genres(lang: str) -> list[dict]:
    """Hauptgenres des Stores; dieselben Nummern gelten für die Charts-Seiten."""
    def fetch():
        d = audible._get(lang, "/1.0/catalog/categories")
        return [{"key": c["id"], "name": c["name"]} for c in d.get("categories") or [] if re.fullmatch(r"\d+", str(c.get("id") or ""))]
    return audible._cached(f"genres:list:{lang}", 24 * 7, fetch)


def _chart(kind: str, lang: str, genre: str) -> list[dict]:
    base = config.MARKETPLACE[lang].replace("//api.", "//www.")
    path = CHARTS[kind]
    if genre:
        # Name und Nummer des Genres müssen beide stimmen, sonst zeigt Audible stillschweigend die Gesamtliste. Darum die
        # Adresse von der Übersicht nehmen: «/charts/best/<Name>/<Nummer>», bei Meistgehörtem «/charts/<Name>/<Nummer>»
        prefix = "/charts/best/" if kind == "bestseller" else "/charts/"
        links = _keep(f"charts:links:{kind}:{lang}", 24 * 7, lambda: dict(
            (n, m) for m, n in re.findall(rf'href="({prefix}[^/"?]+/(\d+))', _page(base + path) or "")))
        path = links.get(genre)
        if not path:
            return []
    return _items(lang, _unique(re.findall(r'id="product-list-item-([A-Z0-9]{10})"', _page(base + path) or "")))


def _catalog(kind: str, lang: str, genre: str) -> list[dict]:
    """Listen aus der Schnittstelle, beide aus ihrer Bestseller-Sortierung: als Ersatz für die Charts Titel mit genügend
    Stimmen, als Neuerscheinungen die der letzten Wochen, neueste zuerst. (Nach Datum sortiert liefert Audible zuerst
    Hunderte Vorbestellungen.)"""
    today = date.today()
    lo, hi = (today - timedelta(days=NEW_DAYS)).isoformat(), today.isoformat()

    def fetch(page: int) -> list[dict]:
        d = audible._get(lang, "/1.0/catalog/products", num_results=50, page=page, products_sort_by=audible.LISTS["bestseller"],
                         response_groups=audible.GROUPS + ",category_ladders", **({"category_id": genre} if genre else {}))
        return [audible.brief(p, lang) for p in d.get("products", [])]
    with ThreadPoolExecutor(4) as ex:
        found = [b for page in ex.map(fetch, range(8)) for b in page]
    out = {b["asin"]: b for b in found if b["title"] and b["language"] == config.AUDIBLE_LANG[lang] and (b["release_date"] or "9") <= hi
           and (b["release_date"] >= lo if kind == "neu" else (b["ratings"] or 0) >= MIN_VOTES)}
    items = list(out.values())
    return sorted(items, key=lambda b: b["release_date"], reverse=True)[:60] if kind == "neu" else items[:40]


# ---------- Bestenlisten ----------

def _head(title: str) -> str:
    """Haupttitel ohne Untertitel und Zusätze in Klammern, zum Vergleichen."""
    return db.norm(re.split(r":| - ", re.sub(r"[\[(][^\])]*[\])]", " ", title or ""))[0])


def _surnames(names) -> set[str]:
    return {db.norm(w[-1]) for n in names if (w := re.sub(r"[.,]", " ", n).split())}


def _find(title: str, authors: list[str], read_by: str = "") -> dict | None:
    """Preisgekröntes Buch im englischen Katalog: gleicher Haupttitel und ein gemeinsamer Autor. Bei mehreren Ausgaben die
    des genannten Sprechers (Hörbuchpreise gelten der Lesung), sonst die meistbewertete."""
    want, who = _head(title), _surnames(authors)
    if not want or not who:
        return None
    try:
        d = audible._get("en", "/1.0/catalog/products", title=re.split(r":| - ", title)[0].strip(), author=authors[0], num_results=20,
                         response_groups=audible.GROUPS + ",category_ladders")
    except httpx.HTTPError:
        return None
    hits = [p for p in d.get("products", []) if p.get("asin") and p.get("language") == config.AUDIBLE_LANG["en"] and p.get("format_type") != "abridged"
            and _head(p.get("title")) == want and who & _surnames(a["name"] for a in p.get("authors") or [])]
    found = [audible.brief(p, "en") for p in hits]
    spoken = {db.norm(w) for w in re.split(r"[\s,.&]+", read_by)}
    return max(found, key=lambda b: (bool(_surnames(b["narrator"].split(",")) & spoken), b["ratings"] or 0)) if found else None


def _match(entries: list[dict]) -> list[dict]:
    """Einträge einer Bestenliste mit ihrem Hörbuch; was Audible nicht führt, fällt weg. `award` = Anzeige auf der Karte."""
    with ThreadPoolExecutor(6) as ex:
        found = list(ex.map(lambda e: _find(e["title"], e["authors"], e.get("read_by", "")), entries))
    out: dict[str, dict] = {}
    for e, b in zip(entries, found):
        if b:
            out.setdefault(b["asin"], {**b, "award": e["award"]})
    return list(out.values())


def _best_of_year(year: int, cat: str) -> list[dict]:
    text = _page(f"https://www.audible.com/blog/article-{year}-best-{cat}-audiobooks")
    asins = _unique(re.findall(r'href="[^"]*/pd/[^"?]*?([A-Z0-9]{10})(?=[?"])', text or ""))
    # Im Text verlinkt Audible auch ältere Bücher derselben Autoren
    return [b for b in _items("en", asins) if f"{year - 1}-10-01" <= (b["release_date"] or "") <= f"{year}-12-31"]


def _goodreads_name(slug: str) -> str:
    """Anzeige einer Kategorie aus ihrer Adresse («readers-favorite-ya-fiction-books-2025» → «Young Adult Fiction»)."""
    name = re.sub(r"^(?:readers-favorite|best)-|(?:-books)?-20\d\d$", "", slug)
    name = re.sub(r"^ya-", "young-adult-", re.sub(r"-bio$", "-biography", name)).replace("-and-", "-")
    return name.replace("-", " ").title()


def _goodreads_cats(year: int) -> list[dict]:
    def fetch():
        slugs = _unique(re.findall(rf"choiceawards/((?:readers-favorite|best)-[a-z0-9-]+-{year})", _page(f"{GOODREADS}best-books-{year}") or ""))
        return sorted(({"key": s, "name": _goodreads_name(s)} for s in slugs if not s.startswith(("best-books-", "best-of-the-best"))), key=lambda x: x["name"])
    return audible._cached(f"charts:goodreads:{year}", 24 * 7, fetch)


def goodreads_entries(text: str) -> list[dict]:
    """Nominierte einer Kategorie («Titel by Autor»), nach Stimmen; der erste ist der Gewinner."""
    out = []
    for m in re.findall(r"class=['\"]answerWrapper(?:__\w+)?['\"].*?<img[^>]*\btitle=\"([^\"]+)\"", text, re.S):
        title, sep, author = " ".join(html.unescape(m).split()).rpartition(" by ")
        if sep:
            out.append({"title": title, "authors": [author], "award": "won" if not out else "nominated"})
    return out


def _audie_pages() -> dict[str, str]:
    """Jahr -> Seite der Gewinner. Die Adressen folgen keinem Muster und stehen nur auf der Übersicht."""
    def fetch():
        out = {}
        for href in re.findall(r'href="([^"]+)"', _page(AUDIE_INDEX) or ""):
            m = re.fullmatch(r"(?:https://www\.audiopub\.org)?(/(20\d\d)-?aud[a-z0-9-]*)", href)
            if m and int(m.group(2)) >= AUDIE_FROM:
                out.setdefault(m.group(2), "https://www.audiopub.org" + m.group(1))
        return out
    return audible._cached("charts:audie:pages", 24 * 7, fetch)


AUDIE_HEAD = re.compile(r"^(.{3,80}?)\s+(WINNER|FINALIST)S?$")
NARRATOR_CAT = re.compile(r"Narrator|New Voice")  # Preise für Sprecher: «Name for Titel»
AUDIE_BY = re.compile(r"^(?:written|created|adapted|edited)?(?:\s*(?:and|,)\s*(?:narrated|read|performed))?\s*by\s*(.*)", re.I)
AUDIE_CUT = re.compile(r"[,;]?\s*\b(?:narrated|performed|read|adapted|edited|translated|foreword|published|adaptation|introduction)\b.*", re.I)


def audie_entries(text: str) -> list[dict]:
    """Gewinner und Nominierte aus der von Hand gesetzten Seite: Überschrift «FANTASY WINNER», dann je Buch Titel,
    «By …», «Narrated by …», «Published by …». Bei Sprecherpreisen steht der Titel nach «for»."""
    text = re.sub(r"(?s)<(script|style|svg|header|footer)\b.*?</\1>", " ", text)
    lines = [x for raw in html.unescape(re.sub(r"<[^>]+>", "\n", text)).split("\n") if (x := " ".join(raw.replace("\u200b", "").split()))]
    out, cat, won, buf, done = [], None, False, [], False
    for line in lines:
        if m := AUDIE_HEAD.match(line):
            # Überschriften stehen in Grossbuchstaben, manche Titel («FINDING ME») aber auch: darum zählt das letzte Wort
            cat, won, buf, done = m.group(1).strip(" :").title().replace("'S", "'s"), m.group(2) == "WINNER", [], False
            continue
        if cat is None or line in ("(", ")", "Audio", "(Audio)", "Review", "AudioFile", "AudioFile Review"):
            continue
        if not done and buf and (m := AUDIE_BY.match(line)):
            title, read_by = " ".join(buf).strip(" ,"), line
            if NARRATOR_CAT.search(cat) and (cut := re.split(r"(?:^|\s)[Ff]or\s", title, maxsplit=1))[1:]:
                title, read_by = cut[1], cut[0]
            names = [n.strip() for n in re.split(r",|&|\band\b|\bwith\b", AUDIE_CUT.sub("", m.group(1))) if n.strip()]
            if title and names:
                out.append({"cat": cat, "title": title, "authors": names, "award": "won" if won else "nominated",
                            "read_by": read_by})
            done = True
        elif done and out and not NARRATOR_CAT.search(cat):
            out[-1]["read_by"] += " " + line
        if re.search(r"published\s*by", line, re.I):
            buf, done = [], False
        elif not done:
            buf.append(line)
    return out


def _audie_year(year: int) -> list[dict]:
    def fetch():
        url = _audie_pages().get(str(year))
        return audie_entries(_page(url) or "") if url else []
    return audible._cached(f"charts:audie:{year}", 24 * 7, fetch)


# ---------- Zusammen ----------

def years(kind: str) -> list[int]:
    today = date.today()
    last = today.year if today.month == 12 else today.year - 1  # die Listen des Jahres erscheinen Ende November bis Anfang Dezember
    if kind == "audie":
        return sorted((int(y) for y in _audie_pages()), reverse=True)
    return list(range(last, (YEAR_FROM if kind == "jahr" else GOODREADS_FROM) - 1, -1))


def get(kind: str, lang: str, cat: str = "", year: int | None = None) -> dict:
    """Eine Topliste samt Auswahl: {items, categories, category, years, year, fallback}. Unbekannte Auswahl fällt auf die erste zurück."""
    if kind not in KINDS or lang not in config.CONTENT_LANGS or kind in ENGLISH and lang != "en":
        raise ValueError("Liste nicht vorhanden")
    out: dict = {"years": [], "year": None, "fallback": False}
    if kind in AWARDS:
        out["years"] = years(kind)
        out["year"] = year = year if year in out["years"] else next(iter(out["years"]), None)
        if not year:
            return {**out, "categories": [], "category": "", "items": []}
        cats = [{"key": k, "name": n} for k, n in YEAR_CATS.items()] if kind == "jahr" else _goodreads_cats(year) if kind == "goodreads" \
            else [{"key": "", "name": ""}, *({"key": c, "name": c} for c in _unique(e["cat"] for e in _audie_year(year)))]
    else:
        cats = [{"key": "", "name": ""}, *genres(lang)]
    if not any(c["key"] == cat for c in cats):
        # Goodreads benennt Kategorien je Jahr anders: beim Jahreswechsel dieselbe nach dem Namen suchen
        cat = next((c["key"] for c in cats if kind == "goodreads" and cat and _goodreads_name(cat) == c["name"]), None) \
            or next((c["key"] for c in cats if c["name"] == "Fiction"), cats[0]["key"] if cats else "")
    out.update(categories=cats, category=cat)
    key = f"charts:{kind}:{lang}:{cat}:{year or ''}"
    if kind in CHARTS:
        def fetch():
            if time.time() - _down.get(key, 0) < DOWN_S:
                return None
            try:
                if items := _chart(kind, lang, cat):
                    return items
            except (httpx.HTTPError, RuntimeError):
                pass
            _down[key] = time.time()
            return None
        # Audibles Webseite antwortet zeitweise mit 503: dann lieber die Liste der letzten Tage als den Ersatz
        items = _keep(key, 12, fetch) or audible._cached(key + ":zuletzt", 24 * 14, lambda: [])
        if items:
            db.conn().execute("INSERT OR REPLACE INTO cache SELECT ?, value, fetched_at FROM cache WHERE key=?", (key + ":zuletzt", key))
        else:
            out["fallback"] = True
            items = _keep(key + ":ersatz", 2, lambda: _catalog(kind, lang, cat)) or []
        return {**out, "items": items}
    if kind == "neu":
        return {**out, "items": _keep(key, 12, lambda: _catalog("neu", lang, cat)) or []}
    if kind == "jahr":
        fetch = lambda: _best_of_year(year, cat)
    elif kind == "goodreads":
        fetch = lambda: _match(goodreads_entries(_page(GOODREADS + cat) or ""))
    else:  # ohne Kategorie: die Gewinner aller Kategorien
        fetch = lambda: _match([e for e in _audie_year(year) if (e["cat"] == cat if cat else e["award"] == "won")])
    return {**out, "items": _keep(key, 24 * (2 if year >= date.today().year else 30), fetch) or []}


def _keep(key: str, hours: float, fetch):
    """Wie `audible._cached`, merkt sich aber keine leere Liste: sie ist meist eine Störung oder noch nicht erschienen."""
    value = audible._cached(key, hours, fetch)
    if not value:
        db.conn().execute("DELETE FROM cache WHERE key=?", (key,))
    return value
