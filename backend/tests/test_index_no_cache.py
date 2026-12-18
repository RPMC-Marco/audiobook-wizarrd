"""Die Startseite kommt mit no-cache, damit Browser und App nach einem Update die neue Fassung laden."""
import os

os.environ["ABW_NO_TASKS"] = "1"

from fastapi.testclient import TestClient

from abw import api, config


def test_startseite_wird_immer_neu_geprueft(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<html></html>")
    monkeypatch.setattr(config, "STATIC_DIR", tmp_path)
    r = TestClient(api.app).get("/pruefen")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"


def test_jede_antwort_nennt_die_serverversion():
    from abw import __version__
    r = TestClient(api.app).get("/api/auth/state")
    assert r.headers["x-abw-version"] == __version__
