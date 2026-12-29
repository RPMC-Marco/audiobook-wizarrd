"""MP3 zu M4B: viele Dateien eines Buchs zu einer M4B mit Kapiteln zusammenfassen.

Ablauf: M4B als Teil-Datei im Buchordner bauen, gegen die Originale prüfen (Laufzeit, Kapitelzahl, abspielbar),
erst dann die Originale in den Papierkorb verschieben (siehe libraries.trash_for). Gelöscht wird hier nichts.
"""
import json
import os
import re
import subprocess
import tempfile
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import db, libraries, verify

SOURCES = {".mp3", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".wma"}
COPYABLE = {"aac"}  # schon AAC: ohne Neukodierung übernehmen
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")  # Tagesordner im Papierkorb
CPU_LIMIT = 25  # Prozent CPU des ganzen Rechners, darüber wartet die Automatik
CPU_WINDOW = 20  # Sekunden Messdauer
BUSY_TASKS = ("verify", "integrity", "libsplit", "embed")  # Aufgaben mit viel Platten- und Rechenarbeit
progress_now: dict = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def natural(p: Path):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(p))]


def folder_of(book: dict) -> Path:
    return libraries.root(book) / book["rel_path"]


def sources(folder: Path) -> list[Path]:
    return sorted((p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in SOURCES and not p.name.startswith(".")), key=natural)


def plan(book: dict) -> dict:
    """Was würde passieren? Ändert nichts."""
    problems = []
    folder = folder_of(book) if book.get("rel_path") else None
    files = sources(folder) if folder and folder.is_dir() else []
    if not folder or not folder.is_dir():
        problems.append(UNREACHABLE)
    elif len(files) < 2:
        problems.append("Das Buch besteht nicht aus mehreren Audiodateien")
    elif any(p.suffix.lower() in (".m4b",) for p in folder.rglob("*") if p.is_file() and not p.name.startswith(".")):
        problems.append("Im Ordner liegt schon eine M4B-Datei neben den Einzeldateien")
    elif len({p.suffix.lower() for p in files}) > 1:
        problems.append("Die Dateien haben verschiedene Formate")
    bin_dir = libraries.trash_root(book) / datetime.now().strftime("%Y-%m-%d") / book["lang"] / (book.get("rel_path") or "")
    if not problems:  # vor dem Kodieren prüfen, ob die Originale danach in den Papierkorb passen
        if bin_dir.exists():
            problems.append("Im Papierkorb liegt heute schon ein Ordner dieses Buches")
        elif not libraries.same_fs(folder, bin_dir):
            problems.append("Der Papierkorb liegt auf einem anderen Laufwerk als das Buch")
    name = importer_clean(book["title"]) + ".m4b"
    return {"folder": str(folder) if folder else "", "files": len(files), "bytes": sum(p.stat().st_size for p in files),
            "target": name, "trash": str(bin_dir), "problems": problems}


def importer_clean(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r'[/\\\0<>|"?*:]', " ", name)).strip(" .")[:150]


def _esc(text: str) -> str:
    return re.sub(r"([=;#\\\n])", r"\\\1", text)


def _bitrate(kbps: float) -> int:
    want = max(48, min(128, kbps * 0.8))
    return min((48, 64, 80, 96, 112, 128), key=lambda b: abs(b - want))


def convert(book: dict, report=lambda pct: None) -> dict:
    """Führt die Umwandlung aus. Wirft bei jedem Zweifel einen Fehler und lässt die Originale unberührt."""
    p = plan(book)
    if p["problems"]:
        raise ValueError("; ".join(p["problems"]))
    folder = Path(p["folder"])
    files = sources(folder)
    infos = []
    for f in files:
        out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", "-select_streams", "a:0", str(f)],
                             capture_output=True, text=True, timeout=120)
        if out.returncode != 0:
            raise ValueError(f"{f.name} ist nicht lesbar")
        d = json.loads(out.stdout)
        st = (d.get("streams") or [{}])[0]
        infos.append({"dur": float(d["format"].get("duration") or 0), "codec": st.get("codec_name"), "ch": int(st.get("channels") or 2),
                      "br": float(d["format"].get("bit_rate") or 0) / 1000, "title": (d["format"].get("tags") or {}).get("title")})
    total = sum(i["dur"] for i in infos)
    if total < 60 or any(i["dur"] <= 0 for i in infos):
        raise ValueError("Mindestens eine Datei hat keine lesbare Laufzeit")
    copy = all(i["codec"] in COPYABLE for i in infos)
    kbps = _bitrate(sum(i["br"] * i["dur"] for i in infos) / total)
    channels = 1 if all(i["ch"] == 1 for i in infos) else 2

    target = folder / p["target"]
    part = folder / (".abw-teil-" + p["target"])
    if target.exists() or part.exists():
        raise ValueError("Die Zieldatei oder ein unfertiger Versuch existiert schon")
    cover = next((c for c in (folder / "cover.jpg", folder / "cover.png") if c.is_file()), None)
    with tempfile.TemporaryDirectory() as tmp:
        lst, meta = Path(tmp) / "liste.txt", Path(tmp) / "meta.txt"
        lst.write_text("".join("file '" + str(f).replace("'", "'\\''") + "'\n" for f in files), encoding="utf-8")
        lines = [";FFMETADATA1", f"title={_esc(book['title'])}", f"album={_esc(book['title'])}",
                 f"artist={_esc(book.get('author') or '')}", f"album_artist={_esc(book.get('author') or '')}", "genre=Audiobook"]
        pos = 0.0
        generic = len({i["title"] for i in infos if i["title"]}) <= 1  # alle Dateien tragen denselben Titel: dann zählt der Dateiname
        for f, i in zip(files, infos):
            name = f.stem if generic or not i["title"] else i["title"]
            lines += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={int(pos * 1000)}", f"END={int((pos + i['dur']) * 1000)}", f"title={_esc(name)}"]
            pos += i["dur"]
        meta.write_text("\n".join(lines) + "\n", encoding="utf-8")
        cmd = ["nice", "-n", "19", "ionice", "-c3", "ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-i", str(meta)]
        if cover:
            cmd += ["-i", str(cover)]
        cmd += ["-map", "0:a", "-map_metadata", "1", "-map_chapters", "1"]
        cmd += ["-c:a", "copy"] if copy else ["-c:a", "aac", "-b:a", f"{kbps}k", "-ac", str(channels), "-threads", "2"]
        if cover:
            cmd += ["-map", "2:v", "-c:v", "copy", "-disposition:v", "attached_pic"]
        cmd += ["-movflags", "+faststart", "-f", "ipod", "-progress", "pipe:1", str(part)]
        # stderr in eine Datei: eine Pipe, die erst nach stdout gelesen wird, läuft bei vielen Fehlermeldungen
        # (beschädigte MP3) voll, dann warten ffmpeg und wir für immer aufeinander
        with open(Path(tmp) / "ffmpeg.log", "w+", encoding="utf-8", errors="replace") as log:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=log, text=True)
            for line in proc.stdout:
                if line.startswith("out_time_ms="):
                    try:
                        report(min(0.99, int(line.split("=")[1]) / 1e6 / total))
                    except ValueError:
                        pass
            if proc.wait() != 0:
                part.unlink(missing_ok=True)
                log.seek(0)
                raise RuntimeError(f"ffmpeg ist gescheitert: {log.read().strip()[-200:]}")

    # Prüfung gegen die Originale, bevor irgendetwas verschoben wird
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_chapters", str(part)],
                             capture_output=True, text=True, timeout=120)
        d = json.loads(out.stdout or "{}")
        got = float((d.get("format") or {}).get("duration") or 0)
        if abs(got - total) > max(5, total * 0.005):
            raise ValueError(f"Laufzeit der M4B weicht ab ({round(got)} s statt {round(total)} s)")
        if len(d.get("chapters") or []) != len(files):
            raise ValueError("Die Kapitelzahl stimmt nicht mit der Zahl der Dateien überein")
        if not verify.decodes(part, False) or not verify.decodes(part, True):
            raise ValueError("Die M4B lässt sich am Anfang oder Ende nicht abspielen")
    except Exception:
        part.unlink(missing_ok=True)
        raise

    # Originale in den Papierkorb (gleiche Platte, darum nur Umbenennen), dann die M4B an ihren Platz
    bin_dir = Path(p["trash"])
    bin_dir.mkdir(parents=True, exist_ok=False)
    moved = []
    try:
        for f in files:
            dst = bin_dir / f.relative_to(folder)
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.rename(f, dst)
            moved.append((f, dst))
        os.rename(part, target)
    except Exception:
        for f, dst in moved:  # alles zurück an den alten Platz
            os.rename(dst, f)
        part.unlink(missing_ok=True)
        # leer gebliebene Papierkorb-Ordner weg, sonst scheitert ein neuer Versuch am selben Tag
        top = libraries.trash_root(book)
        for sub in [*sorted((d for d in bin_dir.rglob("*") if d.is_dir()), key=lambda d: -len(d.parts)), bin_dir, *bin_dir.parents]:
            if sub == top or not sub.is_relative_to(top):
                break
            if sub.is_dir() and not any(sub.iterdir()):
                sub.rmdir()
        raise
    for sub in sorted((d for d in folder.rglob("*") if d.is_dir()), key=lambda d: -len(d.parts)):
        if not any(sub.iterdir()):
            sub.rmdir()  # leere CD-Unterordner
    return {"files": len(files), "src_bytes": p["bytes"], "out_bytes": target.stat().st_size, "minutes": round(total / 60),
            "mode": "übernommen" if copy else f"{kbps} kbit/s", "trash": str(bin_dir)}


def run_job(book_id: int) -> dict:
    from . import abs as abs_mod
    c = db.conn()
    b = c.execute("SELECT b.*, e.name series FROM book b LEFT JOIN edition e ON e.id=b.edition_id WHERE b.id=?", (book_id,)).fetchone()
    if not b or not b["owned"]:
        raise LookupError("Buch nicht im Bestand")
    book = dict(b)
    jid = c.execute("INSERT INTO convert_job(book_id, state, started) VALUES(?,?,?)", (book_id, "running", _now())).lastrowid
    progress_now.update(book_id=book_id, title=book["title"], pct=0.0)
    try:
        res = convert(book, lambda pct: progress_now.update(pct=pct))
        c.execute("UPDATE convert_job SET state='done', finished=?, message=?, src_files=?, src_bytes=?, out_bytes=? WHERE id=?",
                  (_now(), f"{res['files']} Dateien zu einer M4B, {res['minutes'] // 60} h {res['minutes'] % 60:02d} min, Ton {res['mode']}",
                   res["files"], res["src_bytes"], res["out_bytes"], jid))
        c.execute("UPDATE book SET num_files=1 WHERE id=?", (book_id,))
        try:
            abs_mod.scan(book["lang"], libraries.root(book) / book["rel_path"] if book.get("rel_path") else None)
        except Exception:
            pass
        return res
    except Exception as exc:
        state = "skipped" if isinstance(exc, ValueError) else "failed"
        c.execute("UPDATE convert_job SET state=?, finished=?, message=? WHERE id=?", (state, _now(), str(exc)[:300], jid))
        raise
    finally:
        progress_now.clear()
        _trash_changed()


def recover() -> None:
    """Beim Start: Aufträge, die ein Neustart unterbrochen hat. Ihre halbfertige Datei weg und den Auftrag löschen, dann
    gilt das Buch wieder als offen. Fehlen Einzeldateien (Neustart während des Verschiebens in den Papierkorb), bleibt die
    Teil-Datei liegen und der Auftrag gilt als gescheitert. Ist der Ordner nicht erreichbar: beim nächsten Start."""
    c = db.conn()
    for r in c.execute("SELECT j.id jid, b.* FROM convert_job j LEFT JOIN book b ON b.id=j.book_id WHERE j.state='running'").fetchall():
        try:
            if r["rel_path"]:
                folder = folder_of(dict(r))
                if not folder.is_dir():
                    continue
                parts = list(folder.glob(".abw-teil-*.m4b"))
                if parts and len(sources(folder)) < max(2, r["num_files"] or 0):
                    c.execute("UPDATE convert_job SET state='failed', finished=?, message=? WHERE id=?",
                              (_now(), "Durch Neustart beim Verschieben der Originale unterbrochen, bitte Ordner und Papierkorb prüfen", r["jid"]))
                    continue
                for part in parts:
                    part.unlink()
            c.execute("DELETE FROM convert_job WHERE id=?", (r["jid"],))
        except Exception:  # noqa: BLE001 - der Start darf daran nicht scheitern
            traceback.print_exc()


UNREACHABLE = "Der Buchordner ist nicht erreichbar"
RETRY_UNREACHABLE_H = 24


def pending_sql() -> str:
    # Bücher mit mehreren Dateien, die noch nie versucht wurden. War nur der Ordner nicht erreichbar, nach einem Tag erneut.
    limit = (datetime.fromisoformat(_now()) - timedelta(hours=RETRY_UNREACHABLE_H)).isoformat()
    return ("SELECT b.id FROM book b WHERE b.owned=1 AND b.num_files>1 AND b.rel_path IS NOT NULL"
            " AND b.id NOT IN (SELECT book_id FROM convert_job WHERE NOT (state='skipped'"
            f" AND message LIKE '{UNREACHABLE}%' AND finished < '{limit}'))")


def _cpu_times() -> tuple[int, int]:
    """Summe aller und der untätigen Zeiten (idle + iowait) aus /proc/stat, gilt für den ganzen Rechner."""
    with open("/proc/stat", encoding="ascii") as f:
        fields = [int(v) for v in f.readline().split()[1:]]
    return sum(fields), fields[3] + (fields[4] if len(fields) > 4 else 0)


def cpu_usage(seconds: float = CPU_WINDOW) -> float:
    total_a, idle_a = _cpu_times()
    time.sleep(seconds)
    total_b, idle_b = _cpu_times()
    total = total_b - total_a
    return 100.0 * (total - (idle_b - idle_a)) / total if total > 0 else 0.0


def busy_task() -> str | None:
    from . import tasks  # tasks importiert dieses Modul
    return next((tasks.TASKS[k][0] for k in BUSY_TASKS if tasks._state[k]["running"]), None)


def auto(progress=lambda msg: None) -> str:
    c = db.conn()
    n = c.execute(f"SELECT COUNT(*) FROM ({pending_sql()})").fetchone()[0]
    if db.setting("auto_convert") != "1":
        return f"Automatische Umwandlung ist ausgeschaltet, {n} Bücher warten"
    if not n:
        return "Nichts umzuwandeln"
    if (other := busy_task()):
        return f"«{other}» läuft, Umwandlung wartet ({n} Bücher offen)"
    progress("Misst die Auslastung")
    if (cpu := cpu_usage()) > CPU_LIMIT:
        return f"Rechner ausgelastet ({cpu:.0f} % CPU), Umwandlung wartet ({n} Bücher offen)"
    row = c.execute(pending_sql() + " ORDER BY b.size LIMIT 1").fetchone()
    if not row:
        return "Nichts umzuwandeln"
    title = c.execute("SELECT title FROM book WHERE id=?", (row["id"],)).fetchone()["title"]
    progress(f"Wandelt «{title}» um")
    try:
        res = run_job(row["id"])
        return f"«{title}»: {res['files']} Dateien zu einer M4B ({n - 1} Bücher offen)"
    except ValueError as exc:
        return f"«{title}» übersprungen: {exc}"


TRASH_CACHE_S = 300  # den ganzen Papierkorb zu zählen dauert auf Netzlaufwerken
_trash_cache: tuple[float, tuple, list] | None = None


def _trash_days() -> list[dict]:
    """Dateien und Bytes im Papierkorb je Tag, über alle Papierkörbe."""
    global _trash_cache
    roots = tuple(str(r) for r in libraries.trash_roots())
    if _trash_cache and _trash_cache[1] == roots and time.monotonic() - _trash_cache[0] < TRASH_CACHE_S:
        return _trash_cache[2]
    days: dict[str, dict] = {}
    for root in libraries.trash_roots():
        for day in (p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []:
            if not DAY.fullmatch(day.name):
                continue  # etwa der eigene Papierkorb einer Bibliothek unterhalb von LIBRARY_TRASH
            d = days.setdefault(day.name, {"day": day.name, "files": 0, "bytes": 0})
            for f in day.rglob("*"):
                try:
                    if f.is_file():
                        d["bytes"] += f.stat().st_size
                        d["files"] += 1
                except FileNotFoundError:
                    continue
    out = [days[k] for k in sorted(days)]
    _trash_cache = (time.monotonic(), roots, out)
    return out


def _trash_changed() -> None:
    global _trash_cache
    _trash_cache = None


def overview() -> dict:
    from . import cleanup
    c = db.conn()
    jobs = [dict(r) for r in c.execute(
        "SELECT j.*, b.title, b.lang, e.name series, e.series_id FROM convert_job j JOIN book b ON b.id=j.book_id"
        " LEFT JOIN edition e ON e.id=b.edition_id ORDER BY j.id DESC LIMIT 30")]
    pend = c.execute(f"SELECT COUNT(*) n, COALESCE(SUM(size),0) s FROM book WHERE id IN ({pending_sql()})").fetchone()
    counts = {r["state"]: r["n"] for r in c.execute("SELECT state, COUNT(*) n FROM convert_job GROUP BY state")}
    bin_items = _trash_days()
    return {"pending": pend["n"], "pending_bytes": pend["s"], "counts": counts, "jobs": jobs, "running": dict(progress_now) or None,
            "trash": bin_items, "auto": db.setting("auto_convert") == "1", "keep_days": cleanup.library_keep_days(),
            "max_keep_days": cleanup.MAX_KEEP_DAYS, "auto_purge": db.stored("auto_library_trash_purge") == "1"}


def purge(older_than_days: int = 14) -> dict:
    """Originale endgültig löschen, die länger als die Frist im Papierkorb liegen: auf Knopfdruck oder, wenn eingeschaltet, automatisch."""
    import shutil
    from datetime import timedelta
    limit = (datetime.now() - timedelta(days=older_than_days)).strftime("%Y-%m-%d")
    n, size = 0, 0
    for root in libraries.trash_roots():
        for day in sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []:
            if day.name > limit or not DAY.fullmatch(day.name):
                continue
            files = [f for f in day.rglob("*") if f.is_file()]
            n += len(files)
            size += sum(f.stat().st_size for f in files)
            shutil.rmtree(day)
    _trash_changed()
    return {"removed": n, "bytes": size}
