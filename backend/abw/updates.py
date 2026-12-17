"""Neue ABW-Version: fragt einmal am Tag die Versions-Tags des öffentlichen Repos auf GitHub ab.

Ist ein Tag neuer als die laufende Version, zeigt die Übersicht der Verwaltung einen Hinweis, und die Administratoren
bekommen je neuer Version eine Meldung (Glocke, Push). Eine Version lässt sich überspringen: Dann bleibt der Hinweis weg,
bis eine neuere erscheint. Server-Versionen haben nur Tags («v0.15.39»), keine Releases;
Tags der Android-App («app-v2.21») zählen nicht, die App prüft ihre Updates selbst. Mit dem Schalter `update_check`
fragt ABW GitHub gar nicht mehr.
"""
import json
import re
from datetime import datetime, timezone

import httpx

from . import __version__, db, notifications

REPO = "moritzfrey95-beep/audiobook-wizarrd"
_TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)")


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version)[:3])


def newer(a: str, b: str) -> bool:
    """Ist Version a neuer als b («0.15.10» nach «0.15.9»)?"""
    return bool(a) and _key(a) > _key(b)


def latest() -> str | None:
    """Höchste Server-Version unter den Tags auf GitHub."""
    r = httpx.get(f"https://api.github.com/repos/{REPO}/tags", params={"per_page": 100}, timeout=20,
                  headers={"Accept": "application/vnd.github+json", "User-Agent": f"AudioBook-Wizarrd/{__version__}"})
    r.raise_for_status()
    found = [t["name"][1:] for t in r.json() if _TAG.fullmatch(t.get("name") or "")]
    return max(found, key=_key, default=None)


def _skipped() -> dict[str, str]:
    """Übersprungene Versionen mit Zeitpunkt."""
    try:
        return dict(json.loads(db.setting("update_skipped") or "{}"))
    except ValueError:
        return {}


def skip(version: str, on: bool = True) -> None:
    """Version überspringen oder wieder anzeigen. Ältere als die laufende fallen dabei weg."""
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Ungültige Version")
    done = {v: at for v, at in _skipped().items() if newer(v, __version__)}
    if on:
        done[version] = datetime.now(timezone.utc).isoformat()
    else:
        done.pop(version, None)
    db.set_setting("update_skipped", json.dumps(done))


def _url(version: str) -> str:
    return f"https://github.com/{REPO}/releases/tag/v{version}"


def check(progress=lambda msg: None) -> str:
    if db.setting("update_check") != "1":
        return "Ausgeschaltet"
    progress("frage GitHub")
    version = latest() or ""
    db.set_setting("update_latest", version)
    db.set_setting("update_checked", datetime.now(timezone.utc).isoformat())
    if not newer(version, __version__):
        return f"Aktuell ({__version__})"
    if version in _skipped():
        return f"Version {version} übersprungen"
    admins = tuple(r["id"] for r in db.conn().execute("SELECT id FROM user WHERE role='admin'")) or (1,)
    notifications.emit("update", f"AudioBook Wizarrd {version} ist erschienen",
                       f"Installiert ist {__version__}. Zum Aktualisieren das Image neu ziehen und den Container neu starten.",
                       "/verwaltung", f"update:{version}", users=admins)
    return f"Neue Version {version} (installiert {__version__})"


def status() -> dict:
    """Für die Übersicht: laufende und neueste bekannte Version, dazu die übersprungenen, die noch neuer sind als die laufende."""
    version = db.setting("update_latest")
    on = db.setting("update_check") == "1"
    skipped = sorted(((v, at) for v, at in _skipped().items() if newer(v, __version__)), key=lambda x: _key(x[0]), reverse=True)
    return {"enabled": on, "current": __version__, "latest": version or None, "checked": db.setting("update_checked") or None,
            "available": on and newer(version, __version__) and version not in dict(skipped),
            "url": _url(version) if version else None,
            "skipped": [{"version": v, "at": at, "url": _url(v)} for v, at in skipped]}
