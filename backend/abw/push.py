"""Push-Meldungen aufs Handy (Web Push). Jedes Gerät, auf dem ein Benutzer «Push einschalten» gedrückt hat, bekommt seine
Meldungen aus der Glocke als Benachrichtigung, auch wenn ABW geschlossen ist. Der Schlüssel (VAPID) entsteht beim ersten
Gebrauch im Datenordner. Kommen viele Meldungen auf einmal (z. B. ein grosser Abgleich), geht pro Gerät nur eine Sammelmeldung.
Die Android-App kann kein Web Push (WebView): Sie meldet sich mit einem eigenen Geräteschlüssel an, ihre Meldungen landen in
einem Briefkasten, den sie regelmässig abholt. Gespeichert wird nur der Hash des Schlüssels."""
import base64
import hashlib
import json
import logging
import queue
import threading
import re
import time
from datetime import datetime, timedelta, timezone

from . import config, db, i18n

log = logging.getLogger("abw.push")
KEY_FILE = config.DATA_DIR / "vapid_private.pem"
GATHER_SECONDS = 4  # so lange sammeln, bevor gesendet wird
MAX_SINGLE = 3  # mehr Meldungen pro Benutzer auf einmal: eine Sammelmeldung
MAX_FAILS = 5  # danach gilt das Gerät als weg
APP = "app:"  # Endpunkt-Präfix der Android-App
APP_KEEP_HOURS = 72  # so lange wartet eine Meldung im Briefkasten (wie die TTL bei Web Push)
APP_GONE_DAYS = 30  # App holt so lange nichts ab: Gerät gilt als weg
APP_MAX = 50  # höchstens so viele Meldungen je Gerät im Briefkasten
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
_queue: queue.Queue = queue.Queue()
_worker: threading.Thread | None = None
_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _vapid():
    from py_vapid import Vapid
    with _lock:
        if not KEY_FILE.exists():
            v = Vapid()
            v.generate_keys()
            config.DATA_DIR.mkdir(parents=True, exist_ok=True)
            v.save_key(str(KEY_FILE))
            KEY_FILE.chmod(0o600)
        return Vapid.from_file(str(KEY_FILE))


def public_key() -> str:
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    raw = _vapid().public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def subscribe(user_id: int, sub: dict, agent: str = "") -> None:
    keys = sub.get("keys") or {}
    if not str(sub.get("endpoint", "")).startswith("https://") or not keys.get("p256dh") or not keys.get("auth"):
        raise ValueError("Ungültige Anmeldung für Push")
    db.conn().execute("INSERT OR REPLACE INTO push_sub(endpoint, user_id, p256dh, auth, agent, created, fails, lang, date_order) VALUES(?,?,?,?,?,?,0,?,?)",
                      (sub["endpoint"], user_id, keys["p256dh"], keys["auth"], agent[:200], _now(), i18n.lang.get(), i18n.order.get()))


def unsubscribe(user_id: int, endpoint: str) -> None:
    c = db.conn()
    if c.execute("DELETE FROM push_sub WHERE user_id=? AND endpoint=?", (user_id, endpoint)).rowcount:
        c.execute("DELETE FROM push_inbox WHERE endpoint=?", (endpoint,))


def _app_endpoint(token: str) -> str:
    if not _TOKEN.match(token or ""):
        raise ValueError("Ungültiger Geräteschlüssel")
    return APP + hashlib.sha256(token.encode()).hexdigest()


def subscribe_app(user_id: int, token: str, agent: str = "") -> None:
    """Android-App anmelden. Derselbe Schlüssel unter einem anderen Benutzer zieht um."""
    endpoint = _app_endpoint(token)
    c = db.conn()
    c.execute("DELETE FROM push_inbox WHERE endpoint=? AND endpoint NOT IN (SELECT endpoint FROM push_sub WHERE user_id=?)", (endpoint, user_id))
    c.execute("INSERT OR REPLACE INTO push_sub(endpoint, user_id, p256dh, auth, agent, created, last_ok, fails, lang, date_order) VALUES(?,?,'-','-',?,?,?,0,?,?)",
              (endpoint, user_id, ("ABW-App " + agent)[:200], _now(), _now(), i18n.lang.get(), i18n.order.get()))


def unsubscribe_app(user_id: int, token: str) -> None:
    unsubscribe(user_id, _app_endpoint(token))


def inbox(token: str) -> list[dict] | None:
    """Meldungen für die App abholen (und aus dem Briefkasten nehmen). None: Gerät unbekannt oder abgemeldet."""
    try:
        endpoint = _app_endpoint(token)
    except ValueError:
        return None
    c = db.conn()
    if not c.execute("SELECT 1 FROM push_sub WHERE endpoint=?", (endpoint,)).fetchone():
        return None
    rows = c.execute("SELECT id, payload FROM push_inbox WHERE endpoint=? ORDER BY id", (endpoint,)).fetchall()
    # Erst das Gerät als erreichbar vermerken, dann den Briefkasten leeren: scheitert ein Schreibzugriff (Datenbank
    # gesperrt), bleiben die Meldungen liegen und kommen beim nächsten Abholen
    c.execute("UPDATE push_sub SET last_ok=?, fails=0 WHERE endpoint=?", (_now(), endpoint))
    if rows:
        c.execute("DELETE FROM push_inbox WHERE endpoint=? AND id<=?", (endpoint, rows[-1]["id"]))
    return [{"id": r["id"], **json.loads(r["payload"])} for r in rows]


def devices(user_id: int) -> list[dict]:
    return [dict(r) for r in db.conn().execute("SELECT endpoint, agent, created, last_ok FROM push_sub WHERE user_id=? ORDER BY created", (user_id,))]


def has_devices(user_id: int) -> bool:
    return bool(db.conn().execute("SELECT 1 FROM push_sub WHERE user_id=? LIMIT 1", (user_id,)).fetchone())


def enqueue(user_id: int, title: str, body: str, link: str, tag: str, parts: list[tuple[str, int]] | None = None) -> None:
    """Meldung vormerken. Ohne Gerät des Benutzers passiert nichts. parts: Text aus einzelnen Meldungstiteln mit Anzahl
    (Wochen-Zusammenfassung); er wird je Gerät aus den übersetzten Titeln neu gebaut, body ist dann nur der Rückfall."""
    global _worker
    if not has_devices(user_id):
        return
    msg = {"title": title, "body": body, "url": link or "/benachrichtigungen", "tag": tag}
    if parts:
        msg["parts"] = parts
    _queue.put((user_id, msg))
    with _lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_run, name="abw-push", daemon=True)
            _worker.start()


def _run() -> None:
    while True:
        first = _queue.get()
        time.sleep(GATHER_SECONDS)
        batch = [first]
        while True:
            try:
                batch.append(_queue.get_nowait())
            except queue.Empty:
                break
        by_user: dict[int, list[dict]] = {}
        for uid, msg in batch:
            by_user.setdefault(uid, []).append(msg)
        for uid, msgs in by_user.items():
            try:
                deliver(uid, msgs)
            except Exception:
                log.exception("Push an Benutzer %s fehlgeschlagen", uid)


def _unread(user_id: int) -> int:
    return db.conn().execute("SELECT COUNT(*) FROM notification WHERE user_id=? AND read_at IS NULL", (user_id,)).fetchone()[0]


def deliver(user_id: int, msgs: list[dict]) -> int:
    """Meldungen an alle Geräte des Benutzers, jeweils in der Sprache des Geräts. Liefert die Zahl der Geräte, die angenommen haben."""
    unread = _unread(user_id)
    ok = 0
    for sub in db.conn().execute("SELECT * FROM push_sub WHERE user_id=?", (user_id,)).fetchall():
        good = all([_send(sub, {**m, "unread": unread, "lang": sub["lang"] or "de"})
                     for m in _in_lang(msgs, sub["lang"] or "de", sub["date_order"] or "dmy")])
        ok += good
    return ok


def _in_lang(msgs: list[dict], lang: str, date_order: str = "dmy") -> list[dict]:
    """Gespeichert wird Deutsch; übersetzt (und Daten umgestellt) wird je Gerät. Viele Meldungen werden zu einer Sammelmeldung."""
    msgs = [{**{k: v for k, v in m.items() if k != "parts"}, "title": i18n.tr(m["title"], lang, date_order),
             "body": _parts(m["parts"], lang, date_order) if m.get("parts") else i18n.tr(m["body"], lang, date_order)} for m in msgs]
    if len(msgs) > MAX_SINGLE:
        msgs = [{"title": i18n.tr(f"{len(msgs)} neue Meldungen", lang, date_order), "body": " · ".join(m["body"] for m in msgs[:4]) + (" …" if len(msgs) > 4 else ""),
                 "url": "/benachrichtigungen", "tag": "abw-sammel"}]
    return msgs


def _parts(parts: list[tuple[str, int]], lang: str, date_order: str = "dmy") -> str:
    """«Hörbuch erschienen (3), Neu im Bestand» aus den einzeln übersetzten Titeln; als Ganzes kennt ihn keine Übersetzung."""
    return ", ".join(f"{i18n.tr(t, lang, date_order)} ({n})" if n > 1 else i18n.tr(t, lang, date_order) for t, n in parts)[:300]


def _send(sub, payload: dict) -> bool:
    if sub["endpoint"].startswith(APP):
        return _send_app(sub, payload)
    from pywebpush import WebPushException, webpush
    c = db.conn()
    info = {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}}
    try:
        webpush(info, json.dumps(payload), vapid_private_key=_vapid(), vapid_claims={"sub": _subject()}, ttl=24 * 3600, timeout=15)
    except WebPushException as exc:
        status = exc.response.status_code if exc.response is not None else 0
        if status in (404, 410):  # Gerät hat Push abgemeldet oder die App wurde entfernt
            c.execute("DELETE FROM push_sub WHERE endpoint=?", (sub["endpoint"],))
        else:
            _failed(sub["endpoint"])
        log.warning("Push abgelehnt (%s): %s", status, exc)
        return False
    except Exception as exc:
        _failed(sub["endpoint"])
        log.warning("Push nicht gesendet: %s", exc)
        return False
    c.execute("UPDATE push_sub SET last_ok=?, fails=0 WHERE endpoint=?", (_now(), sub["endpoint"]))
    return True


def _send_app(sub, payload: dict) -> bool:
    """In den Briefkasten der App legen. Holt die App lange nichts ab (deinstalliert), fällt das Gerät weg."""
    c = db.conn()
    seen = datetime.fromisoformat(sub["last_ok"] or sub["created"])
    if datetime.now(timezone.utc) - seen > timedelta(days=APP_GONE_DAYS):
        c.execute("DELETE FROM push_sub WHERE endpoint=?", (sub["endpoint"],))
        c.execute("DELETE FROM push_inbox WHERE endpoint=?", (sub["endpoint"],))
        return False
    old = (datetime.now(timezone.utc) - timedelta(hours=APP_KEEP_HOURS)).isoformat()
    c.execute("DELETE FROM push_inbox WHERE endpoint=? AND created<?", (sub["endpoint"], old))
    c.execute("INSERT INTO push_inbox(endpoint, payload, created) VALUES(?,?,?)", (sub["endpoint"], json.dumps(payload, ensure_ascii=False), _now()))
    c.execute("DELETE FROM push_inbox WHERE endpoint=? AND id NOT IN (SELECT id FROM push_inbox WHERE endpoint=? ORDER BY id DESC LIMIT ?)",
              (sub["endpoint"], sub["endpoint"], APP_MAX))
    return True


def _failed(endpoint: str) -> None:
    c = db.conn()
    c.execute("UPDATE push_sub SET fails=fails+1 WHERE endpoint=?", (endpoint,))
    c.execute("DELETE FROM push_sub WHERE endpoint=? AND fails>=?", (endpoint, MAX_FAILS))


def _subject() -> str:
    url = config.PUBLIC_URL
    return url if url.startswith("https://") else "mailto:abw@localhost"
