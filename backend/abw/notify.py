"""Meldungen über ntfy und einen Webhook (Discord, Slack, Teams oder ein eigener Empfänger mit JSON).
Ohne Adresse oder bei ausgeschaltetem Schalter passiert nichts. send() sendet sofort, enqueue() im Hintergrund: darüber
kommen die Meldungen der Glocke (notifications.emit), auch aus offenen Transaktionen heraus."""
import logging
import queue
import threading
import time

import httpx

from . import config, db, i18n

log = logging.getLogger("abw.notify")
GATHER_SECONDS = 4  # so lange sammeln, bevor gesendet wird
MAX_SINGLE = 3  # mehr Meldungen auf einmal (grosser Abgleich): eine Sammelmeldung, sonst lehnen Discord und Slack ab
MAX_LINES = 20  # so viele Meldungen nennt die Sammelmeldung einzeln
_queue: queue.Queue = queue.Queue()
_worker: threading.Thread | None = None
_lock = threading.Lock()


def configured() -> bool:
    return bool(config.NTFY_URL and config.NTFY_TOPIC)


def webhook_configured() -> bool:
    return bool(config.secret("WEBHOOK_URL"))


def any_configured() -> bool:
    return configured() or webhook_configured()


def remember_lang(lang: str, order: str) -> None:
    """Sprache der Oberfläche eines Administrators für die Meldungen merken."""
    if lang in i18n.LANGS and order in i18n.ORDERS and (db.setting("notify_lang"), db.setting("notify_date")) != (lang, order):
        db.set_setting("notify_lang", lang)
        db.set_setting("notify_date", order)


def send(title: str, message: str | list[str], path: str = "", tags: str = "books", force: bool = False) -> bool:
    """An alle eingerichteten Wege, in der Sprache aus remember_lang. Eine Liste wird Zeile für Zeile übersetzt. True, wenn mindestens einer die Meldung angenommen hat."""
    if not force and db.setting("notify") != "1":
        return False
    # ntfy und Webhook haben keine eigene Sprache: Sprache und Datumsformat, mit denen ein Administrator ABW zuletzt geöffnet hat
    to, order = db.setting("notify_lang"), db.setting("notify_date")
    title = i18n.tr(title, to, order)
    message = "\n".join(i18n.tr(m, to, order) for m in ([message] if isinstance(message, str) else message))
    return _out(title, message, path, tags)


def _out(title: str, message: str, path: str, tags: str) -> bool:
    """Fertig übersetzte Meldung an alle eingerichteten Wege."""
    ok = False
    if configured():
        ok = _ntfy(title, message, path, tags) or ok
    if webhook_configured():
        ok = webhook(title, message, path, tags) or ok
    return ok


def enqueue(title: str, message: str, path: str = "", tags: str = "books") -> None:
    """Meldung vormerken; ein eigener Thread sendet sie. Der Aufrufer wartet nie auf den Empfänger."""
    global _worker
    if db.setting("notify") != "1" or not any_configured():
        return
    _queue.put((title, message, path, tags))
    with _lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_run, name="abw-notify", daemon=True)
            _worker.start()


def _run() -> None:
    while True:
        batch = [_queue.get()]
        time.sleep(GATHER_SECONDS)
        while True:
            try:
                batch.append(_queue.get_nowait())
            except queue.Empty:
                break
        try:
            _deliver(batch)
        except Exception:
            log.exception("Meldung an ntfy oder Webhook fehlgeschlagen")
        finally:
            for _ in batch:
                _queue.task_done()


def _deliver(batch: list[tuple[str, str, str, str]]) -> None:
    if len(batch) <= MAX_SINGLE:
        for title, message, path, tags in batch:
            send(title, message, path, tags)
        return
    if db.setting("notify") != "1":
        return
    # Titel und Text einzeln übersetzen: zusammengesetzt kennt sie keine Übersetzung
    to, order = db.setting("notify_lang"), db.setting("notify_date")
    lines = [f"{i18n.tr(title, to, order)}: {i18n.tr(message, to, order)}" for title, message, _, _ in batch[:MAX_LINES]]
    if len(batch) > MAX_LINES:
        lines.append("…")
    _out(i18n.tr(f"{len(batch)} neue Meldungen", to, order), "\n".join(lines), "/benachrichtigungen", "books")


def _ntfy(title: str, message: str, path: str, tags: str) -> bool:
    headers = {}
    if config.secret("NTFY_TOKEN"):
        headers["Authorization"] = "Bearer " + config.secret("NTFY_TOKEN")
    try:
        # Titel als JSON, damit Umlaute sicher ankommen
        r = httpx.post(config.NTFY_URL, json={"topic": config.NTFY_TOPIC, "title": title, "message": message, "tags": tags.split(","),
                                              **({"click": config.PUBLIC_URL + path} if config.PUBLIC_URL else {})},
                       headers=headers, timeout=15)
        return r.status_code == 200
    except Exception:
        return False


def webhook_kind(url: str) -> str:
    u = url.lower()
    if "discord.com/api/webhooks" in u or "discordapp.com/api/webhooks" in u:
        return "discord"
    if "hooks.slack.com" in u:
        return "slack"
    if "webhook.office.com" in u or "logic.azure.com" in u or "powerplatform.com" in u:
        return "teams"
    return "json"


def webhook_payload(kind: str, title: str, message: str, link: str, tags: str) -> dict:
    if kind == "discord":
        embed = {"title": title[:256], "description": message[:4000], "color": 0x8B74FF}
        if link:
            embed["url"] = link
        return {"username": "AudioBook Wizarrd", "embeds": [embed]}
    if kind in ("slack", "teams"):
        text = f"*{title}*\n{message}" if kind == "slack" else f"**{title}**\n\n{message}"
        return {"text": text + (f"\n{link}" if link else "")}
    return {"app": "audiobook-wizarrd", "title": title, "message": message, "url": link or None, "tags": [x for x in tags.split(",") if x]}


def webhook(title: str, message: str, path: str = "", tags: str = "books") -> bool:
    url = config.secret("WEBHOOK_URL")
    if not url:
        return False
    link = config.PUBLIC_URL + path if config.PUBLIC_URL else ""
    try:
        r = httpx.post(url, json=webhook_payload(webhook_kind(url), title, message, link, tags), timeout=15)
        if r.status_code >= 300:
            log.warning("Webhook abgelehnt: HTTP %s", r.status_code)
        return r.status_code < 300
    except Exception as exc:
        log.warning("Webhook nicht gesendet: %s", exc)
        return False
