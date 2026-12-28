"""Handimport: Hörbuch-Ordner, die nicht über ABW geladen wurden, einem Buch zuordnen und wie einen Download prüfen.

Quellen sind der Eingangsordner (`ABW_IMPORT_ROOT`, nur lesend eingebunden) und Ordner in den Download-Zielen,
die zu keinem ABW-Download gehören. Beim Übernehmen wird der Ordner in einen eigenen `abw-<buch>-<zufall>`-Ordner
im Usenet-Ziel kopiert (ohne Usenet in `handimport` im Datenordner) und als angekommener Download eingetragen. Danach laufen Ankunftsprüfung, Vergleich mit dem
Bestand und Ablage wie bei jedem Download. Der Quellordner bleibt unverändert; die Kopie entfernt ABW, sobald das Buch
abgelegt und in Audiobookshelf angekommen ist (sonst später «Aufräumen»).
"""
import json
import os
import re
import secrets
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from . import config, db, plugins, scoring, verify

SKIP = re.compile(r"^(?:\.abw|@eaDir|#recycle|\.Trash|abw-|incomplete$|_UNPACK_|_FAILED_|\.usenet$)", re.I)
ASIN = re.compile(r"\[([A-Z0-9]{10})\]")  # Audible-Kennung in eckigen Klammern im Ordnernamen
OPAQUE = re.compile(r"^[a-z]{2,4}-[0-9a-f]{8}-[0-9a-f-]{20,}$", re.I)  # Ordner fremder Werkzeuge mit Kennung statt Titel
VOLUME = re.compile(r"\b(?:v|vol\.?|volume)\s?0*(\d{1,3})\b", re.I)  # «Dungeon v09», «Vol. 9»
CD = re.compile(r"^(?:(?:cd|disc|disk|disque|teil|part|partie|tl)\s*[-_.]?\s*\d+\b|\d{1,2}$)", re.I)
MAX_DEPTH = 3
INDEXER = "Handimport"  # so steht der Handimport als Download in der Datenbank
_cache: dict = {"at": 0.0, "items": []}
_jobs: dict[str, dict] = {}  # Pfad -> Stand der Kopie


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def roots() -> list[tuple[str, Path]]:
    out = []
    imp = getattr(config, "IMPORT_ROOT", None)
    if imp and Path(imp).is_dir():
        out.append(("Eingang", Path(imp)))
    out += [("Usenet", config.USENET_COMPLETE_ROOT), ("Torrent", config.TORRENT_COMPLETE_ROOT)]
    out += [(s.name, s.root) for s in plugins.sources()]
    seen, res = set(), []
    for name, p in out:
        if p and Path(p).is_dir() and str(p) not in seen:
            seen.add(str(p))
            res.append((name, Path(p)))
    return res


def _audio_here(d: Path) -> list[Path]:
    try:
        return [f for f in d.iterdir() if f.is_file() and f.suffix.lower() in verify.AUDIO]
    except OSError:
        return []


def _epubs_here(d: Path) -> list[Path]:
    try:
        return sorted(f for f in d.iterdir() if f.is_file() and f.suffix.lower() == ".epub")
    except OSError:
        return []


def _all_files(d: Path) -> list[Path]:
    """Dateien eines Ordners (rekursiv) oder die Datei selbst."""
    if d.is_file():
        return [d]
    return [Path(p) / n for p, _, names in os.walk(d) for n in names]


def _epubs(d: Path) -> list[Path]:
    return sorted(f for f in _all_files(d) if f.name.lower().endswith(".epub"))


SINGLE_FILE = {".m4b", ".m4a"}  # Formate, in denen ein ganzes Buch üblicherweise in einer Datei steckt


def _loose(root: Path) -> list[Path]:
    """Lose Dateien direkt im Eingangs- oder Download-Ordner, die je für sich ein Buch sind: jede M4B/M4A und jedes
    EPUB, eine MP3 nur, wenn sie die einzige dort ist (mehrere lose MP3 sind meist Teile eines Buchs und lassen sich
    ohne Ordner nicht sicher zusammenfassen)."""
    try:
        files = sorted(f for f in root.iterdir() if f.is_file() and not f.name.startswith(".") and not SKIP.match(f.name))
    except OSError:
        return []
    audio = [f for f in files if f.suffix.lower() in verify.AUDIO]
    single = [f for f in audio if f.suffix.lower() in SINGLE_FILE]
    rest = [f for f in audio if f not in single]
    return single + (rest if len(rest) == 1 else []) + [f for f in files if f.suffix.lower() == ".epub"]


def _subdirs(d: Path) -> list[Path]:
    try:
        return sorted(p for p in d.iterdir() if p.is_dir() and not SKIP.match(p.name))
    except OSError:
        return []


def _book_dirs(d: Path, depth: int) -> list[Path]:
    """Buchordner unterhalb von d: ein Ordner mit Audiodateien, einer, dessen Unterordner nur CDs/Teile sind, oder einer
    mit einem E-Book (EPUB) ohne Unterordner mit Ton."""
    out = []
    for sub in _subdirs(d):
        kids = _subdirs(sub)
        parts = [k for k in kids if _audio_here(k)]  # Unterordner ohne Ton («Cover», «Scans») zählen nicht
        if _audio_here(sub) or (parts and all(CD.match(k.name) for k in parts)) or (_epubs_here(sub) and not parts):
            out.append(sub)
        elif depth < MAX_DEPTH and kids:
            out += _book_dirs(sub, depth + 1)
    return out


def _size(d: Path) -> tuple[int, int]:
    if d.is_file():
        return (d.stat().st_size, 1) if d.suffix.lower() in verify.AUDIO else (0, 0)
    total = files = 0
    for p, _, names in os.walk(d):
        for n in names:
            if Path(n).suffix.lower() in verify.AUDIO:
                files += 1
                try:
                    total += os.path.getsize(os.path.join(p, n))
                except OSError:
                    pass
    return total, files


def label(d: Path) -> str:
    """Name für die Zuordnung: der Ordnername, bei Kennungen («hbo-1eeda4de-…») Album/Titel und Autor aus den Tags der ersten Datei."""
    if d.is_file():
        if d.suffix.lower() == ".epub":
            return _epub_label(d) or d.stem
        if not OPAQUE.match(d.stem):
            return d.stem
    elif not OPAQUE.match(d.name):
        return d.name if not CD.match(d.name) else d.parent.name
    first = d if d.is_file() else next((Path(p) / n for p, _, names in sorted(os.walk(d)) for n in sorted(names) if Path(n).suffix.lower() in verify.AUDIO), None)
    if not first:
        return _epub_label(d) or d.name
    try:
        tags = {k.lower(): v for k, v in (verify.probe(first).get("tags") or {}).items()}
    except Exception:  # noqa: BLE001
        tags = {}
    text = " - ".join(x for x in (tags.get("artist") or tags.get("album_artist"), tags.get("album") or tags.get("title")) if x)
    if text:
        return text
    return first.parent.name if first.parent != d else first.stem


def _epub_label(d: Path) -> str | None:
    """Autor und Titel aus dem ersten EPUB des Ordners."""
    from . import ebook
    first = next(iter(_epubs(d)), None)
    try:
        meta = ebook.read_meta(first) if first else None
    except Exception:  # noqa: BLE001
        meta = None
    if not meta or not meta.get("title"):
        return None
    return " - ".join(x for x in (", ".join(meta.get("authors") or []), meta["title"]) if x)


def _books() -> list[dict]:
    rows = db.conn().execute(
        "SELECT b.id, b.title, b.author, b.narrator, b.sequence, b.lang, b.owned, b.asin, b.num_files, b.size, b.runtime_min, b.epub, b.rel_path, b.library,"
        " e.name series, e.series_id FROM book b"
        " LEFT JOIN edition e ON e.id=b.edition_id").fetchall()
    return [{**dict(r), "_t": scoring.significant(r["title"]), "_s": scoring.significant(r["series"] or ""),
             "_a": scoring.significant(r["author"] or ""), "_k": _short(r["title"], r["series"])} for r in rows]


# Untertitel nach Doppelpunkt, Klammer oder Strich, und ohne Trennzeichen («Shogun The Epic Novel of Japan») ab dem Artikel
CUT = re.compile(r"[:(]|\s[-–—]\s|\s(?=(?:The|An?|Der|Die|Das|Eine?|Les?|La|Une?)\s)")


def _short(title: str | None, series: str | None) -> frozenset[str]:
    """Kennwörter des Titelteils, der das Buch benennt: ohne Untertitel und ohne vorangestellte Serie samt Bandnummer
    («The Asian Saga 6 - Whirlwind» → whirlwind). Leer, wenn nichts Eigenes bleibt."""
    from .ebook import NOISE
    ser = scoring.significant(series or "")
    for part in CUT.split(title or ""):
        own = scoring.significant(part)
        if own - ser - NOISE - {"book", "band", "volume", "vol", "teil"}:
            return frozenset(own)
    return frozenset()


def _short_hit(b: dict, name: str, have: set[str], nums: set[str]) -> bool:
    """Nennt der Name nur den kurzen Titel, muss alles andere stimmen: Nachname des Autors, keine andere Bandnummer
    und keine Wörter, die nicht zum Buch gehören («Dune Messiah» ist nicht «Dune: The Graphic Novel»)."""
    from . import ebook
    key = b.get("_k") or _short(b["title"], b["series"])
    if not key or not key <= have or not ebook._all_surnames(b["author"]) & set(scoring.words(name)):
        return False
    if nums and b["sequence"] and scoring.seq_key(b["sequence"]) not in nums:
        return False
    return not ebook._extra(b, ebook.AUDIO.sub(" ", re.sub(r"\([^)]*\)", " ", name)))


def _numbers(name: str) -> set[str]:
    """Zahlen im Namen, die eine Bandnummer sein können."""
    nums = scoring.numbers(name) | {x.lstrip("0") for x in re.findall(r"\b\d{1,3}\b", scoring.plain(name))}
    return nums | {x.lstrip("0") for x in VOLUME.findall(name)}


def suggest(name: str, books: list[dict], n: int = 3, ebook: bool = False) -> list[dict]:
    """Passende Bücher zum Ordnernamen: Titelwörter, Serie, Autor und Bandnummer. Fehlende Bände vor vorhandenen;
    für ein E-Book umgekehrt Hörbücher im Bestand, denen das EPUB noch fehlt (es kommt in deren Ordner).
    Steht eine ASIN in eckigen Klammern im Namen («Title [B0…]», wie Libation ablegt), kommt dieses Buch zuerst."""
    asins = set(ASIN.findall(name.upper()))
    have = scoring.significant(name)
    nums = _numbers(name)
    scored = []
    for b in books:
        if b.get("asin") and b["asin"].upper() in asins:
            scored.append((200, b))
            continue
        if not b["_t"]:
            continue
        cov = scoring.coverage(b["_t"], have)
        ser = scoring.coverage(b["_s"], have) if b["_s"] else 0
        short = False
        if cov < 0.6 and not (ser >= 0.8 and scoring.seq_key(b["sequence"]) in nums):
            if not _short_hit(b, name, have, nums):
                continue
            cov, short = 0.75, True  # hinter einem Buch, dessen Titel ganz dasteht
        pts = round(60 * cov) + (20 if b["_a"] and b["_a"] & have else 0) + (10 if ser >= 0.8 else 0)
        if b["sequence"] and scoring.seq_key(b["sequence"]) in nums:
            pts += 15
        if ebook:
            pts += 10 if b["owned"] and not b.get("epub") else -10
            if nums and b["sequence"] and scoring.seq_key(b["sequence"]) not in nums:
                pts -= 15  # der Name nennt einen anderen Band: der geht vor, auch wenn er schon ein E-Book hat
        else:
            pts -= 10 if b["owned"] else 0
        scored.append((pts, {**b, "_short": True} if short else b))
    scored.sort(key=lambda x: -x[0])
    # Sprecher und beim Bestand Dateien, Grösse und Laufzeit: so lassen sich Fassungen desselben Titels auseinanderhalten
    return [{"book_id": b["id"], "title": b["title"], "series": b["series"], "series_id": b["series_id"], "sequence": b["sequence"],
             "lang": b["lang"], "owned": bool(b["owned"]), "points": p, "narrator": b.get("narrator") or None,
             "files": b.get("num_files") if b["owned"] else None, "bytes": b.get("size") if b["owned"] else None,
             "runtime_min": b.get("runtime_min"), "epub": bool(b.get("epub")), "short": bool(b.get("_short"))} for p, b in scored[:n]]


def suggest_all(names: list[str], books: list[dict], n: int = 3, ebook: bool = False) -> list[dict]:
    """Vorschläge aus mehreren Namen derselben Quelle (Dateiname, Ordnername, Titel im EPUB): je Buch der beste."""
    best: dict[int, dict] = {}
    for name in dict.fromkeys(x for x in names if x):
        for s in suggest(name, books, n, ebook):
            if s["book_id"] not in best or s["points"] > best[s["book_id"]]["points"]:
                best[s["book_id"]] = s
    return sorted(best.values(), key=lambda s: -s["points"])[:n]


def _ebook_names(d: Path, shown: str) -> list[str]:
    """Namen eines E-Books: Ordner oder Datei, dazu Autor und Titel aus dem EPUB, wenn es nur eines ist."""
    return [shown, d.stem if d.is_file() else d.name, (_epub_label(d) if len(_epubs(d)) == 1 else None) or ""]


def _same(b: dict, bytes_: int, files: int) -> bool:
    size = b.get("bytes") if "bytes" in b else b.get("size")
    count = b.get("files") if "files" in b else b.get("num_files")
    return bool(b["owned"] and count == files and size and abs(size - bytes_) <= 0.01 * size)


def _named(b: dict, have: set[str], nums: set[str]) -> bool:
    """Nennt der Ordnerpfad dieses Buch? Gleiche Grösse allein ist Zufall («The Girl Who Takes an Eye for an Eye» und
    «The Girl Who Was Taken»): der Titel muss ganz dastehen, zum grösseren Teil samt Autor, oder Serie und Bandnummer."""
    cov = scoring.coverage(b["_t"], have)
    if cov == 1 or (cov >= 0.6 and b["_a"] & have):
        return True
    return bool(b["_s"] and scoring.coverage(b["_s"], have) >= 0.8 and b["sequence"] and scoring.seq_key(b["sequence"]) in nums)


def _entry(b: dict) -> dict:
    return {"book_id": b["id"], "title": b["title"], "series": b["series"], "series_id": b["series_id"], "sequence": b["sequence"],
            "lang": b["lang"], "owned": True, "points": 0, "narrator": b.get("narrator") or None, "files": b.get("num_files"),
            "bytes": b.get("size"), "runtime_min": b.get("runtime_min")}


def twin(bytes_: int, files: int, suggestions: list[dict], books: list[dict] | None = None, text: str = "") -> dict | None:
    """Buch im Bestand mit gleich vielen Audiodateien und fast gleicher Grösse (1 %), das der Ordnerpfad auch nennt: der
    Ordner ist eine Kopie davon, meist der Rest einer früheren Übernahme. Zuerst unter den Vorschlägen; sonst im ganzen
    Bestand (Unterordner «1. The Sorcerer's Stone» unter «Harry Potter …»)."""
    have, nums = scoring.significant(text), _numbers(text)
    by_id = {b["id"]: b for b in books or []}
    for s in suggestions:
        if _same(s, bytes_, files) and (s["book_id"] not in by_id or _named(by_id[s["book_id"]], have, nums)):
            return s
    fit = [b for b in books or [] if _same(b, bytes_, files) and len((b["_t"] | b["_s"]) & have) >= 2 and _named(b, have, nums)]
    return _entry(max(fit, key=lambda b: len((b["_t"] | b["_s"]) & have))) if fit else None


def taken(c, books: dict[int, dict]) -> dict[str, tuple[str | None, dict]]:
    """Schon übernommene Quellen: Pfad -> (Anzahl und Grösse beim Kopieren, Buch). Nur solange das Buch im Bestand ist."""
    return {r["origin"]: (r["origin_sig"], books[r["book_id"]]) for r in c.execute(
        "SELECT book_id, origin, origin_sig, updated FROM download WHERE origin IS NOT NULL AND state IN ('imported','done')"
        " UNION ALL SELECT j.book_id, j.origin, j.origin_sig, j.updated FROM ebook_job j JOIN book b ON b.id=j.book_id"
        " WHERE j.origin IS NOT NULL AND j.state='done' AND b.epub=1 ORDER BY updated")
        if r["book_id"] in books and books[r["book_id"]]["owned"]}


def ebook_twin(d: Path, suggestions: list[dict], books: dict[int, dict]) -> dict | None:
    """Vorgeschlagenes Hörbuch, in dessen Ordner genau dieses EPUB schon liegt (gleiche Grösse auf das Byte)."""
    from . import ebook
    try:
        sizes = {f.stat().st_size for f in _epubs(d)}
        if len(sizes) != 1:
            return None  # mehrere verschiedene EPUBs: der Ordner enthält mehr als dieses Buch
        for s in suggestions:
            b = books.get(s["book_id"])
            if b and b["owned"] and b.get("epub") and b.get("rel_path") and any(f.stat().st_size in sizes for f in _epubs(ebook.folder_of(b))):
                return s
    except OSError:
        pass
    return None


def folders(refresh: bool = False) -> list[dict]:
    """Ordner, die sich von Hand übernehmen lassen, neueste zuerst. Fünf Minuten zwischengespeichert."""
    if not refresh and time.time() - _cache["at"] < 300:
        items = _cache["items"]
    else:
        c = db.conn()
        known = {r["marker"] for r in c.execute("SELECT marker FROM download")}
        books, items = _books(), []
        by_id = {b["id"]: b for b in books}
        done = taken(c, by_id)
        for name, root in roots():
            for d in _book_dirs(root, 1) + _loose(root):
                if d.name in known:
                    continue
                size, files = _size(d)
                kind = "audio"
                if not files:
                    epubs = _epubs(d)
                    if not epubs:
                        continue
                    kind, files = "ebook", len(epubs)
                    size = sum(f.stat().st_size for f in epubs if f.exists())
                try:
                    mtime = datetime.fromtimestamp(d.stat().st_mtime, timezone.utc).isoformat()
                except OSError:
                    mtime = None
                shown = label(d)
                found = suggest_all(_ebook_names(d, shown) if kind == "ebook" else [shown], books, n=12, ebook=kind == "ebook")
                before = done.get(str(d))
                if before and before[0] in (None, signature(d)):  # von hier übernommen und seither unverändert
                    copy = {**_entry(before[1]), "taken": True}
                elif kind == "ebook":
                    copy = ebook_twin(d, found, by_id)
                else:
                    copy = twin(size, files, found, books, f"{d.parent.name} {shown}" if d.parent != root else shown)
                items.append({"path": str(d), "root": name, "name": shown, "rel": str(d.relative_to(root)), "bytes": size, "files": files,
                              "kind": kind, "modified": mtime, "suggestions": found[:3],
                              "twin": copy, "removable": removable(d) is None})
        items.sort(key=lambda x: x["modified"] or "", reverse=True)
        _cache.update(at=time.time(), items=items)
    hidden = {r["path"] for r in db.conn().execute("SELECT path FROM manual_hidden")}
    return [{**x, **_job(x["path"])} for x in items if x["path"] not in hidden]


def _job(path: str) -> dict:
    """Stand der Übernahme. Fiel sie in der Prüfung durch oder wurde sie verworfen, lässt sich der Ordner gleich wieder
    übernehmen, und der Grund steht dabei (`failed`)."""
    job = _jobs.get(path)
    if job and job.get("error"):
        return {"job": None, "failed": job["text"]}
    if not job or not job.get("download_id"):
        return {"job": job}
    row = db.conn().execute("SELECT state, error FROM download WHERE id=?", (job["download_id"],)).fetchone()
    if row and row["state"] in ("queued", "downloading", "arrived", "verified", "review", "imported", "split", "done"):
        return {"job": job}
    return {"job": None, "failed": (row["error"] if row else None) or "Von Hand verworfen"}


def hide(path: str, hidden: bool = True) -> None:
    if hidden:
        db.conn().execute("INSERT OR IGNORE INTO manual_hidden(path, hidden_at) VALUES(?,?)", (path, _now()))
    else:
        db.conn().execute("DELETE FROM manual_hidden WHERE path=?", (path,))


def hidden() -> list[dict]:
    """Ausgeblendete Ordner, die es noch gibt, zuletzt ausgeblendete zuerst."""
    return [{"path": r["path"], "title": Path(r["path"]).name} for r in db.conn().execute("SELECT path FROM manual_hidden ORDER BY hidden_at DESC")
            if Path(r["path"]).exists()]


def discard(path: str) -> str:
    """Einen Ordner des Eingangs auf Wunsch in den Papierkorb des Eingangs verschieben, ohne ihn zu übernehmen."""
    if (_jobs.get(path) or {}).get("running"):
        raise ValueError("Dieser Ordner wird gerade kopiert")
    if why := removable(path):
        raise ValueError(why)
    if not remove_origin(path):
        raise ValueError("Der Ordner liess sich nicht verschieben")
    _jobs.pop(path, None)
    return "In den Papierkorb des Eingangs verschoben"


# ---------- Lesung erkennen: Spielzeit und Sprecher ----------

EVIDENCE_FILES = 400  # mehr Dateien misst die Ansicht nicht
NARR_TAGS = ("composer", "narrator", "narratedby", "performer", "album_artist", "artist", "album", "title", "comment", "description")


def _reading_text(d: Path, first: dict) -> str:
    return db.norm(" ".join([str(d.name), d.parent.name, *(str(first.get(t) or "")[:500] for t in NARR_TAGS)]))


def evidence(path: str, book_ids: list[int], fetch: bool = True) -> dict:
    """Spielzeit der Dateien und Sprecher aus Namen und Tags mit den vorgeschlagenen Büchern vergleichen, bei fehlenden
    Bänden auch mit den übrigen Lesungen, die Audible für den Band führt.
    best: das eine Buch (und die eine Lesung), für das Sprecher und Spielzeit sprechen; None, wenn es nicht eindeutig ist."""
    from . import editions, variants
    d = Path(path)
    if not d.exists() or not _inside_roots(d):
        raise ValueError("Dieser Ordner liegt nicht in einem Eingangs- oder Download-Ordner")
    files = [f for f in sorted(_all_files(d)) if f.suffix.lower() in verify.AUDIO]
    if not files or len(files) > EVIDENCE_FILES:
        return {"runtime_min": None, "readings": [], "best": None}
    try:
        with ThreadPoolExecutor(4) as ex:
            probed = list(ex.map(verify.probe, files))
    except Exception:  # noqa: BLE001 - unlesbare oder noch wachsende Datei: ohne Vergleich weiter
        return {"runtime_min": None, "readings": [], "best": None}
    minutes = round(sum(p["duration"] for p in probed) / 60)
    text = _reading_text(d, probed[0].get("tags") or {})
    c, readings = db.conn(), []
    for bid in book_ids:
        b = c.execute("SELECT * FROM book WHERE id=?", (bid,)).fetchone()
        if not b:
            continue
        own = {"asin": None, "title": b["title"], "narrator": b["narrator"], "runtime_min": b["audible_min"] or b["runtime_min"]}
        found = [own]
        ed = c.execute("SELECT * FROM edition WHERE id=?", (b["edition_id"],)).fetchone() if b["edition_id"] else None
        if ed and b["seq"] is not None:
            try:
                more = [x for x in editions.catalog(ed, fetch=fetch) if db.parse_seq(x["sequence"]) == b["seq"] and editions._reading(x, ed["lang"])
                        and variants.part_of(x["title"]) == variants.part_of(b["title"])]
            except Exception:  # noqa: BLE001 - Audible nicht erreichbar: nur die geführte Ausgabe vergleichen
                more = []
            for x in editions.distinct(more, b["asin"]):
                if x["asin"] != b["asin"] and not (variants.narr_key(x["narrator"]) == variants.narr_key(b["narrator"])
                                                   and editions._near(x["runtime_min"], own["runtime_min"], editions.SAME)):
                    found.append({k: x.get(k) for k in ("asin", "title", "narrator", "runtime_min")})
        author = variants.narr_keys(b["author"])
        for x in found:
            key = variants.narr_key(x["narrator"])
            readings.append({**x, "book_id": bid,
                             "named": len(key) >= 6 and key in text and key not in author,  # der Autor steht ohnehin im Namen
                             "diff_min": minutes - x["runtime_min"] if x["runtime_min"] else None,
                             "fits": bool(x["runtime_min"] and minutes and abs(minutes - x["runtime_min"]) <= editions.FITS * x["runtime_min"])})
    return {"runtime_min": minutes, "readings": readings, "best": _best(readings)}


def _best(readings: list[dict]) -> dict | None:
    """Sprecher genannt und Spielzeit passt geht vor. Nennt der Ordner keinen der Sprecher, genügt die Spielzeit, wenn sie
    nur zu einer Lesung passt. Ein genannter Sprecher mit anderer Spielzeit (gekürzt, unvollständig) entscheidet nichts."""
    both = [x for x in readings if x["named"] and x["fits"]]
    if both:
        return both[0] if len({(x["book_id"], x["asin"]) for x in both}) == 1 else None
    if any(x["named"] for x in readings):
        return None
    fits = [x for x in readings if x["fits"]]
    return fits[0] if len(fits) == 1 else None


def _inside_roots(path: Path) -> bool:
    p = path.resolve()
    return any(p.is_relative_to(r.resolve()) and p != r.resolve() for _, r in roots())


def staging() -> tuple[str, Path]:
    """Wohin der Handimport kopiert: ins Usenet-Ziel, wenn es eingerichtet ist (wie bisher), sonst in einen eigenen
    Ordner im Datenordner. Torrent-Ziele scheiden aus, dort gehören die Ordner dem Download-Programm."""
    usenet = config.USENET_COMPLETE_ROOT
    if usenet and Path(usenet).is_dir():
        return "usenet", Path(usenet)
    try:
        config.MANUAL_STAGING_ROOT.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(f"Der Zwischenordner für den Handimport lässt sich nicht anlegen ({config.MANUAL_STAGING_ROOT}): {exc}") from exc
    return "manual", config.MANUAL_STAGING_ROOT


def create(path: str, item: dict, user_id: int, assign: str | None = None) -> dict:
    """Buch aus dem Audible-Katalog anlegen (wie «Hinzufügen» unter Entdecken, aber ohne Suche) und den Ordner dafür übernehmen.
    Führt ABW den Band schon unter einer anderen Ausgabe (anderer Sprecher), fragt die Funktion zuerst nach («choose»).
    assign: «band» = diese Ausgabe für den Band übernehmen, «pref» = dazu ihren Sprecher für die Serie bevorzugen."""
    from . import audible, editions, library
    asin = (item.get("asin") or "").strip()
    if not asin:
        raise ValueError("Die Audible-Nummer fehlt")
    c = db.conn()
    row = c.execute("SELECT id FROM book WHERE asin=? ORDER BY owned DESC LIMIT 1", (asin,)).fetchone()
    if not row:
        lang = item.get("lang") if item.get("lang") in config.CONTENT_LANGS else config.main_lang()
        prod = next((p for p in audible.products(lang, [asin]) if p.get("title")), None)
        if not prod:
            raise LookupError("Audible kennt diesen Titel nicht (mehr)")
        ch = {**audible.brief(prod, lang), "content_type": prod.get("content_type"), "format_type": prod.get("format_type")}
        if vol := editions.volume_for(c, ch):
            if not assign:
                return {"choose": {"book_id": vol["id"], "series": ch["series"], "sequence": vol["sequence"], "title": vol["title"],
                                   "narrator": vol["narrator"], "owned": bool(vol["owned"]), "new_title": ch["title"], "new_narrator": ch["narrator"]}}
            return _assign(c, path, vol, ch, assign)
        if not c.execute("SELECT 1 FROM watchlist WHERE asin=?", (asin,)).fetchone():
            c.execute("INSERT INTO watchlist(asin, lang, title, author, series, cover_url, kind, added_at, user_id, state) VALUES(?,?,?,?,?,?,'book',?,?,'pending')",
                      (asin, item.get("lang"), item.get("title"), item.get("author"), item.get("series"), item.get("cover_url"), _now(), user_id))
        library.process(asin)  # bei einem Serienband kommt die ganze Serie dazu, das Buch steckt dann darin
        row = c.execute("SELECT id FROM book WHERE asin=? ORDER BY owned DESC LIMIT 1", (asin,)).fetchone()
        if not row and (vol := editions.volume_for(c, ch)):  # Serie eben erst angelegt, der Band dort mit anderem Sprecher
            return _assign(c, path, vol, ch, "band")
        if not row:  # Serie führt diese Ausgabe nicht als Band (Hörspiel, Sonderausgabe): als Einzelbuch
            row = {"id": library.add_book(ch, user_id)[0]}
    _cache["at"] = 0.0
    return start(path, row["id"])


def _assign(c, path: str, vol, ch: dict, assign: str) -> dict:
    """Ordner einem Band zuordnen, den ABW bisher unter einer anderen Ausgabe führt. Ein vorhandener Band behält seine
    Angaben, bis der Vergleich mit dem Bestand entschieden ist."""
    from . import editions
    if vol["owned"]:
        _cache["at"] = 0.0
        return start(path, vol["id"], edition=ch)
    editions.pick(c, dict(vol), ch)
    if assign == "pref" and ch.get("narrator"):
        c.execute("UPDATE edition SET pref_narr=? WHERE id=? AND narr IS NULL", (ch["narrator"].split(",")[0].strip(), vol["edition_id"]))
    _cache["at"] = 0.0
    return start(path, vol["id"])


def start(path: str, book_id: int, asin: str | None = None, replace: bool = False, edition: dict | None = None) -> dict:
    """Ordner kopieren und als angekommenen Download eintragen. Die Kopie läuft im Hintergrund.
    asin: andere Lesung desselben Bandes, die im Ordner liegt. Ein fehlender Band wird gleich darauf umgestellt; ein
    vorhandener behält seine Angaben, bis er ersetzt ist (`edition` = die Lesung aus dem Katalog, geht mit dem Download mit).
    replace: vorhandenes E-Book ersetzen."""
    src = Path(path)
    if not src.exists() or not _inside_roots(src):
        raise ValueError("Dieser Ordner liegt nicht in einem Eingangs- oder Download-Ordner")
    if not any(f.suffix.lower() in verify.AUDIO for f in _all_files(src)) and _epubs(src):
        return start_ebook(path, book_id, replace)
    source, dest_root = staging()
    c = db.conn()
    book = c.execute("SELECT id, title, owned, asin FROM book WHERE id=?", (book_id,)).fetchone()
    if not book:
        raise LookupError("Buch nicht gefunden")
    if c.execute("SELECT 1 FROM download WHERE book_id=? AND state IN ('queued','downloading','arrived','verified','review')", (book_id,)).fetchone():
        raise ValueError("Für dieses Buch läuft schon ein Download oder eine Prüfung")
    if (_jobs.get(path) or {}).get("running"):
        raise ValueError("Dieser Ordner wird gerade schon kopiert")
    from . import editions
    if asin and not book["owned"]:
        editions.choose(book_id, asin)
    elif asin and not edition:
        edition = editions.version(book_id, asin)
    chosen = json.dumps({k: edition.get(k) for k in ("asin", "title", "narrator", "runtime_min", "release_date")}, ensure_ascii=False) \
        if edition and book["owned"] and edition["asin"] != book["asin"] else None
    marker = f"abw-{book_id}-{secrets.token_hex(4)}"
    _jobs[path] = {"running": True, "book_id": book_id, "text": "Kopiert", "download_id": None}

    def work():
        try:
            sig = signature(src)
            if src.is_file():  # lose Datei: bekommt ihren eigenen Ordner
                (Path(dest_root) / marker).mkdir()
                shutil.copyfile(src, Path(dest_root) / marker / src.name)
            else:
                shutil.copytree(src, Path(dest_root) / marker, ignore=shutil.ignore_patterns("@eaDir", "#recycle", ".DS_Store"))
            size, _ = _size(Path(dest_root) / marker)
            did = db.conn().execute(
                "INSERT INTO download(book_id, source, indexer, release_title, marker, size, state, progress, auto, created, updated, replaces,"
                " origin, origin_sig, edition) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (book_id, source, INDEXER, src.stem if src.is_file() else src.name, marker, size, "arrived", 1, 0, _now(), _now(),
                 1 if book["owned"] else None, str(src), sig, chosen)).lastrowid
            _jobs[path] = {"running": False, "book_id": book_id, "download_id": did,
                           "text": "Kopiert, wird geprüft (Tab «Prüfen»)" + (", danach mit dem Bestand verglichen" if book["owned"] else "")}
            from . import tasks
            tasks.request("verify")
        except Exception as exc:  # noqa: BLE001
            shutil.rmtree(Path(dest_root) / marker, ignore_errors=True)
            _jobs[path] = {"running": False, "book_id": book_id, "download_id": None, "text": f"Kopieren fehlgeschlagen: {exc}"[:300], "error": True}
    threading.Thread(target=work, daemon=True, name="abw-handimport").start()
    return _jobs[path]


# ---------- Originale im Eingang nach dem Import entfernen (Schalter, Standard aus) ----------

TRASH = ".abw-papierkorb"


def entry_root() -> Path | None:
    imp = getattr(config, "IMPORT_ROOT", None)
    return Path(imp) if imp and Path(imp).is_dir() else None


def entry_writable() -> bool:
    """Ist der Eingangsordner beschreibbar eingebunden? Standard ist nur lesend; dann entfernt ABW nie etwas."""
    root = entry_root()
    return bool(root) and os.access(root, os.W_OK)


def signature(p: Path) -> str:
    """Anzahl und Gesamtgrösse der Dateien: zeigt, ob ein Ordner seit dem Kopieren gleich geblieben ist."""
    files = _all_files(p)
    return f"{len(files)}:{sum(f.stat().st_size for f in files if f.exists())}"


def removable(path: str | Path) -> str | None:
    """Warum dieses Original nicht entfernt werden darf; None = erlaubt. Nur Ordner oder lose Dateien im Eingang,
    nie der Eingang selbst, nie etwas in einem Download-Ziel (dort seedet oder arbeitet ein Download-Programm)."""
    root = entry_root()
    if not root:
        return "Kein Eingangsordner eingerichtet"
    p = Path(path)
    if not p.exists():
        return "Das Original ist nicht mehr da"
    rp, rr = p.resolve(), root.resolve()
    if rp == rr or not rp.is_relative_to(rr):
        return "Liegt nicht im Eingangsordner"
    if TRASH in rp.relative_to(rr).parts:
        return "Liegt schon im Papierkorb"
    others = [config.USENET_COMPLETE_ROOT, config.TORRENT_COMPLETE_ROOT, config.MANUAL_STAGING_ROOT] + [s.root for s in plugins.sources()]
    for o in others:
        if o and Path(o).exists() and rp.is_relative_to(Path(o).resolve()):
            return "Liegt in einem Download-Ziel"
    if not entry_writable():
        return "Der Eingangsordner ist nur lesend eingebunden"
    return None


def remove_origin(path: str | Path, sig: str | None = None) -> str | None:
    """Original in den Papierkorb des Eingangs verschieben (gleiche Platte, darum sofort). Gelöscht wird es erst mit
    der Frist des Papierkorbs. Hat sich der Ordner seit dem Kopieren verändert, bleibt er. Liefert das Ziel oder None."""
    if removable(path) is not None:
        return None
    p = Path(path)
    if sig and signature(p) != sig:
        return None
    day = entry_root() / TRASH / datetime.now().strftime("%Y-%m-%d")
    dest = day / p.name if p.is_dir() else day / p.stem / p.name  # lose Datei: eigener Ordner im Papierkorb
    if (dest if p.is_dir() else dest.parent).exists():
        stamp = datetime.now().strftime("%H%M%S")
        dest = day / f"{p.name} {stamp}" if p.is_dir() else day / f"{p.stem} {stamp}" / p.name
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.rename(p, dest)
    except OSError as exc:
        print(f"ABW: original {p} not moved to the import trash ({exc})", flush=True)
        return None
    _cache["at"] = 0.0
    return str(dest)


def drop_originals(downloads: list[dict]) -> int:
    """Originale abgeschlossener Handimporte entfernen, wenn der Schalter an ist."""
    if db.setting("auto_remove_originals") != "1":
        return 0
    return sum(1 for d in downloads if d.get("origin") and remove_origin(d["origin"], d.get("origin_sig")))


def pick_epub(book: dict, siblings: list[str], files: list[Path]) -> Path:
    """Welches EPUB des Ordners zum Buch gehört: das einzige gültige, bei mehreren das eine, das laut Titel, Autor und
    Band passt. Sonst ValueError mit dem Grund."""
    from . import ebook
    valid, why = [], "Im Ordner liegt kein gültiges EPUB"
    for f in files[:40]:
        try:
            if f.stat().st_size > ebook.MAX_BYTES:
                raise ValueError("Das EPUB ist ungewöhnlich gross")
            valid.append((f, ebook.read_meta(f)))
        except Exception as exc:  # noqa: BLE001
            why = str(exc) or why
    if len(valid) == 1:
        return valid[0][0]  # von Hand zugeordnet: die Wahl gilt, wie bei einem von Hand gewählten Treffer
    fit = [f for f, meta in valid if ebook.mismatch(book, meta, siblings) is None]
    if len(fit) == 1:
        return fit[0]
    if valid:
        if fit:
            raise ValueError(f"Im Ordner liegen {len(valid)} EPUBs, mehrere passen zu diesem Buch")
        raise ValueError(f"Im Ordner liegen {len(valid)} EPUBs, keines passt eindeutig zu diesem Buch")
    raise ValueError(why)


def start_ebook(path: str, book_id: int, replace: bool = False) -> dict:
    """E-Book aus einem Ordner von Hand übernehmen: das EPUB kommt als Kopie in den Ordner des Hörbuchs, wie ein
    geladenes EPUB. Geht sofort, ohne Zwischenkopie; der Quellordner bleibt unverändert."""
    from . import abs as abs_mod, ebook, search as search_mod
    src = Path(path)
    if not src.exists() or not _inside_roots(src):
        raise ValueError("Dieser Ordner liegt nicht in einem Eingangs- oder Download-Ordner")
    try:
        book, siblings = search_mod.book_ctx(book_id)
    except LookupError:
        raise LookupError("Buch nicht gefunden") from None
    swap = replace and bool(book["owned"] and book.get("rel_path")) and ebook.has_epub(ebook.folder_of(book))
    if not swap and (why := ebook.blocker(book)):
        raise ValueError(why)
    f = pick_epub(book, siblings, _epubs(src))
    target = ebook.replace(book, f) if swap else ebook.place(book, f)
    c = db.conn()
    c.execute("UPDATE book SET epub=1, no_ebook=NULL WHERE id=?", (book_id,))
    c.execute("INSERT INTO ebook_job(book_id, indexer, release_title, size, marker, state, imported_to, auto, created, updated, source, origin, origin_sig, seq_ok)"
              " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,1)",
              (book_id, INDEXER, src.name, f.stat().st_size, f"abw-ebook-{book_id}-{secrets.token_hex(4)}", "done", target, 0, _now(), _now(), "manual", str(src), signature(src)))
    try:
        abs_mod.scan(book["lang"], target)
    except Exception:  # noqa: BLE001
        pass  # Audiobookshelf liest das EPUB beim nächsten eigenen Scan ein
    _cache["at"] = 0.0
    text = f"E-Book abgelegt: {Path(target).name}"
    if db.setting("auto_remove_originals") == "1" and remove_origin(path):
        text = f"E-Book abgelegt: {Path(target).name}, Original in den Papierkorb des Eingangs verschoben"
    _jobs[path] = {"running": False, "book_id": book_id, "download_id": None, "ebook": True, "text": text}
    return _jobs[path]


def finished_copies(c) -> list[dict]:
    """Handimporte, die gleich als abgeschlossen gelten: abgelegt, und Audiobookshelf kennt das Buch."""
    return [dict(r) for r in c.execute("SELECT id, source, marker, origin, origin_sig FROM download WHERE state='imported' AND indexer=?"
                                       " AND book_id IN (SELECT id FROM book WHERE owned=1)", (INDEXER,))]


def drop_copies(downloads: list[dict]) -> int:
    """Kopien des Handimports löschen, deren Buch abgelegt ist. Die Kopie ist nur ein Zwischenstand: Das Original liegt
    unverändert im Eingangs- oder Download-Ordner, das Buch in der Bibliothek. Darum ohne Umweg über den Papierkorb.
    Gelöscht wird nur ein Ordner `abw-…` direkt im Zwischenordner."""
    from . import importer
    n = 0
    for d in downloads:
        marker = d.get("marker") or ""
        if not marker.startswith("abw-") or "/" in marker or marker in (".", ".."):
            continue
        root = importer.source_root(d["source"])
        copy = Path(root) / marker
        try:
            if not copy.is_dir() or copy.is_symlink() or copy.resolve().parent != Path(root).resolve():
                continue
            shutil.rmtree(copy)
            n += 1
        except OSError as exc:
            print(f"ABW: manual import copy {copy} not removed ({exc})", flush=True)
    return n


# ---------- Automatischer Handimport aus dem Eingang ----------

AUTO_SETTLE_MIN = 15  # so lange darf sich im Ordner nichts geändert haben (Syncthing, Kopieren)
AUTO_MIN_POINTS = 80  # Titel ganz getroffen und Autor passt
AUTO_LEAD = 15  # Abstand zum zweitbesten Vorschlag
AUTO_BATCH = 3  # Ordner je Lauf
BUSY_FILE = re.compile(r"(?:^\.syncthing\.|\.(?:part|partial|tmp|!qb|crdownload)$)", re.I)


def settled(d: Path, minutes: float = AUTO_SETTLE_MIN) -> bool:
    """Ist der Ordner fertig geschrieben? Keine Teildatei und seit minutes keine Datei mehr geändert."""
    limit = time.time() - minutes * 60
    try:
        for f in _all_files(d):
            if BUSY_FILE.search(f.name) or f.stat().st_mtime > limit:
                return False
    except OSError:
        return False
    return True


def clear_match(item: dict) -> dict | None:
    """Das Buch, dem der Ordner ohne Rückfrage zugeordnet wird, oder None. Eindeutig heisst: die Audible-Nummer steht im
    Namen, oder der beste Vorschlag trifft Titel und Autor und liegt deutlich vor dem zweiten. Ein Hörbuch muss ein
    fehlender Band sein (Ersetzen bleibt beim Knopf), ein E-Book gehört zu einem Hörbuch im Bestand ohne EPUB."""
    sug = item.get("suggestions") or []
    if not sug or item.get("twin") or item.get("job"):
        return None
    top, second = sug[0], (sug[1]["points"] if len(sug) > 1 else 0)
    if top.get("short"):  # nur der kurze Titel passt: vorschlagen, aber nicht ohne Rückfrage übernehmen
        return None
    if top["points"] >= 200:
        if second >= 200:
            return None
    elif top["points"] < AUTO_MIN_POINTS or top["points"] - second < AUTO_LEAD:
        return None
    if item.get("kind") == "ebook":
        return top if top["owned"] and not top.get("epub") else None
    return None if top["owned"] else top


def auto(progress=lambda msg: None) -> str:
    """Ordner im Eingang mit eindeutiger Zuordnung übernehmen, wie von Hand. Jeder Ordner nur einmal: was die Prüfung
    verwirft oder nicht passt, bleibt für den Handimport liegen. Nur der Eingangsordner, nicht die Download-Ziele (dort
    gehören die Ordner den Download-Programmen)."""
    if db.setting("auto_manual_import") != "1":
        return "Automatischer Handimport ist ausgeschaltet"
    c = db.conn()
    entry = next((str(p) for n, p in roots() if n == "Eingang"), None)
    if not entry:
        return "Kein Eingangsordner eingerichtet"
    tried = {r["path"] for r in c.execute("SELECT path FROM manual_auto")}
    started, waiting = [], 0
    for it in folders(refresh=True):
        if len(started) >= AUTO_BATCH:
            break
        if it["root"] != "Eingang" or it["path"] in tried or not it["path"].startswith(entry):
            continue
        pick = clear_match(it)
        if not pick:
            continue
        if not settled(Path(it["path"])):
            waiting += 1
            continue
        progress(f"Übernimmt «{it['name'][:60]}»")
        try:
            asin = None
            if it.get("kind") != "ebook":  # liest im Ordner jemand anders als bei der geführten Ausgabe?
                best = evidence(it["path"], [pick["book_id"]])["best"]
                asin = best["asin"] if best else None
            job = start(it["path"], pick["book_id"], asin)
            result = job.get("text") or "gestartet"
        except (ValueError, LookupError, PermissionError, OSError) as exc:
            result = f"Nicht übernommen: {exc}"
        c.execute("INSERT OR REPLACE INTO manual_auto(path, book_id, tried_at, result) VALUES(?,?,?,?)",
                  (it["path"], pick["book_id"], _now(), result[:300]))
        started.append(f"«{it['name'][:50]}» → «{pick['title'][:50]}»")
    if not started:
        return "Kein Ordner mit eindeutiger Zuordnung" + (f", {waiting} noch in Arbeit" if waiting else "")
    return f"{len(started)} Ordner übernommen: " + "; ".join(started)
