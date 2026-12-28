"""Lesung je Band: bevorzugter Sprecher, Wahl je Band, Sprecher korrigieren, Handimport mit anderer Ausgabe, eigene Hörprobe."""
import itertools

import pytest

from abw import abs as abs_mod
from abw import audible, config, db, editions, manual, player, restructure, search, voices

_n = itertools.count()
A, B = "Simon Vance", "Saul Reichlin"


def prod(asin, seq, title, narrator, minutes, **kw):
    return {"asin": asin, "title": title, "language": "english", "content_type": "Product", "format_type": "unabridged",
            "runtime_length_min": minutes, "authors": [{"name": "Stieg Autor"}], "narrators": [{"name": n} for n in narrator.split(", ") if n],
            "series": [{"asin": "B0SERIE001", "title": "Millenn", "sequence": seq}], "release_date": "2010-01-01", **kw}


PRODUCTS = [
    prod("B0VANCE001", "1", "Dragon Tattoo", A, 979), prod("B0REICH001", "1", "Dragon Tattoo", B, 1128),
    prod("B0VANCE002", "2", "Played with Fire", A, 1115), prod("B0REICH002", "2", "Played With Fire", B, 1249),
    prod("B0VANCE022", "2", "Played with Fire", A, 1113),  # dieselbe Aufnahme unter zweiter Nummer
    prod("B0VANCE003", "3", "Hornets Nest", A, 1217), prod("B0REICH003", "3", "Hornets Nest", B, 1506),
    prod("B0LEER0004", "4", "Spiders Web", "", 0), prod("B0VANCE004", "4", "Spiders Web", A, 803),
]


def fake_get(lang, path, **kw):
    if path.endswith("/B0SERIE001"):
        return {"product": {"title": "Millenn", "relationships": [
            {"asin": p["asin"], "sequence": p["series"][0]["sequence"], "relationship_to_product": "child"} for p in PRODUCTS]}}
    if "asins" in kw:
        return {"products": [p for p in PRODUCTS if p["asin"] in kw["asins"].split(",")]}
    if "title" in kw or "keywords" in kw:
        return {"products": [p for p in PRODUCTS if p["title"].lower() == (kw.get("title") or "").lower()]}
    return {}


@pytest.fixture
def world(monkeypatch):
    db.init()
    c = db.conn()
    for t in ("download", "book", "edition", "series", "volume_pick", "watchlist", "asin_check", "cache", "book_search"):
        c.execute(f"DELETE FROM {t}")
    monkeypatch.setattr(audible, "_get", fake_get)
    monkeypatch.setattr("abw.tasks.request", lambda key: None)
    sid = c.execute("INSERT INTO series(name, norm) VALUES('Millenn', 'millenn')").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm, audible_asin, link_source) VALUES(?,'en','Millenn','millenn','B0SERIE001','added')", (sid,)).lastrowid
    return c, sid, eid


def own(c, eid, seq, title, narrator, asin, minutes=1000, path=None):
    return c.execute("INSERT INTO book(edition_id, lang, asin, title, author, narrator, sequence, seq, owned, abs_item_id, runtime_min, rel_path, size)"
                     " VALUES(?,'en',?,?,'Stieg Autor',?,?,?,1,?,?,?,5)",
                     (eid, asin, title, narrator, str(seq), float(seq), f"li_ed{next(_n)}", minutes, path)).lastrowid


def missing(c, eid):
    return {r["seq"]: r["asin"] for r in c.execute("SELECT seq, asin FROM book WHERE edition_id=? AND owned=0", (eid,))}


def test_ohne_bestand_wie_bisher_die_laengste(world):
    c, _, eid = world
    assert audible.sync_edition(eid) == "ok"
    assert missing(c, eid)[2.0] == "B0REICH002"


def test_mehrheit_im_bestand_bestimmt_fehlende_baende(world):
    c, sid, eid = world
    own(c, eid, 1, "Dragon Tattoo", A, "B0VANCE001")
    audible.sync_edition(eid)
    assert missing(c, eid) == {2.0: "B0VANCE002", 3.0: "B0VANCE003", 4.0: "B0VANCE004"}
    own(c, eid, 5, "Fünf", B, "B0REICH005")  # Gleichstand: keine Mehrheit
    assert editions.majority(c, eid) is None


def test_feste_regel_und_wahl_je_band_ueberleben_den_abgleich(world):
    c, sid, eid = world
    own(c, eid, 1, "Dragon Tattoo", A, "B0VANCE001")
    audible.sync_edition(eid)
    ids = {r["seq"]: r["id"] for r in c.execute("SELECT id, seq FROM book WHERE edition_id=?", (eid,))}
    assert editions.set_rule(sid, eid, B) == "Gespeichert, 2 fehlende Bände umgestellt"
    assert missing(c, eid) == {2.0: "B0REICH002", 3.0: "B0REICH003", 4.0: "B0VANCE004"}  # Band 4 gibt es nur von A
    editions.choose(ids[3.0], "B0VANCE003")
    audible.sync_edition(eid)
    assert missing(c, eid)[3.0] == "B0VANCE003" and missing(c, eid)[2.0] == "B0REICH002"
    assert {r["seq"]: r["id"] for r in c.execute("SELECT id, seq FROM book WHERE edition_id=?", (eid,))} == ids  # Einträge bleiben dieselben
    o = editions.overview(sid, eid)
    v3 = next(v for v in o["volumes"] if v["sequence"] == "3")
    assert v3["picked"] and v3["current"] == "B0VANCE003" and [x["narrator"] for x in v3["versions"]] == [B, A]
    assert o["rule"]["narrator"] == B and set(o["rule"]["options"]) == {A, B}
    editions.unpick(ids[3.0])
    assert missing(c, eid)[3.0] == "B0REICH003"


def test_laufender_download_behaelt_seine_ausgabe(world):
    c, sid, eid = world
    audible.sync_edition(eid)
    bid = c.execute("SELECT id FROM book WHERE edition_id=? AND seq=2", (eid,)).fetchone()[0]
    c.execute("INSERT INTO download(book_id, source, release_title, marker, state, created, updated) VALUES(?,'usenet','x','abw-l','downloading','2026','2026')", (bid,))
    editions.set_rule(sid, eid, A)
    assert missing(c, eid)[2.0] == "B0REICH002" and missing(c, eid)[3.0] == "B0VANCE003"
    with pytest.raises(ValueError):
        editions.choose(bid, "B0VANCE002")


def test_gleiche_aufnahme_nur_einmal_und_leere_eintraege_nicht(world):
    c, sid, eid = world
    audible.sync_edition(eid)
    vols = {v["sequence"]: v for v in editions.overview(sid, eid)["volumes"]}
    assert len(vols["2"]["versions"]) == 2 and [x["asin"] for x in vols["4"]["versions"]] == ["B0VANCE004"]


def test_suche_kennt_gewaehlten_und_andere_sprecher(world):
    c, sid, eid = world
    audible.sync_edition(eid)
    bid = c.execute("SELECT id FROM book WHERE edition_id=? AND seq=2", (eid,)).fetchone()[0]
    assert not search.book_ctx(bid)[0].get("want_narr")  # ohne ausdrückliche Wahl wie bisher
    editions.set_rule(sid, eid, A)
    ctx = search.book_ctx(bid)[0]
    assert ctx["want_narr"] == A and ctx["other_narrs"] == [B]


class FakeAbs:
    def __init__(self):
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def _r(self, data):
        return type("R", (), {"status_code": 200, "headers": {}, "content": b"", "raise_for_status": lambda s: s, "json": lambda s: data})()

    def get(self, path, **kw):
        return self._r({"media": {"metadata": {"title": "Played with Fire", "asin": "B0VANCE002", "narrators": [A],
                                               "series": [{"id": "s", "name": "Millenn", "sequence": "2"}]}, "tags": []}})

    def post(self, path, json=None, **kw):
        self.calls.append(("post", path, json))
        return self._r({"updated": True})

    def patch(self, path, json=None, **kw):
        self.calls.append(("patch", path, json))
        return self._r({})


def test_sprecher_korrigieren(world, monkeypatch):
    c, sid, eid = world
    own(c, eid, 1, "Dragon Tattoo", B, "B0REICH001")
    bid = own(c, eid, 2, "Played with Fire", A, "B0VANCE002", minutes=1250, path="irgendwo/anders")
    fake = FakeAbs()
    monkeypatch.setattr(abs_mod, "_client", lambda: fake)
    monkeypatch.setattr(restructure, "move", lambda i: pytest.fail("Ordner lag nicht nach dem Schema und bleibt"))
    v = editions.for_book(bid)
    assert v["current"] == "B0VANCE002" and v["versions"][0]["asin"] == "B0REICH002" and v["versions"][0]["fits"] and not v["versions"][1]["fits"]
    text = editions.choose(bid, "B0REICH002")
    assert text == f"Fassung von {B} übernommen. Der Ordner behält seinen Namen, siehe Ordnerprüfung"
    b = c.execute("SELECT * FROM book WHERE id=?", (bid,)).fetchone()
    assert (b["asin"], b["narrator"], b["audible_min"], b["owned"]) == ("B0REICH002", B, 1249, 1)
    last = fake.calls[-1]
    assert last[0] == "patch" and last[2]["metadata"]["narrators"] == [B] and last[2]["metadata"]["series"] == [{"name": "Millenn", "sequence": "2"}]
    assert c.execute("SELECT state FROM asin_check WHERE book_id=?", (bid,)).fetchone()[0] == "kept"  # Abgleich meldet es nicht
    assert c.execute("SELECT kind FROM change_batch ORDER BY id DESC LIMIT 1").fetchone()[0] == "asin"  # lässt sich zurücksetzen
    audible.sync_edition(eid)
    assert 2.0 not in missing(c, eid)
    with pytest.raises(ValueError):
        editions.choose(bid, "B0VANCE003")  # anderer Band


def test_ordner_nach_schema_zieht_mit_um(world, monkeypatch):
    c, _, eid = world
    bid = own(c, eid, 2, "Played with Fire", A, "B0VANCE002")
    book = dict(c.execute("SELECT b.*, 'Millenn' series FROM book b WHERE id=?", (bid,)).fetchone())
    c.execute("UPDATE book SET rel_path=? WHERE id=?", (restructure.want_rel(book), bid))
    moved = []
    monkeypatch.setattr(abs_mod, "_client", FakeAbs)
    monkeypatch.setattr(restructure, "move", moved.append)
    monkeypatch.setattr(config, "IMPORT_ENABLED", True)
    PRODUCTS.append(prod("B0NEUTIT02", "2", "Played with Fire", "Karl Neu", 1300, subtitle=None))
    try:
        text = editions.correct(c, book, {**audible.brief(PRODUCTS[-1], "en"), "title": "Ganz anderer Titel"})
    finally:
        PRODUCTS.pop()
    assert moved == [bid] and text == "Fassung von Karl Neu übernommen, Ordner umbenannt"


def test_handimport_fragt_bei_anderer_lesung(world, monkeypatch):
    c, sid, eid = world
    own(c, eid, 1, "Dragon Tattoo", A, "B0VANCE001")
    audible.sync_edition(eid)
    started = []
    monkeypatch.setattr(manual, "start", lambda path, bid: started.append(bid) or {"running": True, "text": "Kopiert"})
    item = {"asin": "B0REICH002", "lang": "en", "title": "Played With Fire"}
    r = manual.create("/x", item, 1)
    assert not started and r["choose"]["narrator"] == A and r["choose"]["new_narrator"] == B and not r["choose"]["owned"]
    manual.create("/x", item, 1, "pref")
    bid = c.execute("SELECT id FROM book WHERE edition_id=? AND seq=2", (eid,)).fetchone()[0]
    assert started == [bid] and missing(c, eid)[2.0] == "B0REICH002"
    assert c.execute("SELECT pref_narr FROM edition WHERE id=?", (eid,)).fetchone()[0] == B
    audible.sync_edition(eid)
    assert missing(c, eid)[3.0] == "B0REICH003"


def test_handimport_vorhandener_band_behaelt_seine_angaben(world, monkeypatch):
    c, _, eid = world
    bid = own(c, eid, 1, "Dragon Tattoo", A, "B0VANCE001")
    started = []
    monkeypatch.setattr(manual, "start", lambda path, b, edition=None: started.append((b, edition["asin"])) or {})
    item = {"asin": "B0REICH001", "lang": "en", "title": "Dragon Tattoo"}
    assert manual.create("/x", item, 1)["choose"]["owned"]
    manual.create("/x", item, 1, "band")
    assert started == [(bid, "B0REICH001")] and c.execute("SELECT asin FROM book WHERE id=?", (bid,)).fetchone()[0] == "B0VANCE001"


def test_handimport_suche_zeigt_andere_lesungen(world):
    hit = {**audible.brief(PRODUCTS[2], "en")}
    out = editions.with_siblings([hit])
    assert [x["asin"] for x in out] == ["B0VANCE002", "B0REICH002"] and out[1]["lang"] == "en"


def test_hoerprobe_beginnt_nach_dem_intro():
    ch = lambda *t: [{"start": a, "end": b} for a, b in zip(t, t[1:])]
    assert player._sample_start({"duration": 9000, "chapters": ch(0, 900, 2000, 9000)}) == 900
    assert player._sample_start({"duration": 9000, "chapters": ch(0, 20, 45, 1200, 9000)}) == 45  # Ansage und Widmung übersprungen
    assert player._sample_start({"duration": 9000, "chapters": []}) == 600
    assert player._sample_start({"duration": 1000, "chapters": ch(0, 1000)}) == 100


def test_stimme_nennt_gehoerte_serien(world):
    c, sid, eid = world
    c.execute("DELETE FROM user_progress")
    one = own(c, eid, 1, "Dragon Tattoo", A, "B0VANCE001")
    solo = c.execute("INSERT INTO book(lang, title, narrator, owned, abs_item_id) VALUES('en','Einzeln',?,1,'li_solo8')", (A,)).lastrowid
    for i, b in enumerate((one, solo)):
        c.execute("INSERT INTO user_progress(user_id, book_id, progress, finished, updated) VALUES(77,?,1,1,?)", (b, f"2026-12-0{i + 1}"))
    v = next(x for x in voices.overview(77)["open"] if x["name"] == A)
    assert v["heard"] == [{"name": "Millenn", "series_id": sid}, {"name": "Einzeln", "series_id": None}] and v["sample"] in (one, solo)
