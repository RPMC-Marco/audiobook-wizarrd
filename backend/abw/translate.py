"""Übersetzen beim Mitlesen: Ein Satz oder Absatz geht an den gewählten Dienst und kommt in der Sprache der Oberfläche
zurück. Zur Wahl stehen DeepL, LibreTranslate (eigener Server) und ein KI-Modell mit OpenAI-kompatibler Schnittstelle
(OpenAI, OpenRouter, Ollama, LiteLLM …). Übersetzungen werden je Text, Sprache und Dienst gespeichert, derselbe Satz
kostet also nur einmal."""
import hashlib
import threading
import time
from datetime import datetime, timezone

import httpx

from . import config, db

PROVIDERS = ("deepl", "libretranslate", "llm")
TEXT_MAX = 2000
PER_MINUTE = 30  # je Benutzer; schützt das Kontingent des Dienstes
TARGETS = {"de": "Deutsch", "en": "English", "fr": "Français"}
DEEPL_TARGET = {"de": "DE", "en": "EN-GB", "fr": "FR"}

_http = httpx.Client(timeout=30, headers={"User-Agent": "audiobook-wizarrd"})
_recent: dict[int, list[float]] = {}
_lock = threading.Lock()


def provider() -> str:
    p = config.raw("TRANSLATE_PROVIDER").strip().lower()
    return p if p in PROVIDERS else ""


def enabled() -> bool:
    return bool(provider())


def _key(name: str, target: str, text: str) -> str:
    return hashlib.sha256(f"{name}\n{target}\n{text}".encode()).hexdigest()


def _deepl(text: str, target: str, key: str) -> str:
    if not key:
        raise ValueError("Für DeepL fehlt der API-Schlüssel")
    host = "api-free.deepl.com" if key.endswith(":fx") else "api.deepl.com"  # Gratis-Schlüssel enden auf «:fx»
    r = _http.post(f"https://{host}/v2/translate", headers={"Authorization": f"DeepL-Auth-Key {key}"},
                   json={"text": [text], "target_lang": DEEPL_TARGET[target]})
    if r.status_code == 403:
        raise ValueError("DeepL lehnt den API-Schlüssel ab")
    if r.status_code == 456:
        raise ValueError("Das DeepL-Kontingent für diesen Monat ist aufgebraucht")
    r.raise_for_status()
    return r.json()["translations"][0]["text"]


def _libre(text: str, target: str, url: str, key: str) -> str:
    if not url:
        raise ValueError("Für LibreTranslate fehlt die Adresse")
    body = {"q": text, "source": "auto", "target": target, "format": "text"}
    if key:
        body["api_key"] = key
    r = _http.post(url.rstrip("/") + "/translate", json=body)
    if r.status_code in (400, 403) and "error" in r.text:
        raise ValueError(f"LibreTranslate meldet: {r.json().get('error', '')[:200]}")
    r.raise_for_status()
    return r.json()["translatedText"]


def _llm(text: str, target: str, url: str, key: str, model: str) -> str:
    if not url or not model:
        raise ValueError("Für das KI-Modell fehlen Adresse oder Modellname")
    r = _http.post(url.rstrip("/") + "/chat/completions", headers={"Authorization": f"Bearer {key}"} if key else {},
                   json={"model": model, "temperature": 0, "messages": [
                       {"role": "system", "content": f"Translate the user's text from an audiobook into {TARGETS[target]}. "
                                                     "Keep names, tone and line breaks. Reply with the translation only."},
                       {"role": "user", "content": text}]})
    if r.status_code in (401, 403):
        raise ValueError("Das KI-Modell lehnt den API-Schlüssel ab")
    r.raise_for_status()
    return (r.json()["choices"][0]["message"]["content"] or "").strip()


def _call(name: str, text: str, target: str, v=None) -> str:
    v = v or config.raw
    if name == "deepl":
        return _deepl(text, target, v("DEEPL_API_KEY").strip())
    if name == "libretranslate":
        return _libre(text, target, v("LIBRETRANSLATE_URL").strip(), v("LIBRETRANSLATE_API_KEY").strip())
    return _llm(text, target, v("LLM_URL").strip(), v("LLM_API_KEY").strip(), v("LLM_MODEL").strip())


def _limit(user_id: int) -> None:
    now = time.monotonic()
    with _lock:
        recent = [x for x in _recent.get(user_id, []) if now - x < 60]
        if len(recent) >= PER_MINUTE:
            raise ValueError("Zu viele Übersetzungen in kurzer Zeit, bitte kurz warten")
        _recent[user_id] = recent + [now]


def translate(user_id: int, text: str, target: str) -> dict:
    """Übersetzung aus dem Speicher oder vom Dienst. target: Sprache der Oberfläche (de, en, fr)."""
    name = provider()
    if not name:
        raise ValueError("Übersetzen ist nicht eingerichtet (Verwaltung › System › Übersetzen beim Mitlesen)")
    text = " ".join((text or "").split())
    if not text:
        raise ValueError("Kein Text zum Übersetzen")
    if len(text) > TEXT_MAX:
        raise ValueError("Der Text ist zu lang zum Übersetzen")
    target = target if target in TARGETS else "en"
    c = db.conn()
    key = _key(name, target, text)
    row = c.execute("SELECT text FROM translation WHERE key=?", (key,)).fetchone()
    if row:
        return {"translation": row["text"], "provider": name, "cached": True}
    _limit(user_id)
    try:
        out = _call(name, text, target)
    except httpx.HTTPError as exc:
        raise ValueError(f"Der Übersetzungsdienst antwortet nicht: {type(exc).__name__}") from exc
    if not out:
        raise ValueError("Der Übersetzungsdienst lieferte keinen Text")
    c.execute("INSERT OR REPLACE INTO translation(key, provider, target, text, created) VALUES(?,?,?,?,?)",
              (key, name, target, out, datetime.now(timezone.utc).isoformat()))
    return {"translation": out, "provider": name, "cached": False}


def check(v) -> dict:
    """Verbindung prüfen (Verwaltung › Verbindungen): ein kurzer Probesatz mit den eingegebenen Werten."""
    name = (v("TRANSLATE_PROVIDER") or "").strip().lower()
    if name not in PROVIDERS:
        return {"ok": True, "text": "Übersetzen ist ausgeschaltet"}
    try:
        out = _call(name, "Hello, world.", "de", v)
    except (ValueError, httpx.HTTPError, KeyError) as exc:
        return {"ok": False, "text": str(exc) if isinstance(exc, ValueError) else f"Der Übersetzungsdienst antwortet nicht: {type(exc).__name__}"}
    return {"ok": True, "text": f"Übersetzt: «{out[:80]}»"}
