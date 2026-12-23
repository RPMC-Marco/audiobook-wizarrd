"""Vorschläge je Wiedergabeliste (abw/listfit.py)."""
import pytest
from fastapi.testclient import TestClient
from test_toread import _setup

from abw import api, audible, foryou, listfit, listmirror, lists, tags, toread

TABLES = ("playlist", "playlist_item", "playlist_heard", "playlist_dismiss", "toread_skip", "user_progress")


def _sim(asin, series, author="Andere", **kw):
    return {"asin": asin, "lang": "en", "title": series + " 1", "subtitle": None, "author": author, "narrator": "N", "series": series, "sequence": "1",
            "series_asin": "S" + asin[1:], "release_date": "2020-01-01", "runtime_min": 600, "cover_url": None, "language": "english",
            "rating": 4.6, "ratings": 900, "genres": ["Fantasy"], **kw}


@pytest.fixture
def base(monkeypatch):
    c, eid, ids, single = _setup()
    for t in TABLES:
        c.execute(f"DELETE FROM {t}")
    sims = {"B0SERIE001": [_sim("B0NEU00001", "Neuland"), _sim("B0ANDERE01", "Drachenhort (Sonderausgabe)")], "B0EINZEL01": [_sim("B0NEU00002", "Krimi")]}
    monkeypatch.setattr(audible, "similar", lambda lang, asin: sims.get(asin, []))
    monkeypatch.setattr(audible, "book_genres", lambda lang, asins: {a: ["Fantasy"] for a in asins})
    monkeypatch.setattr(tags, "of_books", lambda lang, asins, use_summary=True: {a: set() for a in asins})
    monkeypatch.setattr(tags, "fetch", lambda lang, asins: {a: {"ladders": [["SF & F", "Fantasy"]]} for a in asins})
    monkeypatch.setattr(foryou, "series_info", lambda lang, asin: None)
    c.execute("UPDATE book SET title='Drachenhort Band ' || sequence, author='Autorin' WHERE edition_id=?", (eid,))
    c.execute("UPDATE book SET title='Einzelstück', author='Autorin' WHERE id=?", (single,))
    c.execute("UPDATE edition SET name='Drachenhort' WHERE id=?", (eid,))
    listfit._done.clear()
    yield c, eid, ids, single, lists.create(1, {"name": "Zu zweit"})
    for t in TABLES:
        c.execute(f"DELETE FROM {t}")


def test_vorschlaege_nur_aus_dieser_liste(base):
    c, eid, ids, single, lid = base
    assert listfit.suggestions(1, lid) == {"based_on": [], "own": [], "new": []}
    toread.add(1, "edition", eid, list_id=lid)
    r = listfit.suggestions(1, lid)
    # andere Ausgaben derselben Geschichte fallen weg, was zur Einzelausgabe passt, gehört nicht hierher
    assert r["based_on"] == ["Drachenhort"] and [x["asin"] for x in r["new"]] == ["B0NEU00001"] and r["new"][0]["because"] == ["Drachenhort"]
    # aus der Bibliothek: gleiches Genre, gleiche Autorin, noch nicht gehört
    assert [x["asin"] for x in r["own"]] == ["B0EINZEL01"] and r["own"][0]["in_library"]
    c.execute("INSERT INTO user_progress VALUES(1,?,1,1,'2026-12-01T00:00:00+00:00')", (single,))
    assert listfit.suggestions(1, lid)["own"] == []


def test_ablehnen_gilt_nur_fuer_die_liste_und_annehmen_setzt_darauf(base):
    c, eid, ids, single, lid = base
    toread.add(1, "edition", eid, list_id=lid)
    client = TestClient(api.app)
    url = f"/api/lists/{lid}/suggest"
    new = client.get(url).json()["new"][0]
    assert client.post(url, json={**new, "action": "no"}).json() == {"ok": True}
    assert client.get(url).json()["new"] == [] and not c.execute("SELECT 1 FROM toread_pick_dismiss").fetchone()
    own = client.get(url).json()["own"][0]
    assert client.post(url, json={**own, "action": "top"}).json()["ok"]
    assert toread.keys(1, lid) == [f"b{single}", f"e{eid}"]
    assert client.get("/api/lists/99999/suggest").status_code == 404
    lists.delete(1, lid)
    assert not c.execute("SELECT 1 FROM playlist_dismiss").fetchone()


def test_von_der_liste_gehoertes_zaehlt_auch_ohne_eintrag(base):
    c, eid, ids, single, lid = base
    toread.add(1, "edition", eid, list_id=lid)
    c.execute("INSERT INTO user_progress VALUES(1,?,1,1,'2026-12-01T00:00:00+00:00')", (ids[0],))
    toread.on_finished(c, 1, {ids[0]})
    assert [tuple(r) for r in c.execute("SELECT list_id, book_id FROM playlist_heard")] == [(lid, ids[0])]
    c.execute("DELETE FROM playlist_item")
    assert listfit.suggestions(1, lid)["based_on"] == ["Drachenhort"]
    # der weitere Band wird auf dieser Liste vorgeschlagen, nicht auf der Standardliste
    assert [x["key"] for x in toread.overview(1, lid)["suggested"]] == [f"e{eid}"]
    c.execute("INSERT OR REPLACE INTO rating(user_id, book_id, stars, updated) VALUES(1,?,5,'2026-12-01')", (ids[0],))
    assert toread.overview(1, lists.std(1))["suggested"] == []


def test_wer_gerade_geaendert_hat_wird_zuerst_abgeglichen(base, monkeypatch):
    c = base[0]
    lists.std(2), lists.std(3)
    order = []

    def status(uid):
        order.append(uid)
        if len(order) == 1:
            listmirror._dirty.add(3)  # Änderung mitten im Durchgang
        return {"can": False}
    monkeypatch.setattr(listmirror.listened, "status", status)
    monkeypatch.setattr(listmirror, "_last_full", 0.0)
    listmirror._dirty.clear()
    listmirror._dirty.add(2)
    listmirror.run()
    assert order == [2, 3, 1] and not listmirror._dirty


def _namen():
    return {s["name"] for s in foryou.sources(1)}


def test_entdecken_laesst_weg_was_nur_ueber_andere_listen_lief(base):
    c, eid, ids, single, lid = base
    toread.add(1, "edition", eid, list_id=lid)
    c.execute("INSERT INTO user_progress VALUES(1,?,1,1,'2099-12-01T00:00:00+00:00')", (ids[0],))
    c.execute("INSERT INTO user_progress VALUES(1,?,1,1,'2099-12-01T00:00:00+00:00')", (single,))
    assert _namen() == {"Drachenhort", "Einzelstück"}
    toread.on_finished(c, 1, {ids[0], single})
    assert lists.elsewhere(1) == {ids[0]} and _namen() == {"Einzelstück"}
    # auch der angefangene zweite Band zählt nicht, weder dafür noch als abgebrochen
    c.execute("INSERT INTO user_progress VALUES(1,?,0.3,0,'2099-12-02T00:00:00+00:00')", (ids[1],))
    assert lists.elsewhere(1) == {ids[0], ids[1]}
    # die Liste selbst rechnet weiter damit
    assert listfit.suggestions(1, lid)["based_on"] == ["Drachenhort"]
    # gelöscht: bleibt trotzdem draussen, auch wenn ein anderer Benutzer dasselbe Buch so gehört hat
    c.execute("INSERT INTO playlist_heard VALUES(-2,2,?,'2026-12-01')", (ids[0],))
    lists.delete(1, lid)
    assert lists.elsewhere(1) == {ids[0]} and lists.elsewhere(2) == {ids[0]}


def test_entdecken_zaehlt_was_auch_auf_der_standardliste_steht_oder_vorher_begonnen_wurde(base):
    c, eid, ids, single, lid = base
    c.execute("INSERT INTO user_progress VALUES(1,?,0.5,0,'2020-01-01T00:00:00+00:00')", (ids[0],))
    toread.add(1, "edition", eid, list_id=lid)
    assert lists.elsewhere(1) == set()  # begonnen, bevor die Serie auf die Liste kam
    c.execute("UPDATE user_progress SET updated='2099-12-01T00:00:00+00:00'")
    assert lists.elsewhere(1) == {ids[0]}
    toread.add(1, "edition", eid, list_id=lists.std(1))
    assert lists.elsewhere(1) == set()
    # wird die andere Liste zur Standardliste, zählt ihr Gehörtes
    c.execute("INSERT INTO playlist_heard VALUES(?,1,?,'2026-12-01')", (lid, single))
    assert lists.elsewhere(1) == {single}
    lists.update(1, lid, {"std": True})
    assert lists.elsewhere(1) == set()
