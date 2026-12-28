"""Lesung je Band: Audible führt zu vielen Bänden mehrere ungekürzte Ausgaben mit verschiedenen Sprechern (Millennium:
Simon Vance und Saul Reichlin) in derselben Serienliste. Dieses Modul zeigt sie je Band und merkt sich die Wahl.

- Regel je Fassung (`edition.pref_narr`): leer = Sprecher, der die meisten vorhandenen Bände liest; sonst ein fester Name.
  Sie gilt für fehlende Bände, wenn Audible den Band mit diesem Sprecher führt, sonst zählt die Auswahl von `audible.pick`.
- Wahl je Band (`volume_pick`): geht der Regel vor und überlebt den Serienabgleich.
- Vorhandene Bände: `correct` stellt die Angaben in Audiobookshelf auf die Ausgabe um, die wirklich im Ordner liegt.
"""
import json
from collections import Counter
from datetime import datetime, timezone

from . import abs as abs_mod
from . import asinmatch, audible, config, db, variants

CACHE_H = 24 * 7
SAME = 0.03  # gleicher Sprecher und so nahe Laufzeit: dieselbe Aufnahme unter zweiter Nummer
FITS = 0.02  # Laufzeit der Dateien passt zur Ausgabe
FIELDS = ("asin", "title", "subtitle", "author", "narrator", "sequence", "release_date", "runtime_min", "cover_url",
          "rating", "ratings", "series_all", "language", "content_type", "format_type")
BUSY = "('queued','downloading','arrived','verified','review','imported')"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------- Katalog ----------

def _key(lang: str, series_asin: str) -> str:
    return f"versions:{lang}:{series_asin}"


def remember(lang: str, series_asin: str, children: list[dict]) -> None:
    """Serienliste aus dem Abgleich behalten: die Ansicht der Lesungen braucht dann keine eigene Abfrage."""
    db.conn().execute("INSERT OR REPLACE INTO cache VALUES(?,?,?)",
                      (_key(lang, series_asin), json.dumps([{k: ch.get(k) for k in FIELDS} for ch in children], ensure_ascii=False), _now()))


def catalog(ed, fetch: bool = True) -> list[dict]:
    """Alle Einträge der Audible-Serie einer Fassung. fetch=False: nur, was schon bekannt ist (Suche, ohne Netz)."""
    if not ed or not ed["audible_asin"]:
        return []
    if not fetch:
        row = db.conn().execute("SELECT value FROM cache WHERE key=?", (_key(ed["lang"], ed["audible_asin"]),)).fetchone()
        return json.loads(row["value"]) if row else []
    return audible._cached(_key(ed["lang"], ed["audible_asin"]), CACHE_H,
                           lambda: [{k: ch.get(k) for k in FIELDS} for ch in audible.series_children(ed["lang"], ed["audible_asin"])[1]])


def _reading(ch: dict, lang: str) -> bool:
    """Lesung mit bekanntem Sprecher: keine fremde Sprache, kein Hörspiel, kein leerer Platzhalter des Katalogs."""
    return bool(ch.get("asin") and ch.get("narrator")) and ch.get("language") == config.AUDIBLE_LANG[lang] \
        and ch.get("content_type") in (None, "Product") and not variants.is_drama(ch.get("title"), ch.get("narrator"))


def _near(a: int | None, b: int | None, tol: float) -> bool:
    return not a or not b or abs(a - b) <= tol * max(a, b)


def distinct(cands: list[dict], current: str | None = None) -> list[dict]:
    """Dieselbe Aufnahme steht oft unter mehreren Nummern: je Aufnahme ein Eintrag, zuerst die schon geführte Nummer,
    sonst die mit den meisten Bewertungen."""
    out: list[dict] = []
    for ch in sorted(cands, key=lambda x: (x["asin"] != current, -(x.get("ratings") or 0))):
        if not any(variants.narr_key(o["narrator"]) == variants.narr_key(ch["narrator"]) and _near(o["runtime_min"], ch["runtime_min"], SAME)
                   and (o.get("format_type") == "abridged") == (ch.get("format_type") == "abridged") for o in out):
            out.append(ch)
    return sorted(out, key=lambda x: (x.get("format_type") == "abridged", -(x["runtime_min"] or 0)))


def _public(ch: dict) -> dict:
    return {"asin": ch["asin"], "title": ch["title"], "narrator": ch["narrator"], "runtime_min": ch.get("runtime_min"),
            "abridged": ch.get("format_type") == "abridged", "release_date": ch.get("release_date"), "cover_url": ch.get("cover_url")}


# ---------- Regel und Wahl ----------

def majority(c, edition_id: int) -> dict | None:
    """Sprecher von mehr als der Hälfte der vorhandenen Bände: {'key', 'name', 'count', 'total'}."""
    names: dict[str, str] = {}
    n: Counter = Counter()
    for b in c.execute("SELECT title, narrator FROM book WHERE edition_id=? AND owned=1", (edition_id,)):
        k = variants.narr_key(b["narrator"])
        if k and not variants.is_drama(b["title"], b["narrator"]):
            n[k] += 1
            names.setdefault(k, b["narrator"].split(",")[0].strip())
    if not n:
        return None
    k, count = n.most_common(1)[0]
    total = sum(n.values())
    return {"key": k, "name": names[k], "count": count, "total": total} if count * 2 > total else None


def wanted_key(c, ed) -> str:
    """Schlüssel des Sprechers, den fehlende Bände dieser Fassung haben sollen, oder leer."""
    if ed["drama"]:
        return ""
    if name := ed["pref_narr"] or ed["narr"]:
        return variants.narr_key(name)
    m = majority(c, ed["id"])
    return m["key"] if m else ""


def picks(c, edition_id: int) -> dict[tuple, dict]:
    """Von Hand gewählte Ausgaben: (Band, Teil) -> Katalogeintrag."""
    return {(r["seq"], r["part"] or None): json.loads(r["data"]) for r in c.execute("SELECT * FROM volume_pick WHERE edition_id=?", (edition_id,))}


def preferred(cands: list[dict], key: str) -> list[dict]:
    """Nur die Ausgaben mit dem gewünschten Sprecher, wenn es welche gibt (ungekürzt), sonst alle."""
    hit = [x for x in cands if key and key in variants.narr_keys(x.get("narrator")) and x.get("format_type") != "abridged"]
    return hit or cands


def search_context(c, b) -> dict:
    """Für die Suche: Wer eine Lesung ausdrücklich gewählt hat (Band oder feste Regel), will keine andere. Andere
    Sprecher desselben Bandes kommen aus der gemerkten Serienliste."""
    if not b["edition_id"] or b["seq"] is None or not b["narrator"]:
        return {}
    ed = c.execute("SELECT * FROM edition WHERE id=?", (b["edition_id"],)).fetchone()
    part = variants.part_of(b["title"])
    if not ed or b["owned"] or not (ed["pref_narr"] or (b["seq"], part) in picks(c, ed["id"])):
        return {}
    own = variants.narr_key(b["narrator"])
    others = {variants.narr_key(x["narrator"]): x["narrator"].split(",")[0].strip() for x in catalog(ed, fetch=False)
              if db.parse_seq(x["sequence"]) == b["seq"] and _reading(x, ed["lang"])}
    others.pop(own, None)
    return {"want_narr": b["narrator"].split(",")[0].strip(), "other_narrs": list(others.values())} if others else {}


def _edition(c, series_id: int, edition_id: int):
    ed = c.execute("SELECT * FROM edition WHERE id=? AND series_id=?", (edition_id, series_id)).fetchone()
    if not ed:
        raise LookupError("Fassung nicht gefunden")
    return ed


def overview(series_id: int, edition_id: int) -> dict:
    """Lesungen aller Bände einer Fassung samt Regel."""
    c = db.conn()
    ed = _edition(c, series_id, edition_id)
    belongs = variants.merge_filter(c, ed)
    by_seq: dict[float, list[dict]] = {}
    for ch in catalog(ed):
        seq = db.parse_seq(ch["sequence"])
        if seq is not None and _reading(ch, ed["lang"]) and variants.part_of(ch["title"]) is None and belongs(ch):
            by_seq.setdefault(seq, []).append(ch)
    want, chosen = wanted_key(c, ed), picks(c, edition_id)
    vols, names, seen = [], Counter(), {}
    for b in c.execute("SELECT * FROM book WHERE edition_id=? AND seq IS NOT NULL ORDER BY seq, owned DESC, id", (edition_id,)):
        if variants.part_of(b["title"]) is not None or b["seq"] in seen and not b["owned"]:
            continue
        seen[b["seq"]] = True
        found = distinct(by_seq.get(b["seq"], []), b["asin"])
        current = _current(b, found)
        has_want = any(want in variants.narr_keys(x["narrator"]) for x in found) if want else False
        vols.append({"book_id": b["id"], "sequence": b["sequence"], "title": b["title"], "owned": bool(b["owned"]), "narrator": b["narrator"],
                     "current": current, "picked": (b["seq"], None) in chosen and not b["owned"],
                     "odd": bool(b["owned"] and want and has_want and b["narrator"] and want not in variants.narr_keys(b["narrator"])),
                     "versions": [_public(x) for x in found]})
    label: dict[str, str] = {}
    for lst in by_seq.values():
        for k, name in {variants.narr_key(x["narrator"]): x["narrator"].split(",")[0].strip() for x in lst if x.get("format_type") != "abridged"}.items():
            names[k] += 1
            label.setdefault(k, name)
    m = majority(c, edition_id)
    options = [label[k] for k, _ in names.most_common(6)]
    if ed["pref_narr"] and variants.narr_key(ed["pref_narr"]) not in {variants.narr_key(o) for o in options}:
        options.append(ed["pref_narr"])
    return {"rule": {"narrator": ed["pref_narr"], "locked": ed["narr"], "options": options,
                     "majority": {k: m[k] for k in ("name", "count", "total")} if m else None}, "volumes": vols}


def _current(b, found: list[dict]) -> str | None:
    """Welche der gezeigten Ausgaben das Buch ist: nach Nummer, sonst nach Sprecher (und bei mehreren nach Laufzeit)."""
    if any(x["asin"] == b["asin"] for x in found):
        return b["asin"]
    same = [x for x in found if variants.narr_key(x["narrator"]) == variants.narr_key(b["narrator"])]
    same.sort(key=lambda x: abs((x["runtime_min"] or 0) - (b["runtime_min"] or 0)))
    return same[0]["asin"] if same else None


def _resync(c, edition_id: int) -> str:
    """Serienabgleich mit der neuen Wahl. Bände, die dabei eine andere Ausgabe bekommen, werden neu gesucht."""
    before = {r["id"]: r["asin"] for r in c.execute("SELECT id, asin FROM book WHERE edition_id=? AND owned=0", (edition_id,))}
    state = audible.sync_edition(edition_id)
    changed = [r["id"] for r in c.execute("SELECT id, asin FROM book WHERE edition_id=? AND owned=0", (edition_id,)) if before.get(r["id"], r["asin"]) != r["asin"]]
    for bid in changed:
        for table in ("book_search", "book_result"):
            c.execute(f"DELETE FROM {table} WHERE book_id=?", (bid,))
    if state != "ok":
        return "Gespeichert. Audible antwortet gerade nicht, die Bände folgen beim nächsten Serienabgleich"
    if not changed:
        return "Gespeichert"
    return "Gespeichert, 1 fehlender Band umgestellt" if len(changed) == 1 else f"Gespeichert, {len(changed)} fehlende Bände umgestellt"


def set_rule(series_id: int, edition_id: int, narrator: str | None) -> str:
    c = db.conn()
    ed = _edition(c, series_id, edition_id)
    if ed["narr"] and narrator:
        raise ValueError("Diese Fassung ist schon an einen Sprecher gebunden")
    c.execute("UPDATE edition SET pref_narr=? WHERE id=?", ((narrator or "").strip()[:120] or None, edition_id))
    return _resync(c, edition_id)


def _book(c, book_id: int) -> dict:
    b = c.execute("SELECT * FROM book WHERE id=?", (book_id,)).fetchone()
    if not b:
        raise LookupError("Buch nicht gefunden")
    return dict(b)


def _found(c, b: dict) -> list[dict]:
    """Ausgaben eines Buchs: aus der Serienliste und aus der Titelsuche (gekürzte, Einzelbücher)."""
    lang, cands = b["lang"], {}
    ed = c.execute("SELECT * FROM edition WHERE id=?", (b["edition_id"],)).fetchone() if b["edition_id"] else None
    part = variants.part_of(b["title"])
    if ed and b["seq"] is not None:
        for ch in catalog(ed):
            if db.parse_seq(ch["sequence"]) == b["seq"] and variants.part_of(ch["title"]) == part:
                cands[ch["asin"]] = ch
    for p in asinmatch._search(lang, b):
        pts, why = asinmatch.score({**b, "narrator": None, "runtime_min": None}, p)
        if pts <= -99 or "Titel anders" in why or "Titel ähnlich" in why or "Band anders" in why or variants.part_of(p.get("title")) != part:
            continue
        cands.setdefault(p["asin"], {**audible.brief(p, lang), "content_type": p.get("content_type"), "format_type": p.get("format_type")})
    if audible.ASIN_OK.match(b["asin"] or "") and b["asin"] not in cands:
        for p in audible.products(lang, [b["asin"]]):
            if p.get("title"):
                cands[p["asin"]] = {**audible.brief(p, lang), "content_type": p.get("content_type"), "format_type": p.get("format_type")}
    return [x for x in cands.values() if _reading(x, lang)]


def for_book(book_id: int) -> dict:
    """Ausgaben zum Auswählen. Bei einem vorhandenen Buch mit dem Vergleich zur Spielzeit der Dateien."""
    c = db.conn()
    b = _book(c, book_id)
    found = distinct(_found(c, b), b["asin"])
    if b["owned"] and b["runtime_min"]:
        found.sort(key=lambda x: abs((x["runtime_min"] or 10**6) - b["runtime_min"]))
    out = []
    for x in found:
        v = _public(x)
        if b["owned"] and b["runtime_min"] and x["runtime_min"]:
            v["diff_min"] = b["runtime_min"] - x["runtime_min"]
            v["fits"] = abs(v["diff_min"]) <= FITS * x["runtime_min"]
        out.append(v)
    return {"book_id": book_id, "title": b["title"], "narrator": b["narrator"], "owned": bool(b["owned"]), "runtime_min": b["runtime_min"],
            "current": _current(b, found), "versions": out}


def version(book_id: int, asin: str) -> dict:
    """Eine Ausgabe dieses Buchs aus dem Katalog, ohne etwas umzustellen."""
    c = db.conn()
    ch = next((x for x in _found(c, _book(c, book_id)) if x["asin"] == asin), None)
    if not ch:
        raise ValueError("Diese Ausgabe gehört nicht zu diesem Buch")
    return ch


def choose(book_id: int, asin: str) -> str:
    """Ausgabe für ein Buch festlegen: fehlender Band wird in dieser Lesung gesucht, vorhandenes Buch berichtigt."""
    c = db.conn()
    b = _book(c, book_id)
    ch = next((x for x in _found(c, b) if x["asin"] == asin), None)
    if not ch:
        raise ValueError("Diese Ausgabe gehört nicht zu diesem Buch")
    if b["owned"]:
        return correct(c, b, ch)
    return pick(c, b, ch)


def pick(c, b: dict, ch: dict) -> str:
    if c.execute(f"SELECT 1 FROM download WHERE book_id=? AND state IN {BUSY}", (b["id"],)).fetchone():
        raise ValueError("Für dieses Buch läuft gerade ein Download oder eine Ablage")
    if b["edition_id"] and b["seq"] is not None:
        c.execute("INSERT OR REPLACE INTO volume_pick(edition_id, seq, part, asin, data, at) VALUES(?,?,?,?,?,?)",
                  (b["edition_id"], b["seq"], variants.part_of(b["title"]) or 0, ch["asin"],
                   json.dumps({k: ch.get(k) for k in FIELDS}, ensure_ascii=False), _now()))
    # Zeile gleich umstellen: der Abgleich findet sie dann über die Nummer und bestätigt sie nur
    c.execute("UPDATE book SET asin=?, title=?, subtitle=?, narrator=?, release_date=?, runtime_min=?, audible_min=?, cover_url=?,"
              " audible_rating=?, audible_ratings=? WHERE id=?",
              (ch["asin"], ch["title"], ch.get("subtitle"), ch["narrator"], ch.get("release_date"), ch.get("runtime_min"), ch.get("runtime_min"),
               ch.get("cover_url"), ch.get("rating"), ch.get("ratings") or 0, b["id"]))
    for table in ("book_search", "book_result"):
        c.execute(f"DELETE FROM {table} WHERE book_id=?", (b["id"],))
    return f"Gesucht wird jetzt die Fassung von {ch['narrator'].split(',')[0].strip()}"


def unpick(book_id: int) -> str:
    """Wahl für diesen Band aufheben: die Regel der Serie gilt wieder."""
    c = db.conn()
    b = _book(c, book_id)
    if not b["edition_id"] or b["seq"] is None:
        raise ValueError("Für dieses Buch gibt es keine Regel der Serie")
    c.execute("DELETE FROM volume_pick WHERE edition_id=? AND seq=? AND part=?", (b["edition_id"], b["seq"], variants.part_of(b["title"]) or 0))
    return _resync(c, b["edition_id"])


# ---------- Vorhandenes Buch berichtigen ----------

def correct(c, b: dict, ch: dict) -> str:
    """Angaben der gewählten Ausgabe übernehmen (Audiobookshelf und ABW) und den Ordner danach benennen. Serie und
    Tondateien bleiben. Die bisherigen Angaben stehen im Änderungsverlauf und lassen sich dort zurückholen."""
    from . import journal, restructure
    if not b["abs_item_id"]:
        raise ValueError("Das Buch ist in Audiobookshelf nicht vorhanden")
    if c.execute(f"SELECT 1 FROM download WHERE book_id=? AND state IN {BUSY}", (b["id"],)).fetchone():
        raise ValueError("Für dieses Buch läuft gerade ein Download oder eine Ablage")
    tidy = not _folder_plan(c, b["id"])  # lag der Ordner bisher nach dem Schema? Nur dann zieht er mit um
    item = f"/api/items/{b['abs_item_id']}"
    names = [n.strip() for n in ch["narrator"].split(",") if n.strip()]
    with abs_mod._client() as http:
        journal.Batch("asin", f"Fassung berichtigt: {b['title']}").record(http, b["id"], b["abs_item_id"], cover=True)
        md = http.get(item).raise_for_status().json()["media"]["metadata"]
        # Der Match kann eine Ausgabe anderer Regionen nicht kennen; Titel, Sprecher und Nummer setzt ABW darum immer selbst
        keep = {"series": [{"name": s["name"], "sequence": s.get("sequence")} for s in md.get("series") or []],
                "asin": ch["asin"], "title": ch["title"], "narrators": names}
        try:
            http.post(f"{item}/match", json={"provider": config.ABS_PROVIDER[b["lang"]], "asin": ch["asin"],
                                             "overrideCover": True, "overrideDetails": True}).raise_for_status()
        finally:
            http.patch(f"{item}/media", json={"metadata": keep}).raise_for_status()
    c.execute("UPDATE book SET asin=?, title=?, narrator=?, audible_min=?, audible_rating=?, audible_ratings=? WHERE id=?",
              (ch["asin"], ch["title"], ", ".join(names), ch.get("runtime_min"), ch.get("rating"), ch.get("ratings") or 0, b["id"]))
    c.execute("INSERT OR REPLACE INTO asin_check(book_id, asin, state, checked_at) VALUES(?,?,'kept',?)", (b["id"], ch["asin"], _now()))
    done = f"Fassung von {names[0]} übernommen"
    plan = _folder_plan(c, b["id"])
    if not plan:
        return done
    if not tidy or plan["problems"] or not config.IMPORT_ENABLED:
        return f"{done}. Der Ordner behält seinen Namen, siehe Ordnerprüfung"
    try:
        restructure.move(b["id"])
    except Exception as exc:  # noqa: BLE001 - die Angaben stimmen schon, der Ordner lässt sich in der Ordnerprüfung nachholen
        return f"{done}. Der Ordner liess sich nicht umbenennen: {exc}"
    return f"{done}, Ordner umbenannt"


def replaced(book: dict, alt: dict) -> None:
    """Nach dem Ersetzen durch eine andere Lesung: Sprecher und Audible-Nummer in ABW und Audiobookshelf umstellen. In der
    metadata.json stehen sie schon; gelingt der Aufruf hier nicht, liest Audiobookshelf sie beim Einlesen von dort."""
    from . import journal
    c = db.conn()
    c.execute("UPDATE book SET asin=?, narrator=?, audible_min=COALESCE(?, audible_min), audible_rating=NULL, audible_ratings=NULL WHERE id=?",
              (alt["asin"], alt.get("narrator"), alt.get("runtime_min"), book["id"]))
    c.execute("INSERT OR REPLACE INTO asin_check(book_id, asin, state, checked_at) VALUES(?,?,'kept',?)", (book["id"], alt["asin"], _now()))
    if not book.get("abs_item_id"):
        return
    try:
        with abs_mod._client() as http:
            journal.Batch("asin", f"Durch andere Lesung ersetzt: {book['title']}").record(http, book["id"], book["abs_item_id"])
            http.patch(f"/api/items/{book['abs_item_id']}/media", json={"metadata": {
                "asin": alt["asin"], "narrators": [n.strip() for n in (alt.get("narrator") or "").split(",") if n.strip()]}}).raise_for_status()
    except Exception:  # noqa: BLE001 - siehe oben
        pass


def _folder_plan(c, book_id: int) -> dict | None:
    from . import restructure
    return next((p for p in restructure._check(c, restructure._books(c, book_id)) if p["book_id"] == book_id), None)


# ---------- Handimport ----------

def volume_for(c, brief: dict):
    """Band in ABW, zu dem eine Audible-Ausgabe gehört, die dort unter anderer Nummer geführt wird."""
    seq = db.parse_seq(brief.get("sequence"))
    if seq is None or not brief.get("series"):
        return None
    eds = c.execute("SELECT id FROM edition WHERE lang=? AND (audible_asin=? OR norm=?) ORDER BY variant IS NOT NULL, id",
                    (brief["lang"], brief.get("series_asin"), db.series_key(brief["series"]))).fetchall()
    for e in eds:
        rows = c.execute("SELECT * FROM book WHERE edition_id=? AND seq=? ORDER BY owned DESC, id", (e["id"], seq)).fetchall()
        part = variants.part_of(brief["title"])
        if hit := next((r for r in rows if variants.part_of(r["title"]) == part), None):
            return hit
    return None


def with_siblings(hits: list[dict], top: int = 3) -> list[dict]:
    """Suchtreffer um die übrigen Lesungen desselben Bandes ergänzen. Audible zeigt in der Suche nur Ausgaben der eigenen
    Region, in der Serienliste aber alle."""
    out, seen = [], {h["asin"] for h in hits}
    for i, h in enumerate(hits):
        out.append(h)
        seq = db.parse_seq(h.get("sequence"))
        if i >= top or seq is None or not h.get("series_asin"):
            continue
        try:
            more = catalog({"lang": h["lang"], "audible_asin": h["series_asin"]})
        except Exception:  # noqa: BLE001 - Ergänzung, die Suche selbst hat geklappt
            continue
        same = [x for x in more if db.parse_seq(x["sequence"]) == seq and _reading(x, h["lang"]) and variants.part_of(x["title"]) == variants.part_of(h["title"])]
        for x in distinct([{**h, "content_type": None, "format_type": None}, *same], h["asin"]):
            if x["asin"] not in seen:
                seen.add(x["asin"])
                out.append({**{k: x.get(k) for k in FIELDS}, "lang": h["lang"], "series": h["series"], "series_asin": h["series_asin"], "genres": []})
    return out
