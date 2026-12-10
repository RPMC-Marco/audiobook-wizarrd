"""Chapter region follows the configured marketplace."""
from abw import chapters, config


def test_english_region_follows_store(monkeypatch):
    monkeypatch.setitem(config.ABS_PROVIDER, "en", "audible")
    assert chapters.chapter_region("en") == "us"
    monkeypatch.setitem(config.ABS_PROVIDER, "en", "audible.ca")
    assert chapters.chapter_region("en") == "ca"
    captured = {}

    class Response:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"chapters": []}

    monkeypatch.setattr(chapters.httpx, "get", lambda url, params=None, timeout=None: captured.update(params=params) or Response())
    chapters.fetch("B0TEST0001", "en")
    assert captured["params"]["region"] == "ca"
