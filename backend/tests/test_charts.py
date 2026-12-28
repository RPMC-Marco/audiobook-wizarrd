"""Toplisten: Audibles Charts-Seiten, Ersatzliste, Goodreads und Audie Awards (Diskussion #56)."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from abw import api, audible, charts, db

SF = "18580606011"


def prod(asin, title, votes=100, author="A Autor", language="english", released="2024-01-01"):
    return {"asin": asin, "title": title, "language": language, "authors": [{"name": author}], "release_date": released,
            "rating": {"overall_distribution": {"average_rating": 4.5, "num_ratings": votes}}}


@pytest.fixture
def netz(monkeypatch):
    db.init()
    db.conn().execute("DELETE FROM cache")
    charts._down.clear()
    pages, catalog = {}, []
    asked = []

    def page(url):
        asked.append(url)
        got = pages.get(url.split("://", 1)[1])
        if isinstance(got, Exception):
            raise got
        return got

    def get(lang, path, **p):
        if path.endswith("/categories"):
            return {"categories": [{"id": SF, "name": "Science Fiction & Fantasy"}]}
        if "asins" in p:
            want = p["asins"].split(",")
            return {"products": [x for x in catalog if x["asin"] in want]}
        return {"products": catalog if not p.get("page") else []}
    monkeypatch.setattr(charts, "_page", page)
    monkeypatch.setattr(audible, "_get", get)
    yield pages, catalog, asked
    db.conn().execute("DELETE FROM cache")


def row(asin):
    return f'<li id="product-list-item-{asin}">'


def test_bestseller_in_der_reihenfolge_der_seite(netz):
    pages, catalog, asked = netz
    catalog += [prod("B000000001", "Eins"), prod("B000000002", "Zwei"), prod("B000000003", "Fremd", language="german")]
    pages["www.audible.com/charts/best"] = row("B000000002") + row("B000000003") + row("B000000001") + row("B000000002")
    out = charts.get("bestseller", "en")
    assert [i["title"] for i in out["items"]] == ["Zwei", "Eins"] and not out["fallback"]
    assert [c["key"] for c in out["categories"]] == ["", SF]
    charts.get("bestseller", "en")
    assert len(asked) == 1  # zwischengespeichert


def test_genre_braucht_die_adresse_von_der_uebersicht(netz):
    pages, catalog, _ = netz
    catalog += [prod("B000000001", "Eins"), prod("B000000002", "Zwei")]
    pages["www.audible.com/charts/best"] = f'<a href="/charts/best/sf-audiobooks/{SF}?ref=x">' + row("B000000001")
    pages[f"www.audible.com/charts/best/sf-audiobooks/{SF}"] = row("B000000002")
    assert [i["title"] for i in charts.get("bestseller", "en", SF)["items"]] == ["Zwei"]
    pages["www.audible.com/charts/most-listened"] = f'<a href="/charts/sf-audiobooks/{SF}?ref=x">'
    pages[f"www.audible.com/charts/sf-audiobooks/{SF}"] = row("B000000001")
    assert [i["title"] for i in charts.get("gehoert", "en", SF)["items"]] == ["Eins"]


def test_ersatz_ohne_kaum_bewertete_und_letzte_liste_zuerst(netz, monkeypatch):
    pages, catalog, _ = netz
    catalog += [prod("B000000001", "Beliebt", 500), prod("B000000002", "Unbekannt", 3), prod("B000000003", "Angekündigt", 500, released="2200-01-01")]
    pages["www.audible.com/charts/best"] = RuntimeError("503")
    out = charts.get("bestseller", "en")
    assert out["fallback"] and [i["title"] for i in out["items"]] == ["Beliebt"]
    # Seite antwortet wieder, später noch eine Störung: die letzte echte Liste geht vor
    charts._down.clear()
    pages["www.audible.com/charts/best"] = row("B000000002")
    assert not charts.get("bestseller", "en")["fallback"]
    db.conn().execute("DELETE FROM cache WHERE key='charts:bestseller:en::'")
    pages["www.audible.com/charts/best"] = RuntimeError("503")
    out = charts.get("bestseller", "en")
    assert not out["fallback"] and [i["title"] for i in out["items"]] == ["Unbekannt"]


def test_neu_erschienen_nur_die_letzten_wochen(netz):
    _, catalog, _ = netz
    day = lambda n: (date.today() - timedelta(days=n)).isoformat()
    catalog += [prod("B000000001", "Alt", released=day(200)), prod("B000000002", "Neu", 0, released=day(5)),
                prod("B000000003", "Neuer", 0, released=day(1)), prod("B000000004", "Kommt", released=day(-5))]
    assert [i["title"] for i in charts.get("neu", "en")["items"]] == ["Neuer", "Neu"]


def test_goodreads_kategorie_folgt_dem_jahr(netz):
    pages, catalog, _ = netz
    pages["www.goodreads.com/choiceawards/best-books-2025"] = 'choiceawards/readers-favorite-ya-fiction-books-2025" choiceawards/readers-favorite-fiction-books-2025"'
    pages["www.goodreads.com/choiceawards/best-books-2015"] = ('choiceawards/best-books-2014" choiceawards/best-fiction-books-2015"'
                                                              ' choiceawards/best-young-adult-fiction-books-2015"')
    entry = "<div class='answerWrapper'><a><img alt=\"x\" title=\"{} by {}\" src=\"y\" /></a></div>"
    pages["www.goodreads.com/choiceawards/best-young-adult-fiction-books-2015"] = (
        entry.format("Stand by Me", "Zoë  Muster") + entry.format("Fehlt", "Niemand") + entry.format("Zweiter", "B Muster"))
    catalog += [prod("B000000001", "Stand by Me: A Novel", 5, "Zoe Muster"), prod("B000000002", "Stand by Me", 900, "Anna Anders"),
                prod("B000000003", "Zweiter", 7, "B. Muster")]
    out = charts.get("goodreads", "en", "readers-favorite-ya-fiction-books-2025", 2015)
    assert out["category"] == "best-young-adult-fiction-books-2015" and out["year"] == 2015
    assert [(i["asin"], i["award"]) for i in out["items"]] == [("B000000001", "won"), ("B000000003", "nominated")]


def test_audie_seite():
    html = """<p>FANTASY WINNER</p><p>The First</p><p>(<a>Audio</a>)</p><p>By Ann Author, translated by X</p><p>Narrated by N</p><p>Published by P</p>
      <p>AudioFile Review</p><p>FANTASY FINALISTS</p><p>FINDING ME</p><p>Written and narrated by Viola Davis</p><p>Published by P</p>
      <p>Two</p><p>by B One and B Two, narrated by N, published by P</p>
      <p>BEST FICTION NARRATOR WINNER</p><p>Julia Whelan</p><p>(</p><p>Audio</p><p>)</p><p>for</p><p>The Women</p><p>By Kristin Hannah</p><p>Published by M</p>"""
    assert [(e["cat"], e["title"], e["authors"], e["award"]) for e in charts.audie_entries(html)] == [
        ("Fantasy", "The First", ["Ann Author"], "won"), ("Fantasy", "FINDING ME", ["Viola Davis"], "nominated"),
        ("Fantasy", "Two", ["B One", "B Two"], "nominated"), ("Best Fiction Narrator", "The Women", ["Kristin Hannah"], "won")]


def test_preis_gilt_der_lesung(netz):
    _, catalog, _ = netz
    catalog += [{**prod("B000000001", "Outlander", 80000), "narrators": [{"name": "Davina Porter"}]},
                {**prod("B000000002", "Outlander", 900), "narrators": [{"name": "Kristin Atherton"}]}]
    entry = charts.audie_entries("<p>ROMANCE WINNER</p><p>Outlander</p><p>By A Autor</p><p>Narrated by Kristin Atherton</p><p>Published by P</p>")
    assert [i["asin"] for i in charts._match(entry)] == ["B000000002"]
    assert charts._find("Outlander", ["A Autor"])["asin"] == "B000000001"


def test_endpunkt(netz):
    pages, catalog, _ = netz
    catalog.append(prod("B000000001", "Eins"))
    pages["www.audible.com/charts/best"] = row("B000000001")
    db.conn().execute("DELETE FROM user")  # ohne Konten braucht es keine Anmeldung
    client = TestClient(api.app)
    r = client.get("/api/discover/charts", params={"kind": "bestseller", "lang": "en"})
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["items"][0]["title"] == "Eins" and "in_library" in got["items"][0]
    assert client.get("/api/discover/charts", params={"kind": "gehoert", "lang": "de"}).status_code == 404
    assert client.get("/api/discover/charts", params={"kind": "x", "lang": "en"}).status_code == 404
