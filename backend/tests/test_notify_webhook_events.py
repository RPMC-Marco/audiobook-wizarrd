"""ntfy und Webhook bekommen dieselben Ereignisse wie die Glocke: einmal je Ereignis, sobald mindestens ein Benutzer es bekommt."""
from datetime import datetime, timezone

import pytest

from abw import abs as abs_mod
from abw import audible, config, db, notifications, notify, reports
from test_notifications import child, setup


@pytest.fixture
def hook(monkeypatch):
    """Eingerichteter Webhook bei eingeschaltetem Schalter. Liefert eine Funktion: alles bisher Gesendete, nachdem die Warteschlange leer ist."""
    c, sid, eid = setup()
    for t in ("follow_mute", "notify_pref", "download", "book_report"):
        c.execute(f"DELETE FROM {t}")
    db.set_setting("notify", "1")
    sent = []

    class R:
        status_code = 200
    monkeypatch.setattr(config, "NTFY_URL", "")
    monkeypatch.setattr(config, "secret", lambda n: "http://empfaenger/abw" if n == "WEBHOOK_URL" else "")
    monkeypatch.setattr(notify, "GATHER_SECONDS", 0.05)
    monkeypatch.setattr(notify.httpx, "post", lambda url, json, timeout: sent.append(json) or R())

    def got():
        notify._queue.join()
        return sent
    got.c, got.sid, got.eid = c, sid, eid
    yield got
    notify._queue.join()
    db.set_setting("notify", "0")
    for t in ("follow", "notification", "notify_pref", "follow_mute", "download", "book_report"):
        c.execute(f"DELETE FROM {t}")


def merge(hook, *children):
    ed = hook.c.execute("SELECT * FROM edition WHERE id=?", (hook.eid,)).fetchone()
    audible._merge(hook.c, ed, "SER", [child("A1", "1"), *children])


def arrive(hook):
    item = {"id": "abs-2", "relPath": "S/Band 2", "addedAt": datetime.now(timezone.utc).timestamp() * 1000,
            "media": {"metadata": {"title": "Band 2", "asin": "A2", "authorName": "Autorin A", "seriesName": "Zyklus Q #2"}, "duration": 600, "numAudioFiles": 1}}
    abs_mod._upsert_item(hook.c, "en", item, None)


def missing(hook, release="2024-01-01"):
    return hook.c.execute("INSERT INTO book(edition_id, lang, asin, title, sequence, seq, owned, release_date, author) VALUES(?,'en','A2','Band 2','2',2.0,0,?,'Autorin A')",
                          (hook.eid, release)).lastrowid


@pytest.mark.parametrize("kind", ["announced", "new_book", "released", "available", "new_series", "narrator", "epub", "placement", "update", "report"])
def test_jede_gemeinsame_meldungsart_geht_an_den_webhook(hook, kind):
    notifications.emit(kind, "Titel " + kind, "Text", "/x", f"{kind}:1", users=(1,))
    assert [(m["title"], m["message"]) for m in hook()] == [("Titel " + kind, "Text")]


@pytest.mark.parametrize("kind", ["recommend", "rate", "recap"])
def test_persoenliche_meldungen_bleiben_bei_glocke_und_push(hook, kind):
    assert notifications.emit(kind, "Titel", "Text", "/x", f"{kind}:1", users=(1,)) == 1
    assert hook() == []


def test_mehrere_markierer_ergeben_eine_meldung(hook):
    for uid in (1, 2, 3):
        notifications.follow(uid, "series", hook.sid)
    merge(hook, child("A3", "3"))
    assert [m["title"] for m in hook()] == ["Neues Hörbuch erschienen"]


def test_spaeterer_markierer_loest_keine_zweite_meldung_aus(hook):
    missing(hook, datetime.now(timezone.utc).date().isoformat())
    notifications.follow(1, "series", hook.sid)
    notifications.released()
    notifications.follow(2, "series", hook.sid)
    notifications.released()
    assert notifications.listing(2)["total"] == 1
    assert [m["title"] for m in hook()] == ["Hörbuch erschienen"]


def test_ohne_markierer_keine_meldung(hook):
    merge(hook, child("A3", "3"))
    assert hook() == []


def test_art_von_allen_abgeschaltet_keine_meldung(hook):
    notifications.follow(1, "series", hook.sid)
    notifications.set_prefs(1, kinds={"new_book": False})
    merge(hook, child("A3", "3"))
    assert hook() == []


def test_angekuendigter_band_kommt_nur_einmal(hook):
    notifications.follow(1, "series", hook.sid)
    merge(hook, child("A2", "2", "2200-01-01"))
    assert [m["title"] for m in hook()] == ["Neuer Band angekündigt"]


def test_angekuendigter_band_einer_eigenen_serie_kommt_wie_bisher_auch_ohne_markierer(hook):
    merge(hook, child("A2", "2", "2200-01-01"))
    assert [m["title"] for m in hook()] == ["Neuer Band angekündigt"]


def test_neu_im_bestand_ueber_audiobookshelf(hook):
    missing(hook)
    notifications.follow(1, "series", hook.sid)
    arrive(hook)
    assert [m["title"] for m in hook()] == ["Neu im Bestand"]


def test_von_abw_abgelegtes_buch_meldet_der_abgleich_nicht_noch_einmal(hook):
    """import_download hat «Neu im Bestand» schon gesendet; die Glocke bekommt es trotzdem."""
    bid = missing(hook)
    now = datetime.now(timezone.utc).isoformat()
    hook.c.execute("INSERT INTO download(book_id, source, release_title, marker, state, imported_to, created, updated) VALUES(?,'usenet','x','m1','imported','/b/x',?,?)",
                   (bid, now, now))
    notifications.follow(1, "series", hook.sid)
    arrive(hook)
    assert notifications.listing(1)["total"] == 1
    assert hook() == []


def test_antwort_auf_gemeldetes_problem_bleibt_persoenlich(hook):
    bid = hook.c.execute("SELECT id FROM book WHERE owned=1").fetchone()[0]
    now = datetime.now(timezone.utc).isoformat()
    rid = hook.c.execute("INSERT INTO book_report(book_id, user_id, reason, created) VALUES(?,7,?,?)", (bid, next(iter(reports.REASONS)), now)).lastrowid
    reports.resolve(rid, "done", 1, "Neu geladen")
    assert notifications.listing(7)["total"] == 1
    assert hook() == []


def test_schalter_aus_sendet_nichts(hook):
    db.set_setting("notify", "0")
    notifications.emit("update", "Titel", "Text", "/x", "update:1", users=(1,))
    assert hook() == []


def test_emit_wartet_nicht_auf_den_empfaenger(hook, monkeypatch):
    """emit läuft auch in offenen Transaktionen: gesendet wird im Hintergrund, nie im aufrufenden Thread."""
    import threading
    where = []
    real = notify.httpx.post
    monkeypatch.setattr(notify.httpx, "post", lambda *a, **k: where.append(threading.current_thread()) or real(*a, **k))
    notifications.emit("update", "Titel", "Text", "/x", "update:1", users=(1,))
    assert len(hook()) == 1 and where[0] is not threading.current_thread()


def test_viele_meldungen_auf_einmal_werden_eine_sammelmeldung(hook):
    for i in range(notify.MAX_SINGLE + 1):
        notifications.emit("available", "Neu im Bestand", f"Buch {i}", "/x", f"available:{i}", users=(1,))
    msgs = hook()
    assert [m["title"] for m in msgs] == [f"{notify.MAX_SINGLE + 1} neue Meldungen"]
    assert msgs[0]["message"].splitlines() == [f"Neu im Bestand: Buch {i}" for i in range(notify.MAX_SINGLE + 1)]


def test_fehler_beim_senden_haelt_die_warteschlange_nicht_an(hook, monkeypatch):
    real = notify.send
    monkeypatch.setattr(notify, "send", lambda *a, **k: 1 / 0)
    notifications.emit("update", "A", "Text", "/x", "update:1", users=(1,))
    notify._queue.join()
    monkeypatch.setattr(notify, "send", real)
    notifications.emit("update", "B", "Text", "/x", "update:2", users=(1,))
    assert [m["title"] for m in hook()] == ["B"]


@pytest.mark.parametrize("on", [True, False])
def test_testmeldung_sagt_ob_der_schalter_an_ist(hook, on):
    from fastapi.testclient import TestClient
    from abw import api
    db.set_setting("notify", "1" if on else "0")
    r = TestClient(api.app).post("/api/notify/test")
    assert r.status_code == 200 and r.json() == {"ok": True, "enabled": on}


@pytest.mark.parametrize("on", [True, False])
def test_verbindungstest_weist_auf_ausgeschalteten_schalter_hin(hook, monkeypatch, on):
    from abw import i18n, setup as setup_mod

    class R:
        def raise_for_status(self):
            pass
    monkeypatch.setattr(setup_mod.httpx, "post", lambda *a, **k: R())
    db.set_setting("notify", "1" if on else "0")
    res = setup_mod.notify("", "http://empfaenger/abw")
    assert res["ok"] and ("ausgeschaltet" in res["text"]) is not on
    if not on:
        assert "switched off" in i18n.tr(res["text"], "en") and "accepted the test message" in i18n.tr(res["text"], "en")
