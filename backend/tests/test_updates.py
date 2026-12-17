"""Neue ABW-Version: höchster Server-Tag auf GitHub, Hinweis und eine Meldung je Version an die Administratoren."""
import os

os.environ["ABW_NO_TASKS"] = "1"

import pytest

from abw import db, updates


class Answer:
    def __init__(self, tags):
        self.tags = tags

    def raise_for_status(self):
        pass

    def json(self):
        return [{"name": n} for n in self.tags]


@pytest.fixture
def gh(monkeypatch):
    db.init()
    c = db.conn()
    for t in ("user", "notification"):
        c.execute(f"DELETE FROM {t}")
    c.execute("INSERT INTO user(id, name, hash, role, created) VALUES(1, 'admin', 'x', 'admin', '2026-01-01'), (2, 'gast', 'x', 'user', '2026-01-01')")
    monkeypatch.setattr(updates, "__version__", "0.15.9")
    tags = []
    monkeypatch.setattr(updates.httpx, "get", lambda *a, **k: Answer(tags))
    yield tags
    for key in ("update_check", "update_latest", "update_checked", "update_skipped"):
        db.set_setting(key, db.DEFAULTS[key])
    for t in ("user", "notification"):
        c.execute(f"DELETE FROM {t}")


def test_highest_server_tag_counts_app_tags_not(gh):
    gh += ["app-v2.21", "v0.15.10", "v0.9.99", "v0.15.9", "nightly"]
    assert updates.latest() == "0.15.10"


def test_newer_version_notifies_admins_once(gh):
    gh += ["v0.15.10"]
    assert "0.15.10" in updates.check()
    updates.check()
    rows = db.conn().execute("SELECT user_id, kind, link FROM notification").fetchall()
    assert [tuple(r) for r in rows] == [(1, "update", "/verwaltung")]
    s = updates.status()
    assert s["available"] and s["latest"] == "0.15.10" and s["url"].endswith("/releases/tag/v0.15.10")


def test_same_or_older_version_stays_quiet(gh):
    gh += ["v0.15.9", "v0.15.8"]
    assert updates.check().startswith("Aktuell")
    assert not db.conn().execute("SELECT 1 FROM notification").fetchone()
    assert not updates.status()["available"]


def test_switched_off_asks_nobody(gh, monkeypatch):
    db.set_setting("update_check", "0")
    monkeypatch.setattr(updates.httpx, "get", lambda *a, **k: pytest.fail("GitHub darf nicht gefragt werden"))
    assert updates.check() == "Ausgeschaltet"
    assert not updates.status()["available"]


def test_skipped_version_hides_card_until_newer_one(gh, monkeypatch):
    gh += ["v0.15.10"]
    updates.check()
    updates.skip("0.15.10")
    s = updates.status()
    assert not s["available"] and [x["version"] for x in s["skipped"]] == ["0.15.10"]
    gh += ["v0.15.11"]
    assert "0.15.11" in updates.check()
    s = updates.status()
    assert s["available"] and s["latest"] == "0.15.11"
    updates.skip("0.15.11")
    assert [x["version"] for x in updates.status()["skipped"]] == ["0.15.11", "0.15.10"]
    updates.skip("0.15.10", False)
    assert [x["version"] for x in updates.status()["skipped"]] == ["0.15.11"]


def test_skipped_versions_older_than_installed_drop_out(gh, monkeypatch):
    updates.skip("0.15.10")
    monkeypatch.setattr(updates, "__version__", "0.15.10")
    assert updates.status()["skipped"] == []
    with pytest.raises(ValueError):
        updates.skip("../x")
