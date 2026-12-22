"""Ordnerstruktur prüfen: Liegen die Bücher aus Audiobookshelf so, wie das eingestellte Schema es verlangt?

Abweichungen erscheinen als Vorschlag alt → neu. Umsetzen verschiebt den Buchordner mit einem einzigen rename im selben
Dateisystem und meldet eine Datei des neuen Ordners dem Ordner-Wächter von Audiobookshelf. Audiobookshelf erkennt das Buch
am Inode wieder und ändert nur den Pfad: Element-ID, Hörfortschritt, Lesezeichen, Sammlungen und Metadaten bleiben.
Hardlinks bleiben Hardlinks (ein Torrent seedet weiter aus seinem eigenen Ordner). Kopiert oder gelöscht wird nichts;
jeder Umzug lässt sich zurücknehmen."""
import os
import re
import threading
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import httpx

from . import abs as abs_mod
from . import config, db, folders, importer, libraries

ACTIVE = ("queued", "downloading", "arrived", "verified", "review", "imported")
PER_BATCH = 25
WAIT = 3  # Sekunden, die ein Umzug auf die Meldung von Audiobookshelf wartet
LATER = 120  # Sekunden, die ABW danach im Hintergrund weiter wartet (etwa ohne Ordner-Wächter auf NFS)
LIST_LIMIT = 300

FILE_TASKS = ("convert", "chapters", "embed", "libsplit", "upgrade")  # Aufgaben, die Dateien im Bestand anfassen
SETTLE = 1800  # Sekunden, die «alle verschieben» höchstens auf laufende Aufgaben wartet

_job = {"running": False, "done": 0, "total": 0, "current": None, "failed": [], "text": None, "waiting": None, "paused": False}
SUMMARY_AGE = 1800  # Sekunden; die Prüfung liest den ganzen Bestand und dauert bei einigen tausend Büchern Sekunden
_summary: tuple[float, dict] | None = None
_lock = threading.Lock()
_thread: threading.Thread | None = None
_later: list[dict] = []  # Umzüge, deren neuen Ort Audiobookshelf noch nicht gemeldet hat
_later_lock = threading.Lock()
_later_thread: threading.Thread | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _norm(rel: str) -> str:
    return unicodedata.normalize("NFC", rel or "").strip("/")


# Unter Windows, über SMB und auf exFAT unzulässig: diese Zeichen, Steuerzeichen und Punkt oder Leerzeichen am Ende
UNSAFE = re.compile(r'[<>:"\\|?*\x00-\x1f]|[ .]$')


def _parts(rel: str) -> list[str]:
    """Ordnerteile wie das Schema sie schreibt: «Die drei ???» und «Die drei» gelten als gleich, ebenso «Tot.» und «Tot».
    Mit Windows-sicheren Namen (FOLDER_SAFE) nicht: dann soll die Prüfung solche Ordner umbenennen."""
    return [(x if config.FOLDER_SAFE and UNSAFE.search(x) else folders.clean(x, safe=False)).casefold()
            for x in _norm(rel).split("/") if x]


def _books(c, book_id: int | None = None) -> list[dict]:
    sql = ("SELECT b.*, e.name series FROM book b LEFT JOIN edition e ON e.id=b.edition_id"
           " WHERE b.owned=1 AND b.rel_path IS NOT NULL AND b.abs_item_id IS NOT NULL")
    return [dict(r) for r in c.execute(sql + (" AND b.id=?" if book_id else ""), (book_id,) if book_id else ())]


def want_rel(book: dict, author: str | None = None) -> str:
    """Ort des Buchs allein nach dem Schema, relativ zur Bibliothek."""
    series_dir, name = importer.target_rel(book, fit_existing=False, author=author)
    return _norm(str(Path(series_dir) / name) if series_dir not in ("", ".") else name)


def _authors_dir(book: dict, rel: str) -> str | None:
    """Ordner im bisherigen Pfad, dessen Name alle Autoren eines Buchs mit mehreren Autoren enthält
    («Douglas Preston Lincoln Child»). Er bleibt anstelle des Ordners nach {author} oder {authors}."""
    names = abs_mod.all_authors(book.get("author"))
    if len(names) < 2:
        return None
    words = lambda text: " " + " ".join(re.findall(r"\w+", "".join(
        ch for ch in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(ch)))) + " "
    return next((d for d in _norm(rel).split("/")[:-1] if all(words(n) in words(d) for n in names)), None)


def _check(c, books: list[dict]) -> list[dict]:
    """Vorschläge mit Hindernissen. Ein Hindernis heisst: nicht mit einem Klick umsetzbar."""
    key = lambda b: (libraries.lib_of(b), b["lang"])
    by_place: dict[tuple, list[int]] = {}
    for b in _books(c):  # alle Bücher im Bestand, auch wenn nur eines geprüft wird
        by_place.setdefault((*key(b), _norm(b["rel_path"])), []).append(b["id"])
    holds_books = {(lib, lang, rel.rsplit("/", i)[0]) for lib, lang, rel in by_place for i in range(1, rel.count("/") + 1)}
    busy = {r[0] for r in c.execute(f"SELECT book_id FROM download WHERE state IN ({','.join('?' * len(ACTIVE))})", ACTIVE)}
    ignored = {r["book_id"]: r["to_rel"] for r in c.execute("SELECT book_id, to_rel FROM folder_ignore")}
    out = []
    wanted: dict[tuple, list[dict]] = {}
    for b in books:
        cur = _norm(b["rel_path"])
        try:
            want = want_rel(b)
        except Exception as exc:  # Schema passt nicht zu den Angaben des Buchs
            want, problems = "", [f"Kein Ziel nach dem Schema: {exc}"]
        else:
            problems = []
            if (keep := _authors_dir(b, cur)) and {"author", "authors"} & set(folders.PH.findall(
                    config.FOLDER_SERIES if b.get("edition_id") else config.FOLDER_SINGLE)):
                want = want_rel(b, author=keep)
        if want == cur or (want and _parts(want) == _parts(cur)):
            continue
        lib, lang = key(b)
        if len(by_place.get((lib, lang, cur), [])) > 1:
            problems.append("Mehrere Bücher teilen sich diesen Ordner")
        if (lib, lang, cur) in holds_books:
            problems.append("Im Ordner liegen weitere Bücher")
        if want and (want.startswith(cur + "/") or cur.startswith(want + "/")):
            problems.append("Der neue Ordner läge im bisherigen oder umgekehrt")
        if want and (lib, lang, want) in by_place:
            problems.append("Am Ziel liegt schon ein anderes Buch")
        if b["id"] in busy:
            problems.append("Für dieses Buch läuft gerade ein Download oder eine Ablage")
        p = {"book_id": b["id"], "title": b["title"], "author": abs_mod.primary_author(b.get("author")), "lang": b["lang"],
             "series": b.get("series"), "sequence": b.get("sequence"), "series_id": None, "edition_id": b.get("edition_id"),
             "from": cur, "to": want, "problems": problems, "_lib": lib,
             # «group»: auch der Ordner der Serie oder des Autors ändert sich, nicht nur der Buchordner
             "kind": "group" if want and _parts(want)[:-1] != _parts(cur)[:-1] else "name",
             "ignored": bool(want) and ignored.get(b["id"]) == want}
        out.append(p)
        if want:
            wanted.setdefault((lib, lang, want), []).append(p)
    for group in wanted.values():
        if len(group) > 1:
            for p in group:
                p["problems"].append("Ein anderes Buch bekäme denselben Ordner")
    return out


def marker_files(c, books: list[dict] | None = None) -> list[dict]:
    """Von ABW abgelegte Bücher, deren Dateien noch den Auftragsnamen des Downloads tragen («abw-1207-4d03e94c.m4b»).
    Gelesen werden nur die Ordner dieser Bücher, nicht die ganze Bibliothek."""
    filed = {r[0] for r in c.execute("SELECT DISTINCT book_id FROM download WHERE imported_to IS NOT NULL")}
    busy = {r[0] for r in c.execute(f"SELECT book_id FROM download WHERE state IN ({','.join('?' * len(ACTIVE))})", ACTIVE)}
    out = []
    for b in books if books is not None else _books(c):
        if b["id"] not in filed:
            continue
        try:
            folder = on_disk(libraries.root(b), b["rel_path"])
            names = sorted(x.name for x in folder.iterdir() if x.is_file())
        except (OSError, ValueError):
            continue
        old = [n for n in names if importer.MARKER_FILE.match(n)]
        if not old:
            continue
        files = [{"from": n, "to": importer.unmarked(b, n)} for n in old]
        problems = []
        if len({f["to"] for f in files}) < len(files) or any(f["to"] in names for f in files):
            problems.append("Im Ordner liegt schon eine Datei mit dem neuen Namen")
        if b["id"] in busy:
            problems.append("Für dieses Buch läuft gerade ein Download oder eine Ablage")
        out.append({"book_id": b["id"], "title": b["title"], "author": abs_mod.primary_author(b.get("author")), "lang": b["lang"],
                    "folder": b["rel_path"], "files": files, "problems": problems})
    return out


def rename_files(book_id: int) -> dict:
    """Dateien mit dem Auftragsnamen im Buchordner nach dem Buch benennen. Umbenennen im selben Ordner: Audiobookshelf
    erkennt die Dateien am Inode wieder, Hörfortschritt und Kapitel bleiben. Überschrieben wird nichts."""
    if not config.IMPORT_ENABLED:
        raise PermissionError("ABW darf nicht in die Bibliothek schreiben (ABW_IMPORT_ENABLED)")
    c = db.conn()
    books = _books(c, book_id)
    if not books:
        raise LookupError("Buch nicht im Bestand")
    found = marker_files(c, books)
    if not found:
        return {"text": "Keine Datei mit dem Namen des Downloads mehr im Ordner"}
    item = found[0]
    if item["problems"]:
        raise ValueError(item["problems"][0])
    b = books[0]
    folder = on_disk(libraries.root(b), b["rel_path"])
    if importer.busy(folder):
        raise ValueError("Für dieses Buch läuft gerade eine Ablage")
    done = 0
    for f in item["files"]:
        dst = folder / f["to"]
        if dst.exists():
            raise ValueError(f"Im Ordner liegt schon «{f['to']}»")
        os.rename(folder / f["from"], dst)
        done += 1
    try:
        with abs_mod._client() as http:
            http.post(f"/api/items/{b['abs_item_id']}/scan").raise_for_status()
    except httpx.HTTPError:
        pass  # der Ordner-Wächter oder der nächste Scan holen es nach
    return {"text": f"{done} Datei umbenannt" if done == 1 else f"{done} Dateien umbenannt", "renamed": done}


def overview(limit: int = LIST_LIMIT) -> dict:
    c = db.conn()
    books = _books(c)
    props = _check(c, books)
    eds = {r["id"]: r["series_id"] for r in c.execute("SELECT id, series_id FROM edition")}
    for p in props:
        p["series_id"] = eds.get(p["edition_id"])
        p.pop("_lib", None)
    hidden = [p for p in props if p["ignored"]]
    props = [p for p in props if not p["ignored"]]
    props.sort(key=lambda p: (bool(p["problems"]), (p["series"] or p["author"] or "").lower(), p["from"].lower()))
    ready = [p for p in props if not p["problems"]]
    kinds = {k: sum(1 for p in ready if p["kind"] == k) for k in ("name", "group")}
    blocked = [p for p in props if p["problems"]]
    moved = [dict(r) for r in c.execute(
        "SELECT m.id, m.book_id, m.old_rel, m.new_rel, m.moved_at, m.abs_ok, b.title, b.lang FROM folder_move m"
        " LEFT JOIN book b ON b.id=m.book_id WHERE m.undone_at IS NULL ORDER BY m.id DESC LIMIT ?", (limit,))]
    hidden.sort(key=lambda p: ((p["series"] or p["author"] or "").lower(), p["from"].lower()))
    return {"scheme_series": config.FOLDER_SERIES, "scheme_single": config.FOLDER_SINGLE, "total": len(books),
            "fits": len(books) - len(props) - len(hidden), "ready_count": len(ready), "kinds": kinds, "blocked_count": len(blocked),
            "ready": ready[:limit], "blocked": blocked[:limit], "ignored": hidden[:limit], "ignored_count": len(hidden),
            "moved": moved, "job": job(), "writable": config.IMPORT_ENABLED,
            "files": marker_files(c, books)[:limit] if limit else []}


def summary() -> dict:
    """Zahlen für die Übersicht, zwischengespeichert. Vor dem ersten Einlesen (leerer Bestand) nur kurz, damit die
    Karte nach dem Einrichten bald erscheint."""
    global _summary
    if _summary and time.monotonic() - _summary[0] < (SUMMARY_AGE if _summary[1]["total"] else 60):
        return _summary[1]
    o = overview(limit=0)
    out = {k: o[k] for k in ("total", "fits", "ready_count", "kinds", "blocked_count")}
    _summary = (time.monotonic(), out)
    return out


def _stale() -> None:
    global _summary
    _summary = None


def ignore(book_id: int) -> dict:
    """Vorschlag ausblenden. Ändert sich das Ziel (anderes Schema, andere Angaben), erscheint er wieder."""
    _stale()
    c = db.conn()
    p = next((x for x in _check(c, _books(c, book_id)) if x["book_id"] == book_id), None)
    if not p or not p["to"]:
        raise LookupError("Kein Vorschlag für dieses Buch")
    c.execute("INSERT OR REPLACE INTO folder_ignore(book_id, to_rel, at) VALUES(?,?,?)", (book_id, p["to"], _now()))
    return {"text": "Vorschlag ausgeblendet"}


def unignore(book_id: int) -> dict:
    _stale()
    db.conn().execute("DELETE FROM folder_ignore WHERE book_id=?", (book_id,))
    return {"text": "Vorschlag wieder sichtbar"}


def _abs_item(http: httpx.Client, item_id: str) -> dict:
    return http.get(f"/api/items/{item_id}").raise_for_status().json()


def _prune(folder: Path, root: Path) -> None:
    """Leer gewordene Ordner über dem alten Ort entfernen, bis zur Bibliothek (nur ganz leere)."""
    for p in [folder, *folder.parents]:
        if p == root or not p.is_relative_to(root):
            break
        try:
            p.rmdir()
        except OSError:
            break


def _essentials(meta: dict) -> dict:
    """Titel, Untertitel, Autoren und Serien eines Audiobookshelf-Elements in der Form, die PATCH …/media annimmt."""
    return {"title": meta.get("title"), "subtitle": meta.get("subtitle"),
            "authors": [{"name": a.get("name")} for a in meta.get("authors") or []],
            "series": [{"name": x.get("name"), "sequence": x.get("sequence")} for x in meta.get("series") or []]}


def on_disk(root: Path, rel: str) -> Path:
    """Pfad, wie er auf der Platte steht. Audiobookshelf und die Datenbank schreiben Umlaute zusammengesetzt (NFC),
    manche Freigaben (macOS, einige NAS) speichern sie zerlegt (NFD); dann gilt der Eintrag mit gleicher NFC-Form."""
    path = root
    for part in Path(rel).parts:
        if not (path / part).exists() and path.is_dir():
            want = unicodedata.normalize("NFC", part)
            part = next((x.name for x in path.iterdir() if unicodedata.normalize("NFC", x.name) == want), part)
        path = path / part
    return path


def _confirm(http: httpx.Client, book: dict, new_rel: str, keep: dict) -> bool:
    """Führt Audiobookshelf das Buch unter dem neuen Ordner? Dann Titel, Autoren und Serie wie vor dem Umzug sichern:
    ohne eigene Metadaten-Datei könnte Audiobookshelf sie aus den neuen Ordnernamen lesen."""
    try:
        now = _abs_item(http, book["abs_item_id"])
    except httpx.HTTPError:
        return False
    if _norm(now.get("relPath")) != _norm(new_rel):
        return False
    if _essentials(now.get("media", {}).get("metadata", {})) != keep:
        http.patch(f"/api/items/{book['abs_item_id']}/media", json={"metadata": keep}).raise_for_status()
    return True


def _confirm_later(book: dict, new_rel: str, keep: dict) -> None:
    global _later_thread
    with _later_lock:
        _later.append({"book": book, "new_rel": new_rel, "keep": keep, "until": time.monotonic() + LATER})
        if _later_thread is None:
            _later_thread = threading.Thread(target=_run_later, daemon=True, name="abw-umzug-abs")
            _later_thread.start()


def _run_later() -> None:
    """Wartet im Hintergrund auf Audiobookshelf, damit ein Umzug nicht an der Meldung hängt."""
    global _later_thread
    while True:
        time.sleep(2)
        with _later_lock:
            if not _later:
                _later_thread = None
                return
            todo = list(_later)
        done = []
        try:
            with abs_mod._client() as http:
                for x in todo:
                    if _confirm(http, x["book"], x["new_rel"], x["keep"]):
                        db.conn().execute("UPDATE folder_move SET abs_ok=1 WHERE book_id=? AND new_rel=? AND abs_ok=0",
                                          (x["book"]["id"], x["new_rel"]))
                        done.append(x)
        except Exception:  # noqa: BLE001  der nächste Bestandsabgleich holt den Pfad ohnehin nach
            pass
        with _later_lock:
            for x in todo:
                if x in done or time.monotonic() > x["until"]:
                    _later.remove(x)


def _move(book: dict, old_rel: str, new_rel: str) -> dict:
    """Ordner verschieben und Audiobookshelf den neuen Ort melden. Liefert {abs_ok, text}."""
    if not config.IMPORT_ENABLED:
        raise PermissionError("ABW darf nicht in die Bibliothek schreiben (ABW_IMPORT_ENABLED)")
    root = libraries.root(book)
    src, dst = on_disk(root, old_rel), root / new_rel
    if not root.is_dir():
        raise ValueError("Die Bibliothek ist nicht eingebunden")
    if not src.is_dir():
        raise ValueError("Der bisherige Ordner fehlt (oder ist eine einzelne Datei)")
    if dst.exists():
        raise ValueError("Am Ziel liegt schon ein Ordner; ABW überschreibt nichts")
    if importer.busy(src) or importer.busy(dst):
        raise ValueError("Für dieses Buch läuft gerade eine Ablage")
    if not libraries.same_fs(src, dst):
        raise ValueError("Ziel liegt auf einem anderen Laufwerk; ABW verschiebt nur ohne Kopieren")
    with abs_mod._client() as http:
        before = _abs_item(http, book["abs_item_id"])
        meta = before.get("media", {}).get("metadata", {})
        keep = _essentials(meta)
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.rename(src, dst)
        except OSError as exc:
            _prune(dst.parent, root)
            raise ValueError(f"Verschieben nicht möglich: {exc.strerror or exc}")
        _prune(src.parent, root)
        abs_mod.scan(book["lang"], dst)
        deadline = time.monotonic() + WAIT
        while not (ok := _confirm(http, book, new_rel, keep)) and time.monotonic() <= deadline:
            time.sleep(1)
    if not ok:
        _confirm_later(book, new_rel, keep)
    c = db.conn()
    c.execute("UPDATE book SET rel_path=? WHERE id=?", (new_rel, book["id"]))
    c.execute("UPDATE book SET pre_path=? WHERE id=? AND pre_path=?", (new_rel, book["id"], old_rel))
    c.execute("UPDATE download SET imported_to=? WHERE book_id=? AND imported_to=?", (str(dst), book["id"], str(src)))
    text = ("Verschoben; Audiobookshelf führt das Buch unter dem neuen Ordner weiter" if ok else
            "Verschoben; Audiobookshelf meldet den neuen Ort noch nicht, ABW wartet im Hintergrund weiter")
    return {"abs_ok": ok, "text": text, "src": str(src), "dst": str(dst)}


def _plan_all(c) -> dict[int, dict]:
    """Vorschläge für den ganzen Bestand: ob zwei Bücher denselben Ordner bekämen, zeigt erst der Blick auf alle."""
    return {p["book_id"]: p for p in _check(c, _books(c))}


def move(book_id: int, plan: dict[int, dict] | None = None) -> dict:
    _stale()
    c = db.conn()
    books = _books(c, book_id)
    if not books:
        raise LookupError("Buch nicht im Bestand")
    p = (plan if plan is not None else _plan_all(c)).get(book_id)
    if not p:
        return {"text": "Das Buch liegt schon nach dem Schema"}
    if p["problems"]:
        raise ValueError(p["problems"][0])
    r = _move(books[0], p["from"], p["to"])
    c.execute("INSERT INTO folder_move(book_id, old_rel, new_rel, moved_at, abs_ok) VALUES(?,?,?,?,?)",
              (book_id, p["from"], p["to"], _now(), int(r["abs_ok"])))
    return {"text": r["text"], "abs_ok": r["abs_ok"]}


def job() -> dict:
    """Stand des laufenden oder letzten Sammelumzugs."""
    return {**_job, "failed": list(_job["failed"])}


def busy() -> bool:
    return _job["running"]


def move_many(book_ids: list[int]) -> dict:
    """Startet den Sammelumzug im Hintergrund: Jedes Buch wartet auf Audiobookshelf, 25 Bücher dauern einige Minuten."""
    ids = list(dict.fromkeys(book_ids))[:PER_BATCH]
    _start(_run_many, ids, len(ids))
    return {"text": f"{len(ids)} Buchordner werden verschoben", "job": job()}


def move_all(kind: str) -> dict:
    """Pausiert die Automatik, wartet, bis keine Aufgabe mehr Dateien im Bestand anfasst, und verschiebt dann alle
    Vorschläge dieser Art ohne Hindernis. Danach gilt die Pause wieder so wie vorher."""
    if kind not in ("name", "group"):
        raise ValueError("Unbekannte Art von Vorschlag")
    _start(_run_all, kind, 0)
    return {"text": "Automatik pausiert, alle Buchordner werden verschoben", "job": job()}


def _start(target, arg, total: int) -> None:
    global _thread
    if not config.IMPORT_ENABLED:
        raise ValueError("ABW darf nicht in die Bibliothek schreiben (ABW_IMPORT_ENABLED)")
    with _lock:
        if _job["running"]:
            raise ValueError("Ein Sammelumzug läuft schon")
        _job.update(running=True, done=0, total=total, current=None, failed=[], text=None, waiting=None, paused=False)
    _thread = threading.Thread(target=target, args=(arg,), daemon=True, name="abw-umzug")
    _thread.start()


def _busy_tasks() -> list[str]:
    from . import tasks  # tasks lädt viele Module; erst hier, damit restructure leicht bleibt
    names = [tasks.TASKS[k][0] for k in FILE_TASKS if tasks._state[k]["running"]]
    if importer._ACTIVE:
        names.append("Ablage")
    return names


def _settle() -> None:
    """Wartet, bis keine Aufgabe mehr im Bestand arbeitet. Die Pause hält neue Läufe an, ein laufender endet von selbst."""
    deadline = time.monotonic() + SETTLE
    while names := _busy_tasks():
        if time.monotonic() > deadline:
            raise ValueError("Laufende Aufgaben wurden nicht fertig: " + ", ".join(names))
        _job["waiting"] = ", ".join(names)
        time.sleep(5)
    _job["waiting"] = None


def _pause() -> None:
    db.set_setting("folders_resume", db.stored("auto_paused"))
    db.set_setting("auto_paused", "1")
    _job["paused"] = True


def resume() -> None:
    """Pause auf den Stand vor «alle verschieben» zurücksetzen; auch nach einem Neustart mitten im Lauf."""
    before = db.stored("folders_resume")
    if not before:
        return
    db.set_setting("auto_paused", before)
    db.set_setting("folders_resume", "")
    _job["paused"] = False
    if before == "0" and db.setting("auto_search") == "1":
        from . import tasks
        tasks.request("auto")


def _move_each(ids: list[int], plan: dict[int, dict], settle: bool = False) -> None:
    c = db.conn()
    titles = {r["id"]: r["title"] for r in c.execute(f"SELECT id, title FROM book WHERE id IN ({','.join('?' * len(ids))})", ids)}
    for bid in ids:
        if settle:
            _settle()  # nicht pausierbare Aufgaben (Sammelbände teilen) können zwischendurch starten
        _job["current"] = titles.get(bid)
        try:
            move(bid, plan)
            _job["done"] += 1
        except (ValueError, LookupError, OSError, PermissionError, httpx.HTTPError) as exc:
            _job["failed"].append({"book_id": bid, "title": titles.get(bid), "error": str(exc)})
    failed = _job["failed"]
    _job["text"] = f"{_job['done']} verschoben, {len(failed)} nicht: {failed[0]['error']}" if failed else f"{_job['done']} verschoben"


def _run_many(ids: list[int]) -> None:
    try:
        _move_each(ids, _plan_all(db.conn()))
    except Exception as exc:  # noqa: BLE001  der Stand soll nie auf «läuft» hängen bleiben
        _job["text"] = f"Sammelumzug abgebrochen: {exc}"[:300]
    finally:
        _job.update(running=False, current=None)


def _run_all(kind: str) -> None:
    try:
        _pause()
        _settle()
        plan = _plan_all(db.conn())  # erst nach der Pause planen: so sieht der Plan den ruhigen Bestand
        ids = [bid for bid, p in sorted(plan.items(), key=lambda kv: kv[1]["from"].lower())
               if p["kind"] == kind and not p["problems"] and not p["ignored"]]
        _job["total"] = len(ids)
        if ids:
            _move_each(ids, plan, settle=True)
        else:
            _job["text"] = "Nichts zu verschieben"
    except Exception as exc:  # noqa: BLE001
        _job["text"] = f"Sammelumzug abgebrochen: {exc}"[:300]
    finally:
        try:
            resume()
        finally:
            _job.update(running=False, current=None, waiting=None)


def undo(move_id: int) -> dict:
    _stale()
    c = db.conn()
    m = c.execute("SELECT * FROM folder_move WHERE id=? AND undone_at IS NULL", (move_id,)).fetchone()
    if not m:
        raise LookupError("Umzug nicht gefunden oder schon zurückgenommen")
    books = _books(c, m["book_id"])
    if not books:
        raise LookupError("Buch nicht mehr im Bestand")
    if _norm(books[0]["rel_path"]) != _norm(m["new_rel"]):
        raise ValueError("Das Buch liegt inzwischen anderswo")
    r = _move(books[0], m["new_rel"], m["old_rel"])
    c.execute("UPDATE folder_move SET undone_at=? WHERE id=?", (_now(), move_id))
    return {"text": "Zurück am alten Ort" if r["abs_ok"] else "Zurück am alten Ort; Audiobookshelf meldet ihn noch nicht"}
