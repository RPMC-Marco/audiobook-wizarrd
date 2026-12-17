"""Ablageregeln: neue Serien kommen nach Genre, Tag, Autor, Sprecher oder Text in die passende Bibliothek; passt keine
oder passen mehrere, wird gefragt (oder bei automatisch Hinzugefügtem gemeldet)."""
import json
import os

os.environ["ABW_NO_TASKS"] = "1"

import pytest
from fastapi.testclient import TestClient

from abw import abs as abs_mod
from abw import api, auth, config, db, library, placement, tags

KIDS = {"title": "Narnia 1", "subtitle": None, "summary": "der löwe aslan", "ladders": [["Kinder", "Fantasy & Magie"]]}
ADULT = {"title": "Cradle 1", "subtitle": "A Progression Fantasy", "summary": "a cultivator climbs", "ladders": [["Science Fiction & Fantasy", "Fantasy"]]}


@pytest.fixture
def libs(monkeypatch):
    db.init()
    c = db.conn()
    for t in ("book", "edition", "series", "user", "session", "watchlist", "follow", "notification"):
        c.execute(f"DELETE FROM {t}")
    config.save(c, {"ABS_LIBRARY_EN": "lib-main", "ABS_LIBRARY_DE": "", "LIBRARY_EN_ROOT": "/lib/main", "ABS_LIBRARIES_MORE": json.dumps(
        [{"id": "lib-kids", "lang": "en", "root": "/lib/kids"}, {"id": "lib-ya", "lang": "en", "root": "/lib/ya"}])})
    monkeypatch.setattr(placement, "lib_name", lambda x: {"lib-main": "Main", "lib-kids": "Kids", "lib-ya": "YA"}.get(x, x))
    desc = {"KIDS000001": KIDS, "ADULT00001": ADULT}
    monkeypatch.setattr(tags, "fetch", lambda lang, asins: {a: desc[a] for a in asins if a in desc})
    yield c
    db.set_setting("placement_rules", "")
    config.save(c, {"ABS_LIBRARY_EN": None, "ABS_LIBRARY_DE": None, "LIBRARY_EN_ROOT": None, "ABS_LIBRARIES_MORE": None})
    for t in ("user", "session", "notification"):
        c.execute(f"DELETE FROM {t}")


def series(c, name, asin):
    sid = c.execute("INSERT INTO series(name, norm) VALUES(?, ?)", (name, name.lower())).lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?, 'en', ?, ?)", (sid, name, name.lower())).lastrowid
    c.execute("INSERT INTO book(edition_id, lang, asin, title, author, narrator, seq, owned) VALUES(?, 'en', ?, ?, 'C. S. Lewis', 'Jim Dale', 1, 0)",
              (eid, asin, f"{name} 1"))
    return sid


def lib_of(c, sid):
    return c.execute("SELECT library FROM edition WHERE series_id=?", (sid,)).fetchone()[0]


def test_bedingungen():
    feat = {"genre": {"Kinderhörbücher", "Fantasy & Magie"}, "tag": {"Cozy"}, "author": "cslewis", "narrator": "jimdale", "text": "narnia der löwe"}
    m = placement.matches
    assert m([{"field": "genre", "mode": "any", "values": ["Kinderhörbücher", "Jugendbücher"]}], feat)
    assert not m([{"field": "genre", "mode": "all", "values": ["Kinderhörbücher", "Jugendbücher"]}], feat)
    assert not m([{"field": "genre", "mode": "none", "values": ["Fantasy & Magie"]}], feat)
    assert m([{"field": "author", "mode": "any", "values": ["C.S. Lewis"]}, {"field": "narrator", "mode": "none", "values": ["Ray Porter"]}], feat)
    assert m([{"field": "text", "mode": "any", "values": ["Löwe"]}, {"field": "tag", "mode": "none", "values": ["Grimdark"]}], feat)
    assert not m([], feat)  # ohne Bedingungen passt eine Bibliothek nie von selbst
    assert placement.clean_conds([{"field": "genre", "mode": "any", "values": [" ", "A", "A"]}, {"field": "x", "mode": "any", "values": ["B"]},
                                  {"field": "tag", "mode": "all", "values": []}]) == [{"field": "genre", "mode": "any", "values": ["A"]}]


def test_merkmale_mit_allen_ebenen(libs):
    sid = series(libs, "Narnia", "KIDS000001")
    f = placement.features("en", sid)
    assert "Kinderhörbücher" in f["genre"] and "Fantasy & Magie" in f["genre"]  # oberste Ebene zählt mit (Kinder)
    assert "narnia" in f["text"] and "lewis" in f["author"]


def test_entscheid_und_ablage(libs):
    c = libs
    chef = auth.create("chef", "noch ein passwort", "admin")
    kid = {"field": "genre", "mode": "any", "values": ["Kinderhörbücher"]}
    placement.save({"order": ["lib-ya", "lib-kids"], "rules": {"lib-kids": [kid], "lib-ya": [kid], "lib-unbekannt": [kid]}})
    assert placement.load()["rules"].keys() == {"lib-kids", "lib-ya"}
    assert placement.ranked("en") == ["lib-ya", "lib-kids", "lib-main"]
    # mehrere passen: vorläufig die erste in der Rangfolge, Auswahl unter den passenden
    sid = series(c, "Narnia", "KIDS000001")
    choose = library.place(c, chef, "en", sid, None, ask=True)
    assert lib_of(c, sid) == "lib-ya" and [o["id"] for o in choose["options"]] == ["lib-ya", "lib-kids"]
    assert not c.execute("SELECT 1 FROM notification").fetchone()  # ein Administrator bekommt die Auswahl, keine Meldung
    # ein Benutzer wird nicht gefragt: Rangfolge, Meldung an die Administratoren
    uid = auth.create("kind", "noch ein passwort", "user")
    sid_u = series(c, "Narnia 3", "KIDS000001")
    assert library.place(c, uid, "en", sid_u, None, ask=True) is None and lib_of(c, sid_u) == "lib-ya"
    n = c.execute("SELECT user_id, body FROM notification WHERE kind='placement'").fetchall()
    assert [x["user_id"] for x in n] == [chef] and "Es passen mehrere Bibliotheken. Hinzugefügt von kind." in n[0]["body"]
    # genau eine passt: ohne Rückfrage
    placement.save({"order": [], "rules": {"lib-kids": [kid]}})
    sid2 = series(c, "Narnia 2", "KIDS000001")
    assert library.place(c, chef, "en", sid2, None, ask=True) is None and lib_of(c, sid2) == "lib-kids"
    # keine passt, automatisch hinzugefügt: Hauptbibliothek und Meldung mit allen Bibliotheken
    sid3 = series(c, "Cradle", "ADULT00001")
    assert library.place(c, chef, "en", sid3, None) is None and lib_of(c, sid3) == "lib-main"
    n = c.execute("SELECT kind, title, body, link FROM notification WHERE user_id=? AND link=?", (chef, f"/serie/{sid3}")).fetchone()
    assert n["kind"] == "placement" and "Keine Ablageregel passt" in n["body"] and n["link"] == f"/serie/{sid3}"
    # schon gewählt oder im Bestand: Regeln greifen nicht mehr
    assert library.place(c, chef, "en", sid3, None) is None


def test_ohne_regeln_wie_bisher(libs):
    c = libs
    chef = auth.create("chef", "noch ein passwort", "admin")
    sid = series(c, "Narnia", "KIDS000001")
    assert library.place(c, chef, "en", sid, None, ask=True) is None and lib_of(c, sid) is None


def test_nur_administratoren_aendern_die_bibliothek(libs):
    c = libs
    with TestClient(api.app) as admin, TestClient(api.app) as user:
        admin.post("/api/auth/password", json={"user": "max", "password": "ein langes passwort"})
        admin.post("/api/users", json={"name": "kind", "password": "noch ein passwort"})
        user.post("/api/auth/login", json={"user": "kind", "password": "noch ein passwort"})
        uid = c.execute("SELECT id FROM user WHERE name='kind'").fetchone()[0]
        c.execute("UPDATE user SET abs_user_id='abs-kind', abs_libs=? WHERE id=?", (json.dumps(["lib-kids", "lib-ya"]), uid))
        assert admin.put("/api/placement", json={"order": [], "rules": {"lib-kids": [{"field": "genre", "mode": "any", "values": ["Kinder"]}]}}).status_code == 200
        assert user.put("/api/placement", json={"order": [], "rules": {}}).status_code == 403
        r = admin.get("/api/placement").json()
        assert [x["id"] for x in r["libs"]] == ["lib-main", "lib-kids", "lib-ya"] and "lib-kids" in r["rules"]
        sid = series(c, "Cradle", "ADULT00001")
        c.execute("UPDATE edition SET library='lib-kids' WHERE series_id=?", (sid,))
        got = user.get(f"/api/series/{sid}/library").json()
        assert got[0]["library"] == "lib-kids" and got[0]["options"] == []  # Benutzer sehen die Bibliothek, ändern sie nicht
        assert user.post(f"/api/series/{sid}/library", json={"lang": "en", "library": "lib-ya"}).status_code == 403
        assert [o["id"] for o in admin.get(f"/api/series/{sid}/library").json()[0]["options"]] == ["lib-main", "lib-kids", "lib-ya"]
        assert admin.post(f"/api/series/{sid}/library", json={"lang": "en", "library": "lib-nix"}).status_code == 400
        assert admin.post(f"/api/series/{sid}/library", json={"lang": "en", "library": "lib-ya"}).status_code == 200
        assert lib_of(c, sid) == "lib-ya"
        c.execute("UPDATE book SET owned=1 WHERE edition_id IN (SELECT id FROM edition WHERE series_id=?)", (sid,))
        assert admin.post(f"/api/series/{sid}/library", json={"lang": "en", "library": "lib-kids"}).status_code == 409
        assert admin.get(f"/api/series/{sid}/library").json()[0]["locked"] is True


def test_vorschau_aus_dem_bestand(libs, monkeypatch):
    c = libs
    monkeypatch.setattr(abs_mod, "_client", lambda: None)
    from abw import librarytags
    monkeypatch.setattr(librarytags, "_cached", lambda lang, asins: {a: {"KIDS000001": KIDS, "ADULT00001": ADULT}[a] for a in asins})
    for name, asin in (("Narnia", "KIDS000001"), ("Cradle", "ADULT00001")):
        sid = series(c, name, asin)
        c.execute("UPDATE book SET owned=1 WHERE edition_id IN (SELECT id FROM edition WHERE series_id=?)", (sid,))
    assert placement.preview("en", [{"field": "genre", "mode": "any", "values": ["Kinderhörbücher"]}]) == 1
    assert placement.preview("en", [{"field": "genre", "mode": "none", "values": ["Kinderhörbücher"]}]) == 1
