"""«Was ist neu»: gesehene Versionen je Benutzer."""
from fastapi.testclient import TestClient

from abw import __version__, api, db, news


def test_gesehen_merken_und_ausgangspunkt():
    db.init()
    c = db.conn()
    c.execute("DELETE FROM setting WHERE key LIKE 'news:%' OR key='mig:news'")
    c.execute("INSERT INTO book(lang, title) VALUES('en', 'Alt')")  # bestehende Installation
    news.migrate(c)
    news.migrate(c)  # nur einmal
    s = news.state(1)
    assert s["server"] == __version__ and s["seen"] == news.FIRST_SERVER and s["app_seen"] == news.FIRST_APP
    client = TestClient(api.app)
    assert client.post("/api/news/seen", json={"server": __version__, "app": "2.21"}).status_code == 200
    r = client.get("/api/news").json()
    assert r["seen"] == __version__ and r["app_seen"] == "2.21"
    client.post("/api/news/seen", json={"server": "x'; DROP", "app": None})  # ungültig: bleibt
    assert news.state(1)["seen"] == __version__


def test_neue_installation_zeigt_nichts_altes():
    db.init()
    c = db.conn()
    c.execute("DELETE FROM setting WHERE key LIKE 'news:%' OR key='mig:news'")
    c.execute("DELETE FROM download")
    c.execute("DELETE FROM book")
    news.migrate(c)
    assert news.state(2)["seen"] == __version__
