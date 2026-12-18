"""«Was ist neu»: welche Version (Server und App) ein Benutzer zuletzt im Popup gesehen hat. Die Texte selbst stehen in
der Oberfläche (frontend/src/whatsnew.ts), damit sie wie alle Texte übersetzt werden."""
import re

from . import __version__, db

VERSION = re.compile(r"\d{1,3}(\.\d{1,3}){1,2}\Z")
# Installationen von vor dem Popup sehen beim ersten Mal die Neuerungen ab hier
FIRST_SERVER, FIRST_APP = "0.15.35", "2.20"


def _get(key: str) -> str | None:
    row = db.conn().execute("SELECT value FROM setting WHERE key=?", (key,)).fetchone()
    return row["value"] if row else None


def migrate(c) -> None:
    """Einmal: bestehende Installation (mit Büchern) zeigt die Neuerungen ab FIRST_SERVER, eine neue nur ab ihrer Version."""
    if c.execute("SELECT 1 FROM setting WHERE key='mig:news'").fetchone():
        return
    old = c.execute("SELECT 1 FROM book LIMIT 1").fetchone()
    c.execute("INSERT OR IGNORE INTO setting(key, value) VALUES('news:base', ?)", (FIRST_SERVER if old else __version__,))
    c.execute("INSERT INTO setting(key, value) VALUES('mig:news', '1')")


def state(user_id: int) -> dict:
    """Stand für die Oberfläche: laufende Version, App-Version des Benutzers und was er davon schon gesehen hat."""
    row = db.conn().execute("SELECT app_version FROM user WHERE id=?", (user_id,)).fetchone()
    return {"server": __version__, "seen": _get(f"news:{user_id}:server") or _get("news:base") or __version__,
            "app": (row["app_version"] if row else None) or None, "app_seen": _get(f"news:{user_id}:app") or FIRST_APP}


def seen(user_id: int, server: str | None, app: str | None) -> None:
    for kind, v in (("server", server), ("app", app)):
        if v and VERSION.match(v):
            db.conn().execute("INSERT INTO setting(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                              (f"news:{user_id}:{kind}", v))
