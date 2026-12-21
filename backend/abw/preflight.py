"""Sicherheitsprüfung von Downloads: Dateiliste auf ausführbare Dateien, Archive in Torrents, wenig Audio und eine
Grösse, die nicht zur Laufzeit passt.

Geprüft wird zweimal: vor dem Start mit der Dateiliste aus der Torrent-Datei oder der NZB (Magnet-Links und
verschleierte NZB-Namen liefern dort keine Liste) und nach der Ankunft mit den Dateien im Download-Ordner. Ein Virenscan
ist das nicht; es fängt nur die bekannten Tarnungen ab.

Betriebsart (Einstellung `preflight_mode`): «log» (Standard) schreibt nur ins Protokoll `preflight_log` und greift nicht
ein, damit sich vor dem Scharfschalten zeigt, ob gute Releases hängen blieben. «enforce» startet gesperrte Treffer nicht
(sie gelten als tot) und schickt gemeldete nach der Ankunft unter «Prüfen».
"""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import db

EXEC = {".exe", ".scr", ".bat", ".cmd", ".com", ".msi", ".lnk", ".js", ".jse", ".vbs", ".vbe", ".ps1", ".apk", ".jar", ".dll",
        ".pif", ".hta", ".wsf", ".reg", ".sh", ".app", ".dmg", ".deb", ".appimage"}
ARCHIVE = {".rar", ".zip", ".7z", ".iso", ".img", ".tar", ".gz", ".bz2", ".xz"}
ARCHIVE_PART = re.compile(r"\.(r\d{2}|\d{3}|part\d+\.rar)$", re.I)
SIDE = {".par2", ".sfv", ".nfo", ".txt", ".nzb", ".md5", ".sha1", ".url", ".cue", ".opf", ".json", ".log", ".m3u", ".jpg", ".jpeg", ".png", ".srr"}
AUDIO = {".mp3", ".m4b", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma", ".wav", ".mp4", ".aax", ".aaxc"}
# Hörbücher haben selten weniger als 24 kbit/s; darunter passt die Grösse nicht zur Laufzeit (Fake oder nur ein Teil)
MIN_KBPS = 16
KEEP_DAYS = 120


def mode() -> str:
    return "enforce" if db.stored("preflight_mode") == "enforce" else "log"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------- Dateilisten ----------

def _bdecode(data: bytes, i: int = 0):
    c = data[i:i + 1]
    if c == b"i":
        end = data.index(b"e", i)
        return int(data[i + 1:end]), end + 1
    if c == b"l":
        i, out = i + 1, []
        while data[i:i + 1] != b"e":
            v, i = _bdecode(data, i)
            out.append(v)
        return out, i + 1
    if c == b"d":
        i, out = i + 1, {}
        while data[i:i + 1] != b"e":
            k, i = _bdecode(data, i)
            out[k], i = _bdecode(data, i)
        return out, i + 1
    colon = data.index(b":", i)
    n = int(data[i:colon])
    return data[colon + 1:colon + 1 + n], colon + 1 + n


def torrent_files(data: bytes) -> list[tuple[str, int]] | None:
    """Dateien (Pfad, Grösse) aus einer Torrent-Datei; None, wenn sie sich nicht lesen lässt."""
    try:
        meta, _ = _bdecode(data)
        info = meta[b"info"]
        name = info.get(b"name", b"").decode("utf-8", "replace")
        if b"files" not in info:
            return [(name, int(info.get(b"length", 0)))]
        return [("/".join(p.decode("utf-8", "replace") for p in f.get(b"path.utf-8", f.get(b"path", []))), int(f.get(b"length", 0)))
                for f in info[b"files"]]
    except (ValueError, IndexError, KeyError, TypeError, AttributeError):
        return None


_SUBJECT = re.compile(r'"([^"/\\]+\.[A-Za-z0-9]{1,10})"')
_FILE = re.compile(rb"<file\b[^>]*\bsubject=\"([^\"]*)\"[^>]*>(.*?)</file>", re.S)
_SEG = re.compile(rb"<segment\b[^>]*\bbytes=\"(\d+)\"")


def nzb_files(data: bytes) -> list[tuple[str, int]] | None:
    """Dateien aus einer NZB: Name aus dem Betreff in Anführungszeichen, Grösse aus den Segmenten. None, wenn kein
    Betreff einen erkennbaren Namen trägt (verschleierte Uploads)."""
    out = []
    for subject, body in _FILE.findall(data):
        s = subject.decode("utf-8", "replace").replace("&quot;", '"')
        m = _SUBJECT.search(s)
        if m:
            out.append((m.group(1), sum(int(x) for x in _SEG.findall(body))))
    return out or None


def folder_files(folder: Path) -> list[tuple[str, int]]:
    if not folder.is_dir():
        return []
    return [(str(p.relative_to(folder)), p.stat().st_size) for p in folder.rglob("*") if p.is_file()]


# ---------- Regeln ----------

def _ext(name: str) -> str:
    return Path(name.lower().rstrip(". ")).suffix


def inspect(files: list[tuple[str, int]] | None, runtime_min: int | None, kind: str) -> dict:
    """kind: torrent, usenet (vor dem Start) oder folder (nach der Ankunft). Liefert {verdict: ok|warn|block|unknown, findings}."""
    if not files:
        return {"verdict": "unknown", "findings": []}
    findings: list[dict] = []
    execs = [n for n, _ in files if _ext(n) in EXEC]
    if execs:
        findings.append({"level": "block", "text": f"Ausführbare Datei im Download: {', '.join(Path(x).name for x in execs[:3])}"})
    # Archive gehören in NZBs dazu und werden vor der Ankunftsprüfung entpackt; in Hörbuch-Torrents sind sie selten
    if kind == "torrent":
        arch = [n for n, _ in files if _ext(n) in ARCHIVE or ARCHIVE_PART.search(n)]
        if arch:
            findings.append({"level": "warn", "text": f"Archiv im Torrent: {', '.join(Path(x).name for x in arch[:3])}"})
    # Beiwerk zählt nicht: Prüfsummen, Archivreste nach dem Entpacken, Texte, kleine Bilder
    files = [(n, s) for n, s in files if not (_ext(n) in SIDE or ARCHIVE_PART.search(n) or (kind == "folder" and _ext(n) in ARCHIVE))]
    total = sum(s for _, s in files)
    audio = sum(s for n, s in files if _ext(n) in AUDIO)
    named = kind != "usenet" or any(_ext(n) in AUDIO for n, _ in files)
    if named and kind != "usenet" and total > 0 and audio / total < 0.5 and not any(_ext(n) in ARCHIVE for n, _ in files):
        findings.append({"level": "warn", "text": f"Nur {round(100 * audio / total)} % des Downloads sind Audiodateien"})
    size = audio if kind != "usenet" and audio else total
    if runtime_min and runtime_min >= 30 and size > 0:
        kbps = size * 8 / 1000 / (runtime_min * 60)
        if kbps < MIN_KBPS:
            findings.append({"level": "warn", "text": f"{round(size / 1e6)} MB sind für {runtime_min // 60} h {runtime_min % 60:02d} min zu wenig "
                                                      f"({kbps:.0f} kbit/s), vermutlich nur ein Teil oder kein Hörbuch"})
    verdict = "block" if any(f["level"] == "block" for f in findings) else "warn" if findings else "ok"
    return {"verdict": verdict, "findings": findings}


# ---------- Protokoll ----------

def record(stage: str, book_id: int, source: str, release: dict | str, result: dict, marker: str | None = None) -> None:
    title = release if isinstance(release, str) else release.get("title") or ""
    guid = None if isinstance(release, str) else release.get("guid")
    c = db.conn()
    c.execute("INSERT INTO preflight_log(at, stage, book_id, source, release_title, guid, marker, verdict, findings, mode)"
              " VALUES(?,?,?,?,?,?,?,?,?,?)",
              (_now(), stage, book_id, source, title[:300], guid, marker, result["verdict"], json.dumps(result["findings"], ensure_ascii=False), mode()))
    c.execute("DELETE FROM preflight_log WHERE at < ?", ((datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat(),))


def overview(limit: int = 50) -> dict:
    """Für die Verwaltung: Zähler und die letzten Funde (ohne «ok»), mit dem Ausgang des Downloads zum Abgleich."""
    c = db.conn()
    counts = {r["verdict"]: r["n"] for r in c.execute(
        "SELECT verdict, COUNT(*) n FROM preflight_log WHERE at >= ? GROUP BY verdict", ((datetime.now(timezone.utc) - timedelta(days=30)).isoformat(),))}
    rows = c.execute(
        "SELECT p.*, b.title book_title, d.state download_state, d.error download_error FROM preflight_log p"
        " LEFT JOIN book b ON b.id=p.book_id LEFT JOIN download d ON d.marker=p.marker"
        " WHERE p.verdict IN ('warn','block') ORDER BY p.at DESC LIMIT ?", (limit,)).fetchall()
    return {"mode": mode(), "counts": counts,
            "items": [{**dict(r), "findings": json.loads(r["findings"] or "[]")} for r in rows]}


# ---------- Anschluss an Start und Ankunft ----------

class Blocked(ValueError):
    """Gesperrt durch die Sicherheitsprüfung (nur in der Betriebsart «enforce»)."""


def before_start(book: dict, release: dict, source: str, marker: str, files: list[tuple[str, int]] | None) -> None:
    res = inspect(files, book.get("runtime_min"), source)
    if res["verdict"] == "unknown":
        return
    record("start", book["id"], source, release, res, marker)
    if res["verdict"] == "block" and mode() == "enforce":
        raise Blocked("Sicherheitsprüfung: " + "; ".join(f["text"] for f in res["findings"] if f["level"] == "block"))


_expected: dict[str, tuple[dict, dict]] = {}


def expect(marker: str, book: dict, release: dict) -> None:
    """Der Start eines Torrents meldet die Prüfung an; torrent.submit ruft on_fetch, sobald die Torrent-Datei geholt ist."""
    _expected[marker] = (book, release)


def on_fetch(marker: str, item: dict) -> None:
    hit = _expected.pop(marker, None)
    if hit:
        before_start(hit[0], hit[1], "torrent", marker, torrent_files(item["file"]) if "file" in item else None)


def after_arrival(download: dict, book: dict, folder: Path) -> list[dict]:
    """Prüfpunkt für die Ankunftsprüfung; in der Betriebsart «log» nur Protokoll, keine Prüfpunkte."""
    res = inspect(folder_files(folder), book.get("runtime_min"), "folder")
    if res["verdict"] in ("unknown", "ok"):
        if res["verdict"] == "ok":
            record("arrival", book["id"], download.get("source") or "", download.get("release_title") or "", res, download.get("marker"))
        return []
    record("arrival", book["id"], download.get("source") or "", download.get("release_title") or "", res, download.get("marker"))
    if mode() != "enforce":
        return []
    status = "fail" if res["verdict"] == "block" else "warn"
    return [{"name": "Sicherheit", "status": status, "text": "; ".join(f["text"] for f in res["findings"])}]
