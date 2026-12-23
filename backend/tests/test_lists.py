"""Mehrere Wiedergabelisten je Benutzer und ihr Abbild in Audiobookshelf."""
import httpx
import pytest
from fastapi.testclient import TestClient
from test_toread import _setup

from abw import api, db, listened, listmirror, lists, toread


@pytest.fixture
def base(monkeypatch):
    c, eid, ids, single = _setup()
    for t in ("playlist", "playlist_item", "playlist_abs", "playlist_note", "toread_skip"):
        c.execute(f"DELETE FROM {t}")
    c.execute("UPDATE book SET library='L1' WHERE edition_id=?", (eid,))
    c.execute("UPDATE book SET library='L2' WHERE id=?", (single,))
    yield c, eid, ids, single
    for t in ("playlist", "playlist_item", "playlist_abs", "playlist_note", "toread_skip", "user_progress"):
        c.execute(f"DELETE FROM {t}")


def _heard(c, bid, at, done=1, prog=1):
    c.execute("INSERT OR REPLACE INTO user_progress VALUES(1,?,?,?,?)", (bid, prog, done, at))


def test_alte_liste_wird_standardliste(base):
    c, eid, ids, single = base
    c.execute("DELETE FROM toread")
    c.execute("DELETE FROM setting WHERE key='mig:lists'")
    c.execute("INSERT INTO toread VALUES(1,'edition',?,2,'manual','2026-01-01')", (eid,))
    c.execute("INSERT INTO toread VALUES(1,'book',?,1,'auto','2026-01-02')", (single,))
    lists.migrate(c)
    lists.migrate(c)  # ein zweites Mal ändert nichts
    assert toread.keys(1, lists.std(1)) == [f"b{single}", f"e{eid}"]
    assert c.execute("SELECT COUNT(*) FROM playlist").fetchone()[0] == 1 and c.execute("SELECT COUNT(*) FROM toread").fetchone()[0] == 2


def test_listen_anlegen_aendern_loeschen(base):
    c, eid, ids, single = base
    cl = TestClient(api.app)
    first = cl.get("/api/lists").json()["lists"]
    assert len(first) == 1 and first[0]["std"] and first[0]["current"] and first[0]["name"] == ""
    assert cl.post("/api/lists", json={"name": "  "}).status_code == 400
    lid = cl.post("/api/lists", json={"name": "Zum  Einschlafen"}).json()["id"]
    x = next(x for x in cl.get("/api/lists").json()["lists"] if x["id"] == lid)
    assert x["name"] == "Zum Einschlafen" and x["keep"] and not x["std"] and x["mirror"]
    assert cl.post("/api/toread", json={"kind": "edition", "id": eid, "list": lid}).json() == {"added": True}
    assert toread.keys(1, lid) == [f"e{eid}"] and toread.keys(1, first[0]["id"]) == []
    assert cl.get(f"/api/toread?list={lid}").json()["next"][0]["vols_n"] == 3
    assert cl.patch(f"/api/lists/{lid}", json={"timed": True, "t_from": 24}).status_code == 400
    # Standardliste wechseln: genau eine bleibt, die alte bekommt einen eigenen Namen und lässt sich löschen
    assert cl.delete(f"/api/lists/{first[0]['id']}").status_code == 400
    got = cl.patch(f"/api/lists/{lid}", json={"std": True}).json()["lists"]
    assert [(x["id"], x["std"]) for x in got] == [(lid, True), (first[0]["id"], False)] and got[1]["name"] == "Meine Wiedergabeliste"
    assert len(cl.delete(f"/api/lists/{first[0]['id']}").json()["lists"]) == 1
    assert cl.get("/api/toread?list=99999").status_code == 404


def test_fremde_liste_ist_tabu(base):
    c, eid, ids, single = base
    other = lists.std(7)
    cl = TestClient(api.app)
    assert cl.get(f"/api/toread?list={other}").status_code == 404 and cl.patch(f"/api/lists/{other}", json={"name": "x"}).status_code == 404
    assert cl.delete(f"/api/lists/{other}").status_code == 404 and cl.post(f"/api/lists/{other}/play").status_code == 404
    assert cl.post("/api/toread", json={"kind": "edition", "id": eid, "list": other}).status_code == 404
    assert cl.put("/api/toread/order", json={"keys": [], "list_id": other}).status_code == 404
    assert cl.post(f"/api/toread/discover?list={other}", json={"asin": "B0SERIE001", "lang": "en"}).status_code == 404
    assert not c.execute("SELECT 1 FROM playlist_item WHERE list_id=?", (other,)).fetchone()


def test_gehoertes_behalten(base):
    c, eid, ids, single = base
    keep = lists.create(1, {"name": "Abends"})
    for lid in (None, keep):
        toread.add(1, "book", single, list_id=lid)
        toread.add(1, "edition", eid, list_id=lid)
    c.execute("DELETE FROM book WHERE id=?", (ids[3],))  # nur vorhandene Bände
    for n, b in enumerate([single, *ids[:3]]):
        _heard(c, b, f"2026-11-0{n + 1}T00:00:00+00:00")
    assert toread.overview(1, lists.std(1))["next"] == [] and toread.keys(1, lists.std(1)) == []
    o = toread.overview(1, keep)["next"]
    assert {x["key"] for x in o} == {f"b{single}", f"e{eid}"}
    serie = next(x for x in o if x["kind"] == "edition")
    assert serie["book"]["id"] == ids[0] and serie["vols_n"] == 3  # wieder von vorne
    _heard(c, ids[1], "2026-11-20T00:00:00+00:00", done=0, prog=0.3)
    assert toread.overview(1, keep)["next"][0]["book"]["id"] == ids[1]


def test_aktuell_ist_die_zuletzt_gehoerte_liste(base):
    c, eid, ids, single = base
    main, night = lists.std(1), lists.create(1, {"name": "Nacht", "timed": True, "t_from": 21, "t_to": 5})
    assert lists.current(1) == main
    toread.add(1, "edition", eid)
    toread.add(1, "book", single, list_id=night)
    lists.played(1, night)
    assert lists.current(1, 23) == night and lists.current(1, 4) == night
    assert lists.current(1, 5) == main and lists.current(1, 12) == main  # ausserhalb der Zeit
    _heard(c, ids[0], "2099-01-01T00:00:00+00:00", done=0, prog=0.2)  # danach anderswo aus der Standardliste gehört
    assert lists.current(1, 23) == main
    c.execute("DELETE FROM user_progress")
    _heard(c, single, "2099-01-01T00:00:00+00:00", done=0, prog=0.2)
    assert lists.current(1, 23) == night


def test_automatik_nur_wenn_auf_keiner_liste(base):
    c, eid, ids, single = base
    other = lists.create(1, {"name": "Zu zweit"})
    toread.add(1, "edition", eid, list_id=other)
    _heard(c, ids[0], "2026-11-19T00:00:00+00:00")
    assert toread.on_finished(c, 1, {ids[0]}) == 0 and toread.keys(1, lists.std(1)) == []
    # Von einer von zwei Listen genommen: keine Sperre; von der letzten genommen: Sperre
    toread.add(1, "edition", eid)
    toread.remove(1, "edition", eid, list_id=other)
    assert not c.execute("SELECT 1 FROM toread_skip").fetchone()
    toread.remove(1, "edition", eid, list_id=lists.std(1))
    assert c.execute("SELECT 1 FROM toread_skip").fetchone()


class Abs:
    """Audiobookshelf mit Playlists: verhält sich wie 3.0.0 (leere Playlists verschwinden, Reihenfolge nur mit allen Büchern)."""

    def __init__(self):
        self.pl, self.n, self.calls = {}, 0, []

    def out(self, p):
        return {**{k: v for k, v in p.items() if k != "ids"}, "items": [{"libraryItemId": i} for i in p["ids"]]}

    def handle(self, r):
        import json
        path, body = r.url.path, json.loads(r.content or b"{}")
        self.calls.append((r.method, path))
        ids = [x["libraryItemId"] for x in body.get("items", [])]
        if path == "/api/playlists":
            if r.method == "GET":
                return httpx.Response(200, json={"playlists": [self.out(p) for p in self.pl.values()]})
            self.n += 1
            p = self.pl[f"p{self.n}"] = {"id": f"p{self.n}", "name": body["name"], "libraryId": body["libraryId"], "ids": ids}
            return httpx.Response(200, json=self.out(p))
        pid = path.split("/")[3]
        if pid not in self.pl:
            return httpx.Response(404)
        p = self.pl[pid]
        if r.method == "DELETE":
            del self.pl[pid]
            return httpx.Response(200)
        if path.endswith("/batch/add"):
            p["ids"] += [i for i in ids if i not in p["ids"]]
        elif path.endswith("/batch/remove"):
            p["ids"] = [i for i in p["ids"] if i not in ids]
            if not p["ids"]:
                del self.pl[pid]
        elif r.method == "PATCH":
            p["name"] = body.get("name", p["name"])
            if ids:
                if sorted(ids) != sorted(p["ids"]):
                    return httpx.Response(400)
                p["ids"] = ids
        return httpx.Response(200, json=self.out(p))


def _sync(srv):
    with httpx.Client(base_url="http://abs", transport=httpx.MockTransport(srv.handle)) as http:
        return listmirror.sync_user(1, http)


def _ids(srv, lib):
    return [p["ids"] for p in srv.pl.values() if p["libraryId"] == lib]


def test_abbild_in_audiobookshelf(base):
    c, eid, ids, single = base
    srv = Abs()
    srv.pl["eigen"] = {"id": "eigen", "name": "Selbst gemacht", "libraryId": "L1", "ids": ["item3"]}
    toread.add(1, "edition", eid)
    toread.add(1, "book", single)
    assert _sync(srv) == (2, False)
    assert _ids(srv, "L1") == [["item3"], ["item1", "item2", "item3"]] and _ids(srv, "L2") == [["itemS"]]
    assert {p["name"] for p in srv.pl.values()} == {"Selbst gemacht", "Meine Wiedergabeliste"}
    srv.calls.clear()
    assert _sync(srv) == (0, False) and [m for m, _ in srv.calls] == ["GET"]  # nichts zu tun: nur gelesen
    # Band 2 verschwindet und kommt wieder: an der richtigen Stelle
    c.execute("UPDATE book SET owned=0 WHERE id=?", (ids[1],))
    srv.pl["p1"]["ids"] = ["item1", "item3"]  # Audiobookshelf nimmt ihn selbst heraus: keine Meldung
    assert _sync(srv)[1] is False
    c.execute("UPDATE book SET owned=1 WHERE id=?", (ids[1],))
    assert _sync(srv) == (1, False) and srv.pl["p1"]["ids"] == ["item1", "item2", "item3"]
    # Fertig gehört: fällt heraus
    _heard(c, ids[0], "2026-11-19T00:00:00+00:00")
    assert _sync(srv) == (1, False) and srv.pl["p1"]["ids"] == ["item2", "item3"]
    assert srv.pl["eigen"]["ids"] == ["item3"]


@pytest.mark.parametrize("change", ["order", "remove", "add", "name", "delete"])
def test_aenderung_in_audiobookshelf_wird_ueberschrieben_und_gemeldet(base, change):
    c, eid, ids, single = base
    srv = Abs()
    toread.add(1, "edition", eid)
    _sync(srv)
    p = srv.pl["p1"]
    {"order": lambda: p["ids"].reverse(), "remove": lambda: p["ids"].remove("item2"), "add": lambda: p["ids"].append("fremd"),
     "name": lambda: p.update(name="Anders"), "delete": lambda: srv.pl.clear()}[change]()
    assert _sync(srv) == (1, True)
    now = next(iter(srv.pl.values()))
    assert now["ids"] == ["item1", "item2", "item3"] and now["name"] == "Meine Wiedergabeliste"
    cl = TestClient(api.app)
    assert cl.get("/api/lists").json()["changed_outside"] is True
    assert cl.post("/api/lists/seen").json()["changed_outside"] is False
    assert _sync(srv) == (0, False)


def test_leere_geloeschte_und_abgeschaltete_listen_verschwinden_dort(base):
    c, eid, ids, single = base
    srv = Abs()
    lid = lists.create(1, {"name": "Zu zweit"})
    toread.add(1, "edition", eid, list_id=lid)
    _sync(srv)
    assert len(srv.pl) == 1
    lists.update(1, lid, {"mirror": False})
    assert _sync(srv) == (1, False) and not srv.pl
    lists.update(1, lid, {"mirror": True})
    _sync(srv)
    toread.remove(1, "edition", eid, list_id=lid)
    assert _sync(srv) == (1, False) and not srv.pl
    toread.add(1, "edition", eid, list_id=lid)
    _sync(srv)
    lists.delete(1, lid)
    assert _sync(srv) == (1, False) and not srv.pl and not c.execute("SELECT 1 FROM playlist_abs").fetchone()


def test_lauf_ueberspringt_konten_ohne_anmeldung_und_schalter(base, monkeypatch):
    c, eid, ids, single = base
    toread.add(1, "edition", eid)
    lists.std(2)
    srv = Abs()
    monkeypatch.setattr(listened, "status", lambda uid: {"can": uid == 1, "why": None})
    monkeypatch.setattr(listened, "_client_for", lambda uid: httpx.Client(base_url="http://abs", transport=httpx.MockTransport(srv.handle)))
    monkeypatch.setattr(listmirror, "_last_full", 0.0)
    listmirror._dirty.clear()
    db.set_setting("auto_abs_lists", "0")
    assert "ausgeschaltet" in listmirror.run() and not srv.calls
    db.set_setting("auto_abs_lists", "1")
    assert listmirror.run() == "1 Listen in Audiobookshelf angepasst, 1 Konten geprüft, 1 ohne gültige Anmeldung"
    assert api.USER_READ.match("/api/lists") and api.USER_WRITE.match("/api/lists/5/play") and api.USER_WRITE.match("/api/lists/seen")


def test_gemerkter_stand_gilt_nur_bis_zur_naechsten_aenderung(base):
    """Der Stand für eine Seite wird wiederverwendet, aber nie veraltet gezeigt."""
    c, eid, ids, single = base
    toread.add(1, "edition", eid)
    a = toread._ctx(1)
    assert toread._ctx(1) is a and toread.overview(1)["next"][0]["book"]["id"] == ids[0]
    _heard(c, ids[0], "2026-11-19T00:00:00+00:00")
    assert toread._ctx(1) is not a and toread.overview(1)["next"][0]["book"]["id"] == ids[1]


def test_geaenderte_liste_wird_sofort_uebertragen(base):
    """Die Aufgabe wartet nicht auf die nächste Runde, sondern wird geweckt."""
    from abw import tasks
    db.set_setting("auto_abs_lists", "1")
    tasks._wake["abs_lists"].clear()
    listmirror.touch(1)
    assert tasks._state["abs_lists"]["queued"] and tasks._wake["abs_lists"].is_set()
    tasks._state["abs_lists"]["queued"] = False
    tasks._wake["abs_lists"].clear()
    listmirror._dirty.clear()
