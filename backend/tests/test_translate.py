"""Übersetzen beim Mitlesen: Dienste, Zwischenspeicher, Grenzen."""
import json

import httpx
import pytest

from abw import config, db, translate


def _setup(monkeypatch, values: dict, handler):
    db.init()
    db.conn().execute("DELETE FROM translation")
    monkeypatch.setattr(config, "raw", lambda name: values.get(name, ""))
    monkeypatch.setattr(translate, "_http", httpx.Client(transport=httpx.MockTransport(handler)))
    translate._recent.clear()


def test_deepl_gratis_schluessel_und_zwischenspeicher(monkeypatch):
    calls = []

    def handler(req: httpx.Request):
        calls.append(req)
        assert req.headers["Authorization"] == "DeepL-Auth-Key abc:fx"
        assert json.loads(req.content) == {"text": ["The night was dark."], "target_lang": "DE"}
        return httpx.Response(200, json={"translations": [{"text": "Die Nacht war dunkel."}]})
    _setup(monkeypatch, {"TRANSLATE_PROVIDER": "deepl", "DEEPL_API_KEY": "abc:fx"}, handler)
    r = translate.translate(1, "The night   was dark.", "de")
    assert r == {"translation": "Die Nacht war dunkel.", "provider": "deepl", "cached": False}
    assert calls[0].url.host == "api-free.deepl.com"
    assert translate.translate(2, "The night was dark.", "de")["cached"] is True  # derselbe Satz kostet nur einmal
    assert len(calls) == 1


def test_libretranslate_und_llm(monkeypatch):
    def handler(req: httpx.Request):
        body = json.loads(req.content)
        if req.url.path == "/translate":
            assert body["target"] == "fr" and body["api_key"] == "k"
            return httpx.Response(200, json={"translatedText": "La nuit"})
        assert req.url.path == "/v1/chat/completions" and body["model"] == "gpt-x"
        assert "Français" in body["messages"][0]["content"]
        return httpx.Response(200, json={"choices": [{"message": {"content": " La nuit était noire. "}}]})
    vals = {"TRANSLATE_PROVIDER": "libretranslate", "LIBRETRANSLATE_URL": "http://lt:5000/", "LIBRETRANSLATE_API_KEY": "k"}
    _setup(monkeypatch, vals, handler)
    assert translate.translate(1, "The night", "fr")["translation"] == "La nuit"
    vals.update(TRANSLATE_PROVIDER="llm", LLM_URL="https://ki.example/v1", LLM_MODEL="gpt-x")
    assert translate.translate(1, "The night was dark.", "fr")["translation"] == "La nuit était noire."


def test_grenzen_und_fehler(monkeypatch):
    _setup(monkeypatch, {"TRANSLATE_PROVIDER": "deepl", "DEEPL_API_KEY": "abc"},
           lambda req: httpx.Response(456, json={"message": "Quota exceeded"}))
    assert translate.enabled()
    with pytest.raises(ValueError, match="Kontingent"):
        translate.translate(1, "Hello", "de")
    with pytest.raises(ValueError, match="zu lang"):
        translate.translate(1, "x" * (translate.TEXT_MAX + 1), "de")
    translate._recent[1] = [__import__("time").monotonic()] * translate.PER_MINUTE
    with pytest.raises(ValueError, match="Zu viele"):
        translate.translate(1, "Hello again", "de")
    monkeypatch.setattr(config, "raw", lambda name: "")
    assert not translate.enabled()
    with pytest.raises(ValueError, match="nicht eingerichtet"):
        translate.translate(1, "Hello", "de")


def test_verbindungstest(monkeypatch):
    _setup(monkeypatch, {}, lambda req: httpx.Response(200, json={"translations": [{"text": "Hallo, Welt."}]}))
    vals = {"TRANSLATE_PROVIDER": "deepl", "DEEPL_API_KEY": "abc"}
    assert translate.check(lambda n: vals.get(n, "")) == {"ok": True, "text": "Übersetzt: «Hallo, Welt.»"}
    assert translate.check(lambda n: "")["ok"] is True  # aus
    assert translate.check(lambda n: {"TRANSLATE_PROVIDER": "llm"}.get(n, ""))["ok"] is False
