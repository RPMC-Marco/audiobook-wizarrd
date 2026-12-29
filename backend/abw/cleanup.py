"""Aufräumen der Download-Reste. Verschiebt in einen Papierkorb; endgültig gelöscht wird auf Knopfdruck oder, wenn eingeschaltet,
automatisch nach der eingestellten Frist."""
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, db, plugins, torrent, usenet

TRASH = ".abw-papierkorb"
FINISHED = {"done": "Abgelegt und im Bestand", "failed": "Download defekt", "rejected": "Verworfen oder durchgefallen",
            "split": "Sammelband, in Einzelbände aufgeteilt"}
ACTIVE = ("queued", "downloading", "arrived", "verified", "review", "imported")
MAX_KEEP_DAYS = 30


def keep_days() -> int:
    """Wie viele Tage ein Ordner im Papierkorb bleibt, bevor «Ältere löschen» oder das automatische Leeren ihn erfasst."""
    try:
        return min(MAX_KEEP_DAYS, max(0, int(db.stored("trash_keep_days"))))
    except ValueError:
        return int(db.DEFAULTS["trash_keep_days"])


def library_keep_days() -> int:
    """Dasselbe für den Papierkorb der Bibliothek (Originale umgewandelter und ersetzter Bücher). Mindestens ein Tag, damit
    das automatische Leeren nie einen Ordner erfasst, in den gerade verschoben wird."""
    try:
        return min(MAX_KEEP_DAYS, max(1, int(db.stored("library_trash_keep_days"))))
    except ValueError:
        return int(db.DEFAULTS["library_trash_keep_days"])


def roots() -> list[Path]:
    return [config.USENET_COMPLETE_ROOT, config.TORRENT_COMPLETE_ROOT, config.MANUAL_STAGING_ROOT] + [s.root for s in plugins.sources()]


def _root_name(root: Path) -> str:
    if root == config.TORRENT_COMPLETE_ROOT:
        return "Torrent"
    if root == config.USENET_COMPLETE_ROOT:
        return "Usenet"
    if root == config.MANUAL_STAGING_ROOT:
        return "Handimport"
    return " / ".join(s.name for s in plugins.sources() if s.root == root) or root.name


def _size(path: Path) -> tuple[int, int]:
    size, count = 0, 0
    for p in path.rglob("*"):
        try:
            if p.is_file():
                size += p.stat().st_size
                count += 1
        except FileNotFoundError:  # während des Zählens verschoben oder gelöscht
            continue
    return size, count


def candidates() -> list[dict]:
    """Ordner abw-*, deren Download abgeschlossen ist oder zu denen es keinen Download mehr gibt."""
    c = db.conn()
    out = []
    folders = [(root, p) for root in roots() if root.is_dir() for p in root.iterdir() if p.is_dir() and p.name.startswith("abw-")]
    for root, folder in sorted(folders, key=lambda x: x[1].name):
        d = c.execute("SELECT d.state, d.release_title, d.updated, b.title FROM download d LEFT JOIN book b ON b.id=d.book_id WHERE d.marker=?",
                      (folder.name,)).fetchone() or c.execute(
            "SELECT j.state, j.release_title, j.updated, b.title FROM ebook_job j LEFT JOIN book b ON b.id=j.book_id WHERE j.marker=?",
            (folder.name,)).fetchone()
        if d and d["state"] in ACTIVE:
            continue  # wird noch gebraucht
        if root == config.TORRENT_COMPLETE_ROOT and torrent.seeding(folder.name):
            continue  # verteilt noch weiter: Aufräumen übernimmt das Download-Programm
        size, files = _size(folder)
        out.append({"marker": folder.name, "bytes": size, "files": files, "root": str(root),
                    "source": _root_name(root),
                    "title": (d["title"] or d["release_title"]) if d else folder.name,
                    "reason": FINISHED.get(d["state"], d["state"]) if d else "Kein Download mehr dazu bekannt",
                    "finished": d["updated"] if d else None})
    return out


def run(markers: list[str] | None = None, min_age_hours: float = 0) -> dict:
    """Verschiebt die Ordner in den Papierkorb (gleiche Platte, darum sofort). Prüft jeden Ordner direkt vorher neu."""
    limit = (datetime.now(timezone.utc) - timedelta(hours=min_age_hours)).isoformat()
    moved, size = 0, 0
    for cand in candidates():
        root = Path(cand["root"])
        day = root / TRASH / datetime.now().strftime("%Y-%m-%d")
        if markers is not None and cand["marker"] not in markers:
            continue
        if min_age_hours and (cand["finished"] or "") > limit:
            continue
        day.mkdir(parents=True, exist_ok=True)
        target = day / cand["marker"]
        if target.exists():
            continue
        if root == config.TORRENT_COMPLETE_ROOT and torrent.configured():
            try:
                torrent.forget(cand["marker"])  # erst aus qBittorrent austragen, sonst vermisst es die Dateien
            except Exception:
                continue
        (root / cand["marker"]).rename(target)
        moved += 1
        size += cand["bytes"]
    return {"moved": moved, "bytes": size}


def _bases() -> list[tuple[Path, bool]]:
    """Papierkörbe: die der Download-Ziele (nur Ordner abw-*) und der des Eingangs (Originale nach dem Handimport)."""
    from . import manual
    out = [(r / TRASH, False) for r in roots()]
    if (entry := manual.entry_root()) is not None:
        out.append((entry / TRASH, True))
    return out


def trash() -> list[dict]:
    out = []
    for base, entry in _bases():
        for day in sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else []:
            for folder in sorted(p for p in day.iterdir() if p.is_dir()):
                size, files = _size(folder)
                out.append({"day": day.name, "marker": folder.name, "bytes": size, "files": files, "base": str(base), "entry": entry})
    return out


def purge(older_than_days: int) -> dict:
    """Endgültig löschen, was länger als die Frist im Papierkorb liegt. Nur Ordner abw-* im Papierkorb."""
    limit = (datetime.now() - timedelta(days=older_than_days)).strftime("%Y-%m-%d")
    removed, size = 0, 0
    for item in trash():
        if item["day"] > limit or not (item["marker"].startswith("abw-") or item["entry"]):
            continue
        shutil.rmtree(Path(item["base"]) / item["day"] / item["marker"])
        removed += 1
        size += item["bytes"]
    for base, _ in _bases():
        for day in list(base.iterdir()) if base.is_dir() else []:
            if day.is_dir() and not any(day.iterdir()):
                day.rmdir()
    return {"removed": removed, "bytes": size}


def finished_usenet_ids() -> set[str]:
    """Aufträge von ABW in SABnzbd/NZBGet, deren Download abgeschlossen ist (abgelegt, defekt, verworfen)."""
    c = db.conn()
    q = ",".join("?" * len(FINISHED))
    ids = {r[0] for r in c.execute(f"SELECT client_id FROM download WHERE source='usenet' AND client_id IS NOT NULL AND state IN ({q})", tuple(FINISHED))}
    ids |= {r[0] for r in c.execute(f"SELECT client_id FROM ebook_job WHERE COALESCE(source, 'usenet')='usenet' AND client_id IS NOT NULL"
                                    f" AND state IN ({q})", tuple(FINISHED))}
    return {str(i) for i in ids if i}


def clear_sab_history() -> int:
    return usenet.clear_history(finished_usenet_ids())


def auto(progress=lambda msg: None) -> str:
    try:  # Etiketten in qBittorrent räumt ABW immer auf, auch bei ausgeschaltetem Schalter: sie gehören nur ABW
        tags = torrent.prune_tags()
    except Exception:  # noqa: BLE001
        tags = 0
    if db.setting("auto_cleanup") != "1":
        n = len(candidates())
        msg = f"Automatisches Aufräumen ist ausgeschaltet, {n} Ordner warten" if n else "Nichts aufzuräumen"
    else:
        r = run(min_age_hours=24)
        msg = f"{r['moved']} Ordner in den Papierkorb verschoben ({round(r['bytes'] / 1e6)} MB)" if r["moved"] else "Nichts aufzuräumen"
    parts = [msg]
    if db.setting("auto_trash_purge") == "1":
        p = purge(keep_days())
        if p["removed"]:
            parts.append(f"{p['removed']} Ordner aus dem Papierkorb endgültig gelöscht ({round(p['bytes'] / 1e6)} MB)")
    if db.setting("auto_library_trash_purge") == "1":
        from . import convert
        try:
            p = convert.purge(library_keep_days())
            if p["removed"]:
                parts.append(f"{p['removed']} Originaldateien der Bibliothek endgültig gelöscht ({round(p['bytes'] / 1e6)} MB)")
        except OSError as exc:
            parts.append(f"Papierkorb der Bibliothek nicht geleert: {exc}"[:200])
    if db.setting("auto_sab_history") == "1" and usenet.sab_configured():
        try:
            if n := clear_sab_history():
                parts.append(f"{n} abgeschlossene Aufträge aus dem Verlauf des Usenet-Programms entfernt")
        except Exception as exc:  # noqa: BLE001
            parts.append(f"Verlauf des Usenet-Programms nicht geleert: {exc}"[:200])
    if tags:
        parts.append(f"{tags} unbenutzte Etiketten in qBittorrent gelöscht")
    return "; ".join(parts)
