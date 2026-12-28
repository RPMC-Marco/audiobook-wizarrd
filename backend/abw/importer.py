"""Ablage eines geprüften Hörbuchs in die Bibliothek. Legt nur neue Ordner an, überschreibt und löscht nie."""
import functools
import json
import os
import re
import shutil
import subprocess
import threading
from datetime import datetime
from collections import Counter
from pathlib import Path

from . import config, db, folders, langs, libraries, plugins, verify

KEEP = verify.AUDIO | {".jpg", ".jpeg", ".png", ".cue", ".nfo", ".opf", ".pdf"}


def clean(name: str) -> str:
    return folders.clean(name)


def source_root(source: str) -> Path:
    if src := plugins.get(source):
        return src.root
    if source == "manual":
        return config.MANUAL_STAGING_ROOT
    return config.TORRENT_COMPLETE_ROOT if source == "audiobookbay" else config.USENET_COMPLETE_ROOT


_ACTIVE: set[str] = set()  # Teil-Ordner, die dieser Prozess gerade füllt
_mine = threading.local()


def _frees_teil(fn):
    """Gibt die Teil-Ordner dieses Aufrufs wieder frei, auch wenn er mit einem Fehler endet."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        _mine.dirs = []
        try:
            return fn(*args, **kwargs)
        finally:
            for d in _mine.dirs:
                _ACTIVE.discard(d)
    return wrapper


_link_warned = False  # Hinweis im Log nur einmal


def place(src: Path, dst: Path) -> None:
    """Datei in den neuen Ordner legen: als Hardlink, wenn eingeschaltet und möglich (gleiche Platte), sonst als Kopie.
    Die Quelle bleibt unverändert, ein Torrent kann also weiter verteilen. MP3s, deren Kopf eine falsche Länge nennt,
    werden stattdessen verlustfrei neu verpackt, damit Audiobookshelf die richtige Länge sieht."""
    if src.suffix.lower() == ".mp3":
        try:
            fix = verify.probe(src).get("header_lies")
        except (ValueError, OSError, subprocess.TimeoutExpired):
            fix = False
        if fix and verify.remux(src, dst):
            return
    if config.IMPORT_HARDLINK:
        try:
            os.link(src, dst)
            return
        except OSError as e:
            global _link_warned
            if not _link_warned:
                _link_warned = True
                print(f"ABW: hard link not possible, copying instead ({e.strerror}); downloads and library must be inside one mount", flush=True)
    shutil.copyfile(src, dst)


def separate(folder: Path) -> int:
    """Hardlinks im Buchordner durch eigene Kopien ersetzen, bevor etwas die Dateien an Ort und Stelle überschreibt
    (Audiobookshelf schreibt beim Einbetten in dieselbe Datei). Sonst änderte das auch die Datei des seedenden Torrents."""
    n = 0
    for f in folder.iterdir() if folder.is_dir() else []:
        if f.is_file() and f.stat().st_nlink > 1:
            tmp = f.with_name(f".{f.name}.abw-kopie")
            shutil.copyfile(f, tmp)
            os.replace(tmp, f)
            n += 1
    return n


def carry_metadata(old: Path, new: Path, edition: dict | None = None) -> None:
    """metadata.json des ersetzten Buches übernehmen, aber ohne Kapitel: die gehören zu den alten Dateien. Audiobookshelf
    nähme sie sonst für die neuen (Silmarillion 18.11.: Kapitel endeten hinter dem Buch, falsche Reihenfolge)."""
    try:
        data = json.loads(old.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        shutil.copyfile(old, new)
        return
    if isinstance(data, dict):
        data.pop("chapters", None)
        if edition:  # andere Lesung: Sprecher, Audible-Nummer und Jahr gehören zu den neuen Dateien
            data["asin"] = edition["asin"]
            data["narrators"] = [n.strip() for n in (edition.get("narrator") or "").split(",") if n.strip()]
            if edition.get("release_date"):
                data["publishedYear"] = edition["release_date"][:4]
    new.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def busy(target: str | Path | None) -> bool:
    """Füllt dieser Prozess gerade den Teil-Ordner dieses Ziels (Ablage oder Ersetzen läuft)?"""
    if not target:
        return False
    t = Path(target)
    return str(t.with_name("." + t.name + ".abw-teil")) in _ACTIVE


def teil_dir(target: Path, lang: str) -> Path:
    """Legt den Teil-Ordner neben dem Ziel an, in den zuerst kopiert wird. Liegt dort noch einer, den kein laufender
    Versuch füllt (Kopieren durch Neustart abgebrochen), wandert er in den Papierkorb; gelöscht wird nichts."""
    tmp = target.with_name("." + target.name + ".abw-teil")
    if str(tmp) in _ACTIVE:
        raise ValueError("Für diesen Band läuft gerade schon eine Ablage")
    if tmp.exists():
        root = config.lib_root(libraries.lib_for_path(lang, tmp), lang)
        rel = tmp.relative_to(root) if tmp.is_relative_to(root) else Path(tmp.name)
        bin_dir = libraries.trash_for(root) / datetime.now().strftime("%Y-%m-%d") / lang / "abgebrochen" / f"{rel}-{datetime.now():%H%M%S-%f}"
        bin_dir.parent.mkdir(parents=True, exist_ok=True)
        os.rename(tmp, bin_dir)
    tmp.mkdir(parents=True)
    _ACTIVE.add(str(tmp))
    _mine.dirs.append(str(tmp))
    return tmp


def source_dir(download: dict) -> Path:
    return source_root(download["source"]) / download["marker"]


def target_rel(book: dict, fit_existing: bool = True, author: str | None = None) -> tuple[str, str]:
    """Ordner und Buchordner, in dem ein Band landet (relativ zur Bibliothek), nach dem eingestellten Schema.
    Liegen von der Serie (bei Einzelbüchern: vom Autor) schon Bücher in einem gemeinsamen Ordner, kommt das neue dazu;
    fit_existing=False liefert den Ort allein nach dem Schema (Prüfung der Ordnerstruktur). author ersetzt den Wert für
    {author} und {authors} (vorhandener Ordner mit allen Autoren eines Buchs)."""
    c = db.conn()
    from . import abs as abs_mod
    authors = author or " & ".join(abs_mod.all_authors(book.get("author")))
    author = author or abs_mod.primary_author(book.get("author"))
    vals = {"author": author, "authors": authors, "series": book.get("series") or "", "seq": (book.get("sequence") or "").strip(),
            "title": book.get("title") or "", "narrator": (book.get("narrator") or "").split(",")[0].strip(),
            "year": (book.get("release_date") or "")[:4], "asin": (book.get("asin") or "").strip()}
    vals["pubyear"] = (book.get("pub_year") or "")[:4] or vals["year"]
    if book.get("edition_id"):
        vals["series"] = vals["series"] or book["title"]
        head, tail = folders.split(config.FOLDER_SERIES, vals)
        siblings = [r["rel_path"] for r in c.execute(
            "SELECT rel_path FROM book WHERE edition_id=? AND owned=1 AND rel_path IS NOT NULL", (book["edition_id"],))]
        roots = Counter(_group_root(p, config.FOLDER_SERIES) for p in siblings if "/" in p and fit_existing)
        series_dir = str(Path(roots.most_common(1)[0][0] if roots else "/".join(head), *tail[:-1]))
        name = tail[-1]
        # Mehrere Sprecher-Fassungen derselben Sprache: Sprecher im Ordnernamen, sonst stossen sie zusammen oder sind
        # nicht auseinanderzuhalten. Die ungebundene Hauptfassung nimmt den Sprecher des Buchs laut Audible
        # (Harry Potter DE: Manteuffel neben «Gesprochen von Rufus Beck», 18.11.2026).
        from . import variants
        e = c.execute("SELECT series_id, lang, narr FROM edition WHERE id=?", (book["edition_id"],)).fetchone()
        narr = e and (e["narr"] or next(iter(variants.expected_narrators({k: book.get(k) for k in ("title", "narrator")})), None))
        if narr and "{narrator}" not in config.FOLDER_SERIES and c.execute(
                "SELECT 1 FROM edition WHERE series_id=? AND lang=? AND id<>? AND narr IS NOT NULL",
                (e["series_id"], e["lang"], book["edition_id"])).fetchone():
            name = folders.clean(f"{name} [{narr}]")
        return series_dir, name
    head, tail = folders.split(config.FOLDER_SINGLE, vals)
    same = [r["rel_path"] for r in c.execute("SELECT rel_path, author FROM book WHERE edition_id IS NULL AND owned=1 AND lang=? AND rel_path LIKE '%/%'", (book["lang"],))
            if db.norm(abs_mod.primary_author(r["author"])) == db.norm(author)]
    roots = Counter(_group_root(p, config.FOLDER_SINGLE) for p in same if fit_existing)
    return str(Path(roots.most_common(1)[0][0] if roots else "/".join(head), *tail[:-1])), tail[-1]


def _group_root(rel: str, scheme: str) -> str:
    """Ordner der Serie (oder des Autors) eines vorhandenen Buchs: sein Elternordner, bei einem Schema mit eigenem
    Ordner je Band («Book 2/Titel») der Ordner darüber."""
    p = Path(rel).parent
    vol = folders.volume_dir(scheme)
    while vol and len(p.parts) > 1 and vol.match(p.name):
        p = p.parent
    return str(p)


def same_volume(folder_name: str, seq: str) -> bool:
    """Ist dieser Buchordner derselbe Band? Nach dem eingestellten Schema und nach «Book N» (ABW-Grundschema)."""
    pats = [re.compile(rf"^Book 0*{re.escape(seq)}(?![\d.])"), folders.volume_prefix(config.FOLDER_SERIES, seq)]
    return any(p and p.match(folder_name) for p in pats)


# Beim Dazulegen ins E-Book-Ordner bleiben diese Dateien, wie sie sind; die gleichnamigen aus dem Download entfallen
KEEP_EXISTING = {"metadata.json", "cover.jpg", "cover.jpeg", "cover.png", "folder.jpg"}


def _natural(text: str) -> list:
    return [int(x) if x.isdigit() else x.casefold() for x in re.split(r"(\d+)", text)]


def _path_key(rel: str) -> list:
    """Ordner für Ordner sortieren: «Buch» steht vor «Buch (1)» und «Buch_1»."""
    return [_natural(p) for p in Path(rel).parts]


def flat_names(files) -> dict[str, str]:
    """Dateiname im Buchordner je Datei des Downloads (abgelegt wird flach). Gleiche Namen in Unterordnern
    («CD 1/01 Track 1.mp3», «CD 2/01 Track 1.mp3») oder Namen, die flach anders sortieren als in ihren Ordnern
    («1/01-19 ….mp3», «3/01-16 ….mp3»): dann bekommen alle Dateien in Unterordnern die Nummer des Ordners
    vorangestellt, so bleibt die Reihenfolge. Taugt die Nummer dafür nicht («Serie 2 - Buch», «Serie 2 - Buch_1»: die 2
    ist die Bandnummer), zählt der Platz des Ordners in der Reihenfolge."""
    rels = [str(f) for f in files]
    names = [Path(r).name for r in rels]
    audio = [r for r in rels if Path(r).suffix.lower() in verify.AUDIO]
    dup = len(set(names)) < len(names) or sorted(audio, key=_path_key) != sorted(audio, key=lambda r: _natural(Path(r).name))
    if not dup:
        return dict(zip(rels, names))
    out = {}
    for r in rels:
        n, parent = Path(r).name, Path(r).parent.name
        if parent:
            nums = re.findall(r"\d+", parent)
            n = f"{int(nums[-1]):02d} - {n}" if nums else f"{parent} - {n}"
        out[r] = n
    if len(set(out.values())) == len(rels) and sorted(audio, key=_path_key) == sorted(audio, key=lambda r: _natural(out[r])):
        return out
    dirs = sorted({str(Path(r).parent) for r in rels if Path(r).parent.name}, key=_path_key)
    place = {d: i for i, d in enumerate(dirs, 1)}
    return {r: f"{place[d]:02d} - {Path(r).name}" if (d := str(Path(r).parent)) in place else Path(r).name for r in rels}


MARKER_FILE = re.compile(r"^abw-\d+-[0-9a-f]{8}(?![0-9a-z])", re.I)  # Auftragsname, den ABW dem Download-Programm gibt


def unmarked(book: dict, name: str) -> str:
    """Dateiname ohne den Auftragsnamen: Usenet-Programme benennen verschleierte Einzeldateien nach dem Auftrag
    («abw-1207-4d03e94c.m4b»). Dann trägt die Datei den Buchtitel; Endung und Zusätze («.1.m4b») bleiben."""
    m = MARKER_FILE.match(name)
    if not m:
        return name
    return (clean(book.get("title") or "").strip() or "Audiobook") + name[m.end():]


def book_names(book: dict, files) -> dict[str, str]:
    """Dateinamen im Buchordner wie `flat_names`, Dateien mit dem Auftragsnamen heissen nach dem Buch."""
    return {rel: unmarked(book, n) for rel, n in flat_names(files).items()}


def download_epub(src: Path, book: dict | None = None) -> Path | None:
    """Das E-Book, das im Hörbuch-Download mitkommt (Release mit Hörbuch und EPUB, oft im Unterordner «eBook»).
    Ein einzelnes gültiges EPUB gehört zum geprüften Hörbuch. Liegen mehrere darin (Sammel-Release), nur das eine, das
    laut Titel, Autor und Band zum Buch passt; gleiche Dateien in mehreren Teilordnern zählen einmal."""
    from . import ebook
    found, seen = [], set()
    for p in sorted(src.rglob("*")) if src.is_dir() else []:
        if p.is_file() and p.suffix.lower() == ".epub" and (key := (p.name.lower(), p.stat().st_size)) not in seen:
            seen.add(key)
            found.append(p)
    valid = []
    for p in found[:40]:
        try:
            if p.stat().st_size <= ebook.MAX_BYTES:
                valid.append((p, ebook.read_meta(p)))
        except Exception:  # noqa: BLE001  kein gültiges EPUB: das Hörbuch wird trotzdem abgelegt
            continue
    if len(valid) == 1:
        return valid[0][0]
    if not valid or not book:
        return None
    siblings = [r["title"] for r in db.conn().execute("SELECT title FROM book WHERE edition_id=? AND id<>?",
                                                      (book.get("edition_id"), book.get("id") or 0))] if book.get("edition_id") else []
    fit = [p for p, meta in valid if ebook.mismatch(book, meta, siblings) is None]
    return fit[0] if len(fit) == 1 else None


def epub_name(book: dict) -> str:
    return (clean(book.get("title") or "").strip() or "Ebook") + ".epub"


def _epub_into(book: dict, src: Path, dst: Path, have: Path | None = None, old: Path | None = None) -> bool:
    """EPUB in den werdenden Buchordner dst legen, wenn dort (und im vorhandenen Ordner have) noch keines liegt: das aus
    dem Download, sonst das aus dem ersetzten Ordner old (es soll beim Ersetzen nicht mit in den Papierkorb)."""
    from . import ebook
    if ebook.has_epub(dst) or (have is not None and ebook.has_epub(have)):
        return False
    pick = download_epub(src, book)
    if pick is None and old is not None and old.is_dir():
        pick = next((f for f in sorted(old.iterdir()) if f.is_file() and f.suffix.lower() == ".epub"), None)
        name = pick.name if pick else None
    else:
        name = epub_name(book)
    if pick is None:
        return False
    shutil.copyfile(pick, dst / name)
    if (dst / name).stat().st_size != pick.stat().st_size:
        raise IOError("Die Kopie des EPUB ist unvollständig")
    return True


def _mark_epub(book: dict) -> None:
    if book.get("id"):
        db.conn().execute("UPDATE book SET epub=1 WHERE id=?", (book["id"],))


def plan(book: dict, download: dict) -> dict:
    """Was würde wohin kopiert? Ändert nichts."""
    c = db.conn()
    root = libraries.root(book)
    # Ein Sammelband, der gerade in Einzelbände aufgeteilt wird («Book 1&2 - …»), versperrt seine Bände nicht
    siblings = [r["rel_path"] for r in c.execute(
        "SELECT rel_path FROM book WHERE edition_id=? AND owned=1 AND rel_path IS NOT NULL"
        " AND id NOT IN (SELECT book_id FROM libsplit_job WHERE state='split')", (book["edition_id"],))]
    series_dir, name = target_rel(book)
    seq = (book.get("sequence") or "").strip()
    target = root / series_dir / name
    # Für diesen Band liegt schon ein Ordner mit dem vorab geladenen E-Book: das Hörbuch kommt dort hinein
    pre = book.get("pre_path")
    if pre and (root / pre).is_dir():
        target = root / pre
        series_dir, name = str(Path(pre).parent), Path(pre).name
    src = source_dir(download)
    files = _files(src)
    problems = []
    if not root.is_dir():
        problems.append("Die Bibliothek ist nicht eingebunden")
    if not files:
        problems.append("Im Download liegen keine Dateien zum Ablegen")
    hard = list(problems)  # Hindernisse, die sich auch von Hand nicht übergehen lassen
    existing = None
    # Ordner ohne Tondateien (nur E-Book, Cover, metadata.json): kein Hindernis, die Dateien werden dazugelegt
    merge = target.is_dir() and not any(p.is_file() and p.suffix.lower() in verify.AUDIO for p in target.rglob("*"))
    if merge:
        clash = sorted(set(book_names(book, files).values()) & {p.name for p in target.iterdir()} - KEEP_EXISTING)
        if clash:
            problems.append(f"Im vorhandenen Ordner liegt schon eine Datei mit gleichem Namen: {clash[0]}")
            hard.append(problems[-1])
    elif target.exists():
        problems.append("Der Zielordner existiert schon; ABW überschreibt nichts")
        old = [p for p in target.rglob("*") if p.is_file()] if target.is_dir() else []
        existing = {"files": len(old), "bytes": sum(p.stat().st_size for p in old)}
        if not target.is_dir():
            hard.append("Am Ziel liegt eine Datei statt eines Ordners")
    # «Book 2.5» ist ein anderer Band als «Book 2»
    depth = len(folders.split(config.FOLDER_SERIES, {k: "x" for k in folders.KEYS})[1])  # Ordnerebenen je Band
    same = [p for p in siblings if seq and any(same_volume(x, seq) for x in Path(p).parts[1:][-depth:]) and root / p != target]
    # Mehrteiliger Band: ein anderer Teil derselben Nummer ist kein Hindernis, ein ganzer Band schon
    from . import variants
    if (part := variants.part_of(book.get("title"))) is not None:
        same = [p for p in same if variants.part_of(Path(p).name) in (None, part)]
    if same:
        problems.append(f"Für Band {seq} gibt es schon einen Ordner: {same[0]}")
        hard.append(problems[-1])
    from . import ebook
    epub = download_epub(src, book)
    return {"target": str(target), "shown": str(Path(series_dir) / name), "existing": existing, "merge": merge,
            # E-Book aus dem Download, das mit abgelegt wird (nicht, wenn im vorhandenen Ordner schon eines liegt)
            "ebook": str(epub.relative_to(src)) if epub and not (merge and ebook.has_epub(target)) else None,
            # Von Hand überschreiben: nur wenn allein der vorhandene Zielordner im Weg steht
            "overwritable": bool(existing) and not hard,
            "new_series_folder": not (root / series_dir).exists(), "files": [str(p.relative_to(src)) for p in files],
            "bytes": sum(p.stat().st_size for p in files), "problems": problems}


def _files(src: Path) -> list[Path]:
    """Dateien, die abgelegt werden. Liegt das Buch in zwei Formaten vor, bleibt nur eine Fassung (bevorzugt M4B)."""
    files = [p for p in sorted(src.rglob("*")) if p.is_file() and p.suffix.lower() in KEEP] if src.is_dir() else []
    dup = verify.duplicate_sets([f for f in files if f.suffix.lower() in verify.AUDIO])
    return [f for f in files if f not in set(dup["drop"])] if dup else files


def quality(folder: Path) -> dict:
    """Kennzahlen eines Buchordners: Dateien, Laufzeit, Tonqualität."""
    files = verify.audio_files(folder)
    if not files:
        raise ValueError(f"Keine Audiodateien in {folder.name}")
    if dup := verify.duplicate_sets(files):
        files = dup["keep"]  # dasselbe Buch in zwei Formaten: nur eine Fassung zählt
    seconds = sum(verify.probe(f)["duration"] for f in files)
    size = sum(f.stat().st_size for f in files)
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(files[0])],
                         capture_output=True, text=True, timeout=120)
    codec = out.stdout.strip().split("\n")[0] or files[0].suffix.lstrip(".").lower()
    kbps = size * 8 / seconds / 1000 if seconds else 0
    kinds = "/".join(sorted({f.suffix.lstrip(".").upper() for f in files}))
    return {"files": len(files), "minutes": round(seconds / 60), "bytes": size, "kbps": round(kbps), "codec": codec,
            # AAC und Opus klingen bei gleicher Datenrate besser als MP3
            "effective": kbps * (1.4 if codec in ("aac", "opus", "vorbis") else 1.0),
            "text": f"{len(files)} {kinds}, {round(seconds / 60) // 60} h {round(seconds / 60) % 60:02d} min, {round(kbps)} kbit/s"}


def compare(book: dict, new_folder: Path) -> dict:
    """Zusatzprüfung für Bände, die schon im Bestand liegen: Ist der neue Band wirklich besser? Ändert nichts."""
    old, new = quality(libraries.root(book) / book["rel_path"]), quality(new_folder)
    want, source = verify.want_minutes(book)
    if source == "Bestand":
        want = old["minutes"]  # ohne Audible-Laufzeit: gemessene Länge des vorhandenen Buches (doppelte Formate einmal gezählt)
    fits = lambda q: bool(want) and abs(q["minutes"] - want) <= max(5, want * 0.03)
    both = f"Bestand: {old['text']}. Neu: {new['text']}."
    if want and source == "Audible":
        both += f" Audible nennt {want // 60} h {want % 60:02d} min."
    if 0 < (book.get("progress") or 0) < 1 and not book.get("finished"):
        both += f" Du hörst dieses Buch gerade ({round(book['progress'] * 100)} %)."
    if want and not fits(new):
        return {"better": False, "text": f"Die Laufzeit des neuen Bandes passt nicht zu {'Audible' if source == 'Audible' else 'dem Buch im Bestand'}. {both}"}
    from . import integrity
    if book.get("id") and integrity.is_damaged(book["id"]):
        row = db.conn().execute("SELECT detail FROM integrity WHERE book_id=?", (book["id"],)).fetchone()
        return {"better": True, "text": f"Das Buch im Bestand ist beschädigt ({row['detail'][:160]}), der neue Band ist vollständig. {both}"}
    if want and not fits(old):
        return {"better": True, "text": f"Das Buch im Bestand weicht um {abs(old['minutes'] - want)} min von Audible ab, der neue Band passt. {both}"}
    if new["effective"] >= old["effective"] * 1.25:
        return {"better": True, "text": f"Höhere Tonqualität als im Bestand. {both}"}
    return {"better": False, "text": f"Nicht besser als das Buch im Bestand. {both}"}


def replace_plan(book: dict, download: dict) -> dict:
    """Was würde ersetzt? Ändert nichts."""
    root, src = libraries.root(book), source_dir(download)
    target = root / (book.get("rel_path") or "")
    bin_dir = libraries.trash_for(root) / datetime.now().strftime("%Y-%m-%d") / book["lang"] / (book.get("rel_path") or "")
    files = _files(src)
    problems = []
    if not book.get("rel_path") or not target.is_dir():
        problems.append("Der Ordner des Buches im Bestand ist nicht zu finden")
    if not files:
        problems.append("Im Download liegen keine Dateien zum Ablegen")
    if bin_dir.exists():
        problems.append("Im Papierkorb liegt heute schon ein Ordner dieses Buches")
    rels = [str(p.relative_to(src)) for p in files]
    only = partial_files(book, target, book_names(book, rels)) if rels and not problems else None
    return {"target": str(target), "shown": book.get("rel_path") or "", "new_series_folder": False, "trash": str(bin_dir),
            "files": rels, "bytes": sum(p.stat().st_size for p in files), "problems": problems,
            "only": sorted(only) if only else None}  # nur diese beschädigten Dateien werden ersetzt


def partial_files(book: dict, target: Path, names: dict[str, str]) -> set[str] | None:
    """Beim Ersatz eines beschädigten Buchs aus mehreren Dateien: Haben alter Ordner und Download dieselben Audiodateien
    (gleiche Namen), werden nur die beschädigten ersetzt; Kapitel, Hörstand und die übrigen Dateien bleiben genau gleich.
    Liefert die zu ersetzenden Namen, sonst None (ganzes Buch ersetzen)."""
    from . import integrity
    if not book.get("id") or not integrity.partial_ok(book["id"]) or not target.is_dir():
        return None
    bad = integrity.damaged_files(book["id"])
    old = {f.name for f in verify.audio_files(target) if f.parent == target}
    new = {n for rel, n in names.items() if Path(n).suffix.lower() in verify.AUDIO}
    if not bad or old != new or not bad <= new:
        return None
    return bad


@_frees_teil
def replace(book: dict, download: dict, edition: dict | None = None) -> str:
    """Ersetzt das Buch im Bestand: neuer Ordner wird daneben fertig aufgebaut, der alte wandert in den Papierkorb,
    dann rückt der neue an denselben Pfad. Gelöscht wird nichts. edition: Der neue Ordner enthält eine andere Lesung."""
    if not config.IMPORT_ENABLED:
        raise PermissionError("Die Ablage ist noch nicht freigeschaltet (ABW_IMPORT_ENABLED)")
    p = replace_plan(book, download)
    if p["problems"]:
        raise ValueError("; ".join(p["problems"]))
    src, target, bin_dir = source_dir(download), Path(p["target"]), Path(p["trash"])
    tmp = teil_dir(target, book["lang"])
    names = book_names(book, p["files"])
    only = partial_files(book, target, names)
    for rel in p["files"]:
        if only is not None and names[rel] not in only:
            continue  # unbeschädigte Datei bleibt die alte (unten verlinkt)
        dst = tmp / names[rel]
        if dst.exists():
            raise ValueError(f"Doppelter Dateiname im Download: {names[rel]}")
        place(src / rel, dst)
        if dst.stat().st_size != (src / rel).stat().st_size:
            raise IOError(f"Kopie von {Path(rel).name} ist unvollständig")
    if only is not None:
        # Nur beschädigte Dateien ersetzt: die übrigen Dateien des alten Ordners unverändert übernehmen
        for f in target.iterdir():
            if f.is_file() and not (tmp / f.name).exists() and f.name != "metadata.json":
                try:
                    os.link(f, tmp / f.name)
                except OSError:
                    shutil.copy2(f, tmp / f.name)
    epub = _epub_into(book, src, tmp, old=target)
    if (target / "metadata.json").is_file():  # deine Angaben aus Audiobookshelf bleiben erhalten
        carry_metadata(target / "metadata.json", tmp / "metadata.json", edition)
    else:
        write_metadata(tmp / "metadata.json", {**book, **{k: v for k, v in (edition or {}).items() if v and k in ("asin", "narrator", "release_date")}})
    if not any(f.suffix.lower() in (".jpg", ".jpeg", ".png") for f in tmp.iterdir()):
        for cov in (f for f in target.iterdir() if f.is_file() and f.suffix.lower() in (".jpg", ".jpeg", ".png")):
            shutil.copyfile(cov, tmp / cov.name)
    bin_dir.parent.mkdir(parents=True, exist_ok=True)
    os.rename(target, bin_dir)
    try:
        os.rename(tmp, target)
    except Exception:
        os.rename(bin_dir, target)  # alten Ordner zurück an seinen Platz
        raise
    if epub:
        _mark_epub(book)
    from . import reports
    if book.get("id"):
        reports.close_for_book(book["id"], "Das Buch wurde durch eine neue Fassung ersetzt.")
    return str(target)


def write_metadata(path: Path, book: dict) -> None:
    """Eigene metadata.json in den Buchordner legen. Mit WRITE_METADATA_JSON aus nicht: Audiobookshelf zieht eine
    metadata.json im Ordner bei jedem Scan vor und setzt dort geänderte Angaben sonst wieder zurück."""
    if config.WRITE_METADATA_JSON:
        path.write_text(json.dumps(metadata(book), ensure_ascii=False, indent=2), encoding="utf-8")


def metadata(book: dict) -> dict:
    """metadata.json im Format von Audiobookshelf: damit das Buch mit Serie, Bandnummer und ASIN eingelesen wird."""
    seq = (book.get("sequence") or "").strip()
    series = book.get("series")
    return {
        "title": book["title"], "subtitle": book.get("subtitle"),
        "authors": [a.strip() for a in (book.get("author") or "").split(",") if a.strip()],
        "narrators": [n.strip() for n in (book.get("narrator") or "").split(",") if n.strip()],
        "series": [f"{series} #{seq}" if seq else series] if series else [],
        "publishedYear": (book.get("release_date") or "")[:4] or None, "asin": book.get("asin"),
        "language": langs.BY_CODE[book["lang"]].abs if book["lang"] in langs.BY_CODE else "English",
    }


def _merge_into(book: dict, src: Path, target: Path, files: list[str]) -> str:
    """Hörbuch in einen vorhandenen Ordner ohne Tondateien legen (dort liegt das vorab geladene E-Book).
    Erst vollständig daneben kopieren und prüfen, dann die Dateien einzeln hineinschieben. Überschrieben wird nichts."""
    tmp = teil_dir(target, book["lang"])
    names = book_names(book, files)
    for rel in files:
        dst = tmp / names[rel]
        if dst.name in KEEP_EXISTING and (target / dst.name).exists():
            continue
        if dst.exists() or (target / dst.name).exists():
            raise ValueError(f"Doppelter Dateiname: {names[rel]}")
        place(src / rel, dst)
        if dst.stat().st_size != (src / rel).stat().st_size:
            raise IOError(f"Kopie von {Path(rel).name} ist unvollständig")
    epub = _epub_into(book, src, tmp, have=target)
    if not (target / "metadata.json").exists() and not (tmp / "metadata.json").exists():
        write_metadata(tmp / "metadata.json", book)
    for f in sorted(tmp.iterdir()):
        if (target / f.name).exists():
            continue  # metadata.json oder Cover aus dem Download: die vorhandene Datei bleibt
        os.rename(f, target / f.name)
    shutil.rmtree(tmp, ignore_errors=True)  # enthält höchstens noch die nicht übernommene metadata.json
    if epub:
        _mark_epub(book)
    return str(target)


@_frees_teil
def execute(book: dict, download: dict, overwrite: bool = False) -> str:
    """Kopiert in einen neuen Ordner und vergleicht die Grössen. Die Quelle bleibt liegen.
    overwrite (nur von Hand): Ein vorhandener Zielordner wandert vorher in den Papierkorb; gelöscht wird nichts."""
    if not config.IMPORT_ENABLED:
        raise PermissionError("Die Ablage ist noch nicht freigeschaltet (ABW_IMPORT_ENABLED)")
    p = plan(book, download)
    if p["problems"] and not (overwrite and p["overwritable"]):
        raise ValueError("; ".join(p["problems"]))
    src, target = source_dir(download), Path(p["target"])
    bin_dir = None
    if p.get("merge"):
        return _merge_into(book, src, target, p["files"])
    if target.exists():
        root = libraries.root(book)
        bin_dir = libraries.trash_for(root) / datetime.now().strftime("%Y-%m-%d") / book["lang"] / target.relative_to(root)
        if bin_dir.exists():
            raise ValueError("Im Papierkorb liegt heute schon ein Ordner dieses Buches")
    tmp = teil_dir(target, book["lang"])
    names = book_names(book, p["files"])
    for rel in p["files"]:
        dst = tmp / names[rel]  # flach ablegen, wie die bestehenden Bücher
        if dst.exists():
            raise ValueError(f"Doppelter Dateiname im Download: {names[rel]}")
        place(src / rel, dst)
        if dst.stat().st_size != (src / rel).stat().st_size:
            raise IOError(f"Kopie von {Path(rel).name} ist unvollständig")
    epub = _epub_into(book, src, tmp, old=target if bin_dir is not None else None)
    if not (tmp / "metadata.json").exists():
        write_metadata(tmp / "metadata.json", book)
    if bin_dir is None:
        tmp.rename(target)
        if epub:
            _mark_epub(book)
        return str(target)
    bin_dir.parent.mkdir(parents=True, exist_ok=True)
    os.rename(target, bin_dir)
    try:
        os.rename(tmp, target)
    except Exception:
        os.rename(bin_dir, target)  # alten Ordner zurück an seinen Platz
        raise
    if epub:
        _mark_epub(book)
    from . import reports
    reports.close_for_book(book["id"], "Das Buch wurde durch eine neue Fassung ersetzt.")
    return str(target)
