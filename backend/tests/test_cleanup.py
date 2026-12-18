import os
from datetime import datetime, timedelta

from abw import cleanup, config, db


def test_only_finished_or_unknown_downloads_are_moved_and_purge_respects_age(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "USENET_COMPLETE_ROOT", tmp_path)
    monkeypatch.setattr(config, "TORRENT_COMPLETE_ROOT", tmp_path / "kein-torrent-ordner")
    db.init()
    c = db.conn()
    c.execute("DELETE FROM download")
    for marker, state in (("abw-1-done", "done"), ("abw-2-busy", "verified"), ("abw-3-bad", "rejected")):
        (tmp_path / marker).mkdir()
        (tmp_path / marker / "a.m4b").write_bytes(b"x" * 10)
        c.execute("INSERT INTO download(book_id, source, release_title, marker, state, created, updated) VALUES(1,'usenet','R',?,?,'2026','2026')", (marker, state))
    (tmp_path / "abw-9-orphan").mkdir()
    (tmp_path / "hbo-fremd").mkdir()  # fremder Ordner, wird nie angefasst

    assert {x["marker"] for x in cleanup.candidates()} == {"abw-1-done", "abw-3-bad", "abw-9-orphan"}
    assert cleanup.run()["moved"] == 3
    assert (tmp_path / "abw-2-busy").is_dir() and (tmp_path / "hbo-fremd").is_dir() and not (tmp_path / "abw-1-done").exists()
    assert len(cleanup.trash()) == 3

    assert cleanup.purge(14)["removed"] == 0  # heute verschoben, bleibt
    today = tmp_path / cleanup.TRASH / datetime.now().strftime("%Y-%m-%d")
    old = tmp_path / cleanup.TRASH / (datetime.now() - timedelta(days=20)).strftime("%Y-%m-%d")
    os.rename(today, old)
    assert cleanup.purge(14)["removed"] == 3 and cleanup.trash() == []


def test_etiketten_auch_bei_ausgeschaltetem_aufraeumen(tmp_path, monkeypatch):
    from abw import torrent
    monkeypatch.setattr(config, "USENET_COMPLETE_ROOT", tmp_path)
    monkeypatch.setattr(config, "TORRENT_COMPLETE_ROOT", tmp_path / "kein-torrent-ordner")
    db.init()
    db.conn().execute("DELETE FROM download")
    db.set_setting("auto_cleanup", "0")
    monkeypatch.setattr(torrent, "prune_tags", lambda: 268)
    assert cleanup.auto() == "Nichts aufzuräumen; 268 unbenutzte Etiketten in qBittorrent gelöscht"
    monkeypatch.setattr(torrent, "prune_tags", lambda: 1 / 0)  # qBittorrent nicht erreichbar: Aufräumen läuft trotzdem
    assert cleanup.auto() == "Nichts aufzuräumen"


def test_frist_einstellbar_alles_leeren_und_automatisch(tmp_path, monkeypatch):
    """Frist des Papierkorbs 0 bis 30 Tage, Knopf für alles, automatisches Leeren nur eingeschaltet (GitHub #29)."""
    from fastapi.testclient import TestClient
    from abw import api, torrent
    monkeypatch.setattr(config, "USENET_COMPLETE_ROOT", tmp_path)
    monkeypatch.setattr(config, "TORRENT_COMPLETE_ROOT", tmp_path / "kein-torrent-ordner")
    monkeypatch.setattr(torrent, "prune_tags", lambda: 0)
    db.init()
    db.conn().execute("DELETE FROM download")
    client = TestClient(api.app)

    def put(marker, days_ago):
        day = tmp_path / cleanup.TRASH / (datetime.now() - timedelta(days=days_ago)).strftime("%Y-%m-%d") / marker
        day.mkdir(parents=True)
        (day / "a.m4b").write_bytes(b"x")

    put("abw-1-alt", 10)
    put("abw-2-neu", 0)
    assert client.get("/api/cleanup").json()["keep_days"] == 14
    assert client.post("/api/cleanup/settings", json={"keep_days": 31}).status_code == 400
    assert client.post("/api/cleanup/settings", json={"keep_days": 7}).json()["keep_days"] == 7
    assert client.post("/api/cleanup/purge", json={}).json()["removed"] == 1  # nur der zehn Tage alte
    db.set_setting("auto_cleanup", "0")
    put("abw-3-alt", 9)
    assert "endgültig" not in cleanup.auto()  # automatisches Leeren ist aus
    client.post("/api/cleanup/settings", json={"auto_purge": True})
    assert cleanup.auto().endswith("1 Ordner aus dem Papierkorb endgültig gelöscht (0 MB)")
    assert client.post("/api/cleanup/purge", json={"all": True}).json()["removed"] == 1  # auch der von heute
    assert cleanup.trash() == []
    client.post("/api/cleanup/settings", json={"keep_days": 14, "auto_purge": False})
