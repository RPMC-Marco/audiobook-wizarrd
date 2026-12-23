"""Anmeldung und Benutzer. Solange kein Benutzer angelegt ist, bleibt ABW offen (Heimnetz, Tailscale) und jeder Besucher
handelt als Administrator. Es gibt zwei Rollen: «admin» darf alles, «user» darf ansehen, hinzufügen, die automatische
Suche für Bücher und Serien anstossen und sein Goodreads-Regal verknüpfen.
Gespeichert wird nur ein scrypt-Hash des Passworts und von jeder Sitzung nur der Hash des Sitzungsschlüssels.
Ein Benutzer kann mit einem Konto in Audiobookshelf verknüpft sein. Dann gelten dessen Benutzername und Passwort auch hier:
ABW fragt bei der Anmeldung Audiobookshelf und speichert das Passwort nicht. Ein eigenes ABW-Passwort gilt daneben weiter."""
import hashlib
import hmac
import os
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import abs as abs_mod
from . import db, libraries

COOKIE = "abw_session"
SESSION_DAYS = 30
MIN_LENGTH = 10
WINDOW = 15 * 60  # Sekunden
MAX_PER_IP, MAX_TOTAL = 5, 30  # Fehlversuche je Fenster
ROLES = ("admin", "user")
OPEN_USER = {"id": 1, "name": None, "role": "admin"}  # ohne Anmeldung: alles gehört Benutzer 1
_fails: list[tuple[float, str]] = []
_lock = threading.Lock()
_DUMMY = "00" * 16 + "$" + "0" * 64


def enabled() -> bool:
    return bool(db.conn().execute("SELECT 1 FROM user LIMIT 1").fetchone())


def _scrypt(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1, dklen=32).hex()


def _hash(password: str) -> str:
    if len(password) < MIN_LENGTH:
        raise ValueError(f"Das Passwort braucht mindestens {MIN_LENGTH} Zeichen")
    salt = secrets.token_bytes(16)
    return salt.hex() + "$" + _scrypt(password, salt)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _public(row) -> dict:
    return {"id": row["id"], "name": row["name"], "role": row["role"]}


def find(name: str):
    """Benutzer zum eingegebenen Namen: ABW-Name, sonst der Benutzername des verknüpften Audiobookshelf-Kontos."""
    c = db.conn()
    name = (name or "").strip()
    return (c.execute("SELECT * FROM user WHERE name=?", (name,)).fetchone()
            or c.execute("SELECT * FROM user WHERE abs_user_id IS NOT NULL AND abs_name=? COLLATE NOCASE", (name,)).fetchone())


def get(user_id: int):
    return db.conn().execute("SELECT * FROM user WHERE id=?", (user_id,)).fetchone()


def linked_account(user: dict | None) -> tuple[str | None, str | None]:
    """Audiobookshelf id and display name for this caller.

    An explicit empty ``abs_user_id`` stays unlinked. API keys only carry id, name and role, so a missing key is
    read from the user row. ``abs_active`` 0 is treated as unlinked.
    """
    if not user:
        return None, None
    if "abs_user_id" in user:
        if not user.get("abs_user_id"):
            return None, None
        return user.get("abs_user_id"), user.get("abs_name")
    uid = user.get("id")
    if not uid:
        return None, None
    row = db.conn().execute("SELECT abs_user_id, abs_name, abs_active FROM user WHERE id=?", (uid,)).fetchone()
    if not row or not row["abs_user_id"] or row["abs_active"] == 0:
        return None, None
    return row["abs_user_id"], row["abs_name"]


def users() -> list[dict]:
    return [{**_public(r), "created": r["created"], "goodreads": bool(r["goodreads_user"]), "has_password": "$" in r["hash"],
             "abs_user_id": r["abs_user_id"], "abs_name": r["abs_name"] if r["abs_user_id"] else None,
             "abs_active": bool(r["abs_user_id"]) and r["abs_active"] != 0,
             "app_version": r["app_version"], "app_seen": r["app_seen"], "app_old": bool(r["app_old"]) and not r["app_version"]}
            for r in db.conn().execute("SELECT *, EXISTS(SELECT 1 FROM push_sub p WHERE p.user_id=user.id AND p.agent LIKE 'ABW-App%')"
                                       " AS app_old FROM user ORDER BY role, name")]


def password_ok(name: str, password: str, keep_session: bool = False):
    """Liefert den Benutzer, wenn Name und Passwort stimmen, sonst None. Rechnet immer (gleiche Antwortzeit).
    Stimmt das ABW-Passwort nicht (oder gibt es keins) und ist der Benutzer mit Audiobookshelf verknüpft, entscheidet
    Audiobookshelf. Ist es nicht erreichbar, kommt ConnectionError."""
    row = find(name)
    stored = row["hash"] if row and "$" in row["hash"] else _DUMMY
    salt, want = stored.split("$", 1)
    good = hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)), want)
    if good and row:
        if keep_session and linked(row):
            _open_abs_session(row, password)
        return row
    if row and row["abs_user_id"] and row["abs_active"] != 0 and password:
        if keep_session:
            from . import listened
            keep = lambda refresh: listened.remember(row["id"], refresh)
            return row if abs_mod.login_ok(row["abs_name"] or row["name"], password, row["abs_user_id"], keep=keep) else None
        return row if abs_mod.login_ok(row["abs_name"] or row["name"], password, row["abs_user_id"]) else None
    return None


def linked(row) -> bool:
    """Mit einem aktiven Konto in Audiobookshelf verknüpft: dann gilt dessen Passwort."""
    return bool(row["abs_user_id"]) and row["abs_active"] != 0


def _open_abs_session(row, password: str) -> None:
    """Anmeldung mit dem älteren ABW-Passwort eines verknüpften Kontos: Ist es dasselbe wie in Audiobookshelf, bekommt ABW
    auch dort eine Sitzung (für Player und Hörstand). Fehlt sie danach, meldet der Player das wie bisher."""
    from . import listened
    if listened.has_session(row["id"]) or listened.uses_key(row):
        return
    try:
        abs_mod.login_ok(row["abs_name"] or row["name"], password, row["abs_user_id"], keep=lambda refresh: listened.remember(row["id"], refresh))
    except ConnectionError:
        pass


def has_password(user_id: int) -> bool:
    row = get(user_id)
    return bool(row) and "$" in row["hash"]


def link_abs(user_id: int, abs_user: dict | None) -> None:
    """Benutzer mit einem Audiobookshelf-Konto verknüpfen (oder mit None trennen)."""
    c = db.conn()
    row = get(user_id)
    if not row:
        raise LookupError("Benutzer nicht gefunden")
    if abs_user is None:
        if "$" not in row["hash"]:
            raise ValueError(f"«{row['name']}» hat kein eigenes ABW-Passwort. Setze zuerst eines, sonst kann er sich nicht mehr anmelden.")
        c.execute("UPDATE user SET abs_user_id=NULL, abs_name=NULL, abs_active=NULL, abs_libs=NULL WHERE id=?", (user_id,))
    else:
        other = c.execute("SELECT name FROM user WHERE abs_user_id=? AND id<>?", (abs_user["id"], user_id)).fetchone()
        if other:
            raise ValueError(f"Dieses Audiobookshelf-Konto ist schon mit «{other['name']}» verknüpft")
        clash = c.execute("SELECT name FROM user WHERE name=? AND id<>?", (abs_user["username"], user_id)).fetchone()
        if clash:
            raise ValueError(f"Der Name «{abs_user['username']}» gehört in ABW schon einem anderen Benutzer")
        c.execute("UPDATE user SET abs_user_id=?, abs_name=?, abs_active=?, abs_libs=? WHERE id=?",
                  (abs_user["id"], abs_user["username"], 1 if abs_user.get("isActive", True) else 0, libraries.of_abs_user(abs_user), user_id))
    c.execute("DELETE FROM user_progress WHERE user_id=?", (user_id,))
    if abs_user is None or abs_user["id"] != row["abs_user_id"]:
        _forget(user_id)


def _forget(user_id: int) -> None:
    from . import listened
    listened.forget(user_id)
    db.conn().execute("DELETE FROM mark_undo WHERE user_id=?", (user_id,))


# Nummern gelöschter Benutzer werden nie neu vergeben: Was noch an der alten Nummer hängt (Schlüssel, Push, Freigaben),
# darf nie einem neuen Konto zufallen.
ID_FLOOR = "user_id_max"


def _new_id() -> int:
    c = db.conn()
    floor = c.execute("SELECT value FROM setting WHERE key=?", (ID_FLOOR,)).fetchone()
    return max(c.execute("SELECT COALESCE(MAX(id), 1) FROM user").fetchone()[0], int(floor["value"]) if floor else 0) + 1


def import_abs(abs_user: dict) -> tuple[int, bool]:
    """Audiobookshelf-Konto übernehmen: gleicher Benutzername, Passwort bleibt bei Audiobookshelf. Gibt es in ABW schon
    einen unverknüpften Benutzer mit diesem Namen, wird er verknüpft. Liefert (Benutzer, neu angelegt)."""
    if not enabled():
        raise ValueError("Lege zuerst dein eigenes Passwort fest; damit wirst du Administrator.")
    c = db.conn()
    row = c.execute("SELECT id FROM user WHERE abs_user_id=?", (abs_user["id"],)).fetchone()
    if row:
        return row["id"], False
    name = (abs_user.get("username") or "").strip()
    if not name:
        raise ValueError("Das Konto hat keinen Benutzernamen")
    row = c.execute("SELECT * FROM user WHERE name=?", (name,)).fetchone()
    if row and row["abs_user_id"]:
        raise ValueError(f"Der Name «{name}» ist in ABW schon mit einem anderen Audiobookshelf-Konto verknüpft")
    if row:
        link_abs(row["id"], abs_user)
        return row["id"], False
    uid = c.execute("INSERT INTO user(id, name, hash, role, created, abs_user_id, abs_name, abs_active, abs_libs) VALUES(?,?,?,?,?,?,?,?,?)",
                    (_new_id(), name, "", "user", datetime.now(timezone.utc).isoformat(), abs_user["id"], name,
                     1 if abs_user.get("isActive", True) else 0, libraries.of_abs_user(abs_user))).lastrowid
    return uid, True


def create(name: str, password: str, role: str = "user") -> int:
    name = (name or "").strip()
    if not name:
        raise ValueError("Der Benutzername fehlt")
    if role not in ROLES:
        raise ValueError("Unbekannte Rolle")
    if find(name):
        raise ValueError("Diesen Benutzernamen gibt es schon")
    c = db.conn()
    first = not enabled()
    # Der erste Benutzer wird Administrator Nummer 1 und übernimmt, was bisher ohne Anmeldung eingerichtet war
    return c.execute("INSERT INTO user(id, name, hash, role, goodreads_user, goodreads_shelf, created) VALUES(?,?,?,?,?,?,?)",
                     (1 if first else _new_id(), name, _hash(password), "admin" if first else role,
                      db.setting("goodreads_user") if first else "", (db.setting("goodreads_shelf") if first else "") or "to-read",
                      datetime.now(timezone.utc).isoformat())).lastrowid


def set_password(user_id: int, password: str, name: str | None = None, keep_token: str | None = None, local: bool = False) -> None:
    """Neues Passwort (und auf Wunsch neuer Name). Alle Sitzungen des Benutzers enden, ausser der genannten.
    Bei einem mit Audiobookshelf verknüpften Konto gilt nur ein Passwort: Es wird dort gesetzt, ein eigenes ABW-Passwort
    entfällt. local=True (Notfall über abw-admin, auch ohne Audiobookshelf) setzt es nur in ABW."""
    c = db.conn()
    row = get(user_id)
    if not row:
        raise LookupError("Benutzer nicht gefunden")
    name = (name or "").strip() or row["name"]
    other = find(name)
    if other and other["id"] != user_id:
        raise ValueError("Diesen Benutzernamen gibt es schon")
    if linked(row) and not local:
        if len(password) < MIN_LENGTH:
            raise ValueError(f"Das Passwort braucht mindestens {MIN_LENGTH} Zeichen")
        abs_mod.set_password(row["abs_user_id"], password)
        c.execute("UPDATE user SET name=?, hash='' WHERE id=?", (name, user_id))
        from . import listened
        listened.forget(user_id)  # die alte Sitzung gehört zum alten Passwort
        _open_abs_session(get(user_id), password)
    else:
        c.execute("UPDATE user SET name=?, hash=? WHERE id=?", (name, _hash(password), user_id))
    c.execute("DELETE FROM session WHERE user_id=? AND token_hash<>?", (user_id, _digest(keep_token) if keep_token else ""))


def admin_from_env() -> str | None:
    """Erster Administrator ohne Browser (Server ohne Bildschirm, nur über Reverse Proxy erreichbar): ABW_ADMIN_USER mit
    ABW_ADMIN_PASSWORD oder ABW_ADMIN_PASSWORD_FILE. Wirkt nur, solange es noch keinen Benutzer gibt, und überschreibt nie."""
    name = os.environ.get("ABW_ADMIN_USER", "").strip()
    if not name or enabled():
        return None
    path = os.environ.get("ABW_ADMIN_PASSWORD_FILE", "")
    password = Path(path).read_text().strip() if path and Path(path).is_file() else os.environ.get("ABW_ADMIN_PASSWORD", "")
    if not password:
        raise ValueError("ABW_ADMIN_USER is set, but ABW_ADMIN_PASSWORD or ABW_ADMIN_PASSWORD_FILE is missing")
    create(name, password, "admin")
    return name


def admins() -> int:
    return db.conn().execute("SELECT COUNT(*) FROM user WHERE role='admin'").fetchone()[0]


def set_role(user_id: int, role: str) -> None:
    row = get(user_id)
    if not row:
        raise LookupError("Benutzer nicht gefunden")
    if role not in ROLES:
        raise ValueError("Unbekannte Rolle")
    if row["role"] == "admin" and role != "admin" and admins() <= 1:
        raise ValueError("Es muss mindestens ein Administrator bleiben")
    db.conn().execute("UPDATE user SET role=? WHERE id=?", (role, user_id))


def delete(user_id: int) -> None:
    row = get(user_id)
    if not row:
        raise LookupError("Benutzer nicht gefunden")
    if row["role"] == "admin" and admins() <= 1:
        raise ValueError("Der letzte Administrator lässt sich nicht löschen")
    _forget(user_id)
    c = db.conn()
    c.execute("DELETE FROM push_inbox WHERE endpoint IN (SELECT endpoint FROM push_sub WHERE user_id=?)", (user_id,))
    for table in ("session", "user_token", "push_sub", "notify_pref", "player_share", "follow", "follow_mute", "notification", "user_progress",
                  "auto_follow", "rating", "narrator_rating", "narrator_ask", "toread", "playlist_item", "playlist", "playlist_abs", "playlist_note", "playlist_heard", "playlist_dismiss", "toread_skip", "toread_pending", "toread_dismiss", "toread_pick_dismiss"):
        c.execute(f"DELETE FROM {table} WHERE user_id=?", (user_id,))
    c.execute("DELETE FROM wishlist_item WHERE source=?", (f"gr{user_id}",))
    c.execute("DELETE FROM toread_rec WHERE from_user=? OR to_user=?", (user_id, user_id))
    c.execute("DELETE FROM rec_allow WHERE from_user=? OR to_user=?", (user_id, user_id))
    c.execute("DELETE FROM user WHERE id=?", (user_id,))
    c.execute("INSERT INTO setting(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=MAX(CAST(value AS INTEGER), excluded.value)",
              (ID_FLOOR, user_id))


def disable() -> None:
    """Anmeldung abschalten: nur möglich, solange der Administrator der einzige Benutzer ist."""
    c = db.conn()
    if c.execute("SELECT COUNT(*) FROM user").fetchone()[0] > 1:
        raise ValueError("Lösche zuerst die anderen Benutzer")
    c.execute("DELETE FROM user")
    c.execute("DELETE FROM session")
    c.execute("DELETE FROM user_progress WHERE user_id<>1")


def blocked(ip: str) -> bool:
    now = time.time()
    with _lock:
        _fails[:] = [f for f in _fails if now - f[0] < WINDOW]
        return len(_fails) >= MAX_TOTAL or sum(1 for f in _fails if f[1] == ip) >= MAX_PER_IP


def fail(ip: str) -> None:
    with _lock:
        _fails.append((time.time(), ip))


def open_session(user_id: int, agent: str = "") -> str:
    token = secrets.token_urlsafe(32)
    c = db.conn()
    c.execute("DELETE FROM session WHERE expires < ?", (time.time(),))
    c.execute("INSERT INTO session(token_hash, created, expires, agent, user_id) VALUES(?,?,?,?,?)",
              (_digest(token), time.time(), time.time() + SESSION_DAYS * 86400, agent[:200], user_id))
    return token


def login(name: str, password: str, ip: str, agent: str = "") -> str:
    """Prüft die Anmeldung und liefert den Sitzungsschlüssel. PermissionError bei Sperre, ValueError bei falschen Angaben."""
    if blocked(ip):
        raise PermissionError("Zu viele Fehlversuche. Bitte in 15 Minuten erneut versuchen.")
    row = password_ok(name, password, keep_session=True)
    if not row:
        fail(ip)
        raise ValueError("Benutzername oder Passwort stimmt nicht")
    return open_session(row["id"], agent)


APP_CODE_SECONDS = 600  # so lange gilt der Code für «In der App anmelden»


def app_code(user_id: int) -> str:
    """Einmal-Code, mit dem sich die Android-App als dieser Benutzer anmeldet (Knopf auf der Anleitungsseite)."""
    code = secrets.token_urlsafe(24)
    c = db.conn()
    c.execute("DELETE FROM user_token WHERE kind='applogin' AND created < ?", (_stamp(-APP_CODE_SECONDS),))
    c.execute("INSERT INTO user_token(user_id, kind, token_hash, created) VALUES(?,?,?,?)", (user_id, "applogin", _digest(code), _stamp()))
    return code


def redeem_app_code(code: str | None, ip: str, agent: str = "") -> str:
    """Code gegen eine Sitzung tauschen; gilt nur einmal und nur kurz. PermissionError bei Sperre, ValueError bei ungültigem Code."""
    if blocked(ip):
        raise PermissionError("Zu viele Fehlversuche. Bitte in 15 Minuten erneut versuchen.")
    c = db.conn()
    row = c.execute("SELECT id, user_id FROM user_token WHERE kind='applogin' AND token_hash=? AND created >= ?",
                    (_digest(code or ""), _stamp(-APP_CODE_SECONDS))).fetchone()
    if not row or not get(row["user_id"]):
        fail(ip)
        raise ValueError("Der Anmelde-Link ist abgelaufen oder wurde schon benutzt.")
    c.execute("DELETE FROM user_token WHERE id=?", (row["id"],))
    return open_session(row["user_id"], agent)


def session_user(token: str | None) -> dict | None:
    """Der angemeldete Benutzer zu einem Sitzungsschlüssel."""
    if not token:
        return None
    row = db.conn().execute("SELECT u.* FROM session s JOIN user u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires > ?",
                            (_digest(token), time.time())).fetchone()
    return _public(row) if row else None


def seen_app(user_id: int, version: str) -> None:
    """Merkt sich die zuletzt benutzte Version der ABW-App. Geschrieben wird nur bei neuer Version oder neuem Tag."""
    day = datetime.now(timezone.utc).date().isoformat()
    db.conn().execute("UPDATE user SET app_version=?, app_seen=? WHERE id=? AND (app_version IS NOT ? OR app_seen IS NOT ?)",
                      (version, day, user_id, version, day))


def session_ok(token: str | None) -> bool:
    return session_user(token) is not None


def logout(token: str | None) -> None:
    if token:
        db.conn().execute("DELETE FROM session WHERE token_hash=?", (_digest(token),))


# ---------- Kalender-Abo und API-Schlüssel ----------

def _stamp(offset: float = 0) -> str:
    from datetime import timedelta
    return (datetime.now(timezone.utc) + timedelta(seconds=offset)).isoformat(timespec="seconds")


def feed_token(user_id: int, renew: bool = False) -> str:
    """Schlüssel für das Kalender-Abo des Benutzers; entsteht beim ersten Abruf. renew: alter Link hört auf zu gehen."""
    c = db.conn()
    if renew:
        c.execute("DELETE FROM user_token WHERE user_id=? AND kind='ics'", (user_id,))
    row = c.execute("SELECT token FROM user_token WHERE user_id=? AND kind='ics'", (user_id,)).fetchone()
    if row:
        return row["token"]
    token = secrets.token_urlsafe(24)
    c.execute("INSERT INTO user_token(user_id, kind, token_hash, token, created) VALUES(?,?,?,?,?)", (user_id, "ics", _digest(token), token, _stamp()))
    return token


def token_user(token: str | None, kind: str) -> dict | None:
    """Benutzer zu einem Kalender- oder API-Schlüssel; merkt die letzte Verwendung."""
    if not token:
        return None
    c = db.conn()
    row = c.execute("SELECT t.id AS token_id, t.name AS token_name, t.scope AS token_scope, t.user_id, u.id, u.name, u.role,"
                    " u.abs_user_id, u.abs_name, u.abs_active FROM user_token t LEFT JOIN user u ON u.id=t.user_id"
                    " WHERE t.token_hash=? AND t.kind=?", (_digest(token), kind)).fetchone()
    if not row:
        return None
    if row["id"] is None:  # ohne Benutzerkonten (kein Passwort) gehört alles Benutzer 1
        if row["user_id"] != OPEN_USER["id"] or enabled():
            return None
        user = dict(OPEN_USER)
    else:
        user = _public(row)
        if row["abs_user_id"] and row["abs_active"] != 0:
            user["abs_user_id"] = row["abs_user_id"]
            user["abs_name"] = row["abs_name"]
    if kind == "api":
        user["key"] = row["token_name"]  # Name des Schlüssels: zeigt später, welcher Assistent etwas gestartet hat
        user["scope"] = row["token_scope"]
    c.execute("UPDATE user_token SET last_used=? WHERE id=?", (_stamp(), row["token_id"]))
    return user


SCOPES = ("metrics",)  # eingeschränkte API-Schlüssel; «metrics» liest nur /api/metrics und /api/metrics.json


def create_api_key(user_id: int, name: str, scope: str | None = None) -> str:
    """Neuer API-Schlüssel. Er wird nur dieses eine Mal im Klartext gezeigt."""
    name = (name or "").strip()[:60] or "API"
    key = "abw_" + secrets.token_urlsafe(32)
    db.conn().execute("INSERT INTO user_token(user_id, kind, token_hash, name, hint, created, scope) VALUES(?,?,?,?,?,?,?)",
                      (user_id, "api", _digest(key), name, key[-4:], _stamp(), scope if scope in SCOPES else None))
    return key


def api_keys(user_id: int) -> list[dict]:
    return [dict(r) for r in db.conn().execute(
        "SELECT id, name, hint, created, last_used, scope FROM user_token WHERE user_id=? AND kind='api' ORDER BY id", (user_id,))]


def delete_api_key(user_id: int, key_id: int) -> bool:
    return bool(db.conn().execute("DELETE FROM user_token WHERE id=? AND user_id=? AND kind='api'", (key_id, user_id)).rowcount)
