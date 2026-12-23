"""Sprecher bewerten: wann gefragt wird, Wertung unabhängig vom Buch, beliebte Sprecher, Hörprobe."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from abw import api, audible, db, voices

NOW = datetime.now(timezone.utc)


@pytest.fixture
def c(monkeypatch):
    db.init()
    c = db.conn()
    for t in ("narrator_rating", "narrator_ask", "rating", "user_progress", "follow", "book", "edition", "series", "cache"):
        c.execute(f"DELETE FROM {t}")
    monkeypatch.setattr(audible, "_get", lambda *a, **k: {})
    monkeypatch.setattr(api.tasks, "request", lambda *a, **k: None)
    return c


def series(c, name, n, narrator="Stimme A", start=1, eid=None, drama=0, owned=1, date=None):
    if eid is None:
        sid = c.execute("INSERT INTO series(name, norm) VALUES(?,?)", (name, db.norm(name))).lastrowid
        eid = c.execute("INSERT INTO edition(series_id, lang, name, norm, drama, audible_asin) VALUES(?,'en',?,?,?,?)",
                        (sid, name, db.norm(name), drama, f"S{name}")).lastrowid
    ids = [c.execute("INSERT INTO book(edition_id, lang, title, asin, author, narrator, sequence, seq, owned, release_date) VALUES(?,'en',?,?,'Ann Author',?,?,?,?,?)",
                     (eid, f"{name} {i}", f"{name[:6]:X<6}{i:04d}".upper(), narrator, str(i), float(i), owned, date)).lastrowid for i in range(start, start + n)]
    return eid, ids


def hear(c, bid, stars=4):
    """Buch fertig hören und jede fällige Frage beantworten. Liefert, wonach gefragt wurde."""
    asked = voices.due(1, bid)
    c.execute("INSERT OR REPLACE INTO user_progress VALUES(1,?,1,1,?)", (bid, NOW.isoformat()))
    for q in asked:
        voices.answer(1, q["name"], stars=stars, book_id=bid)
    assert voices.due(1, bid) == []  # dieselbe Frage kommt kein zweites Mal
    return [q["name"] for q in asked]


def test_erste_serie_zweimal_weitere_serien_einmal_hoechstens_viermal(c):
    A = ["Stimme A"]
    _, one = series(c, "Eins", 3)
    assert [hear(c, b) for b in one] == [A, [], A]  # erstes Buch und letzter Band
    _, more = series(c, "Eins", 7, start=4, eid=c.execute("SELECT edition_id FROM book WHERE id=?", (one[0],)).fetchone()[0])
    assert [hear(c, b) for b in more] == [[]] * 7  # neue Bände: je Serie höchstens zweimal
    _, two = series(c, "Zwei", 3)
    assert [hear(c, b) for b in two] == [A, [], []]
    _, three = series(c, "Drei", 2)
    assert voices.due(1, three[0])[0]["last"] is True and voices.due(1, three[0])[0]["asks"] == 3
    assert [hear(c, b) for b in three] == [A, []]
    _, four = series(c, "Vier", 2)
    assert [hear(c, b) for b in four] == [[], []]


def test_erster_band_war_der_letzte_dann_erst_nach_fuenf_neuen(c):
    eid, one = series(c, "Neu", 1)
    assert hear(c, one[0]) == ["Stimme A"]
    got = []
    for i in range(2, 9):
        _, ids = series(c, "Neu", 1, start=i, eid=eid)
        got.append(bool(hear(c, ids[0])))
    assert got == [False, False, False, False, True, False, False]


def test_angekuendigter_band_zaehlt_noch_nicht_als_letzter(c):
    eid, ids = series(c, "Lauf", 2)
    series(c, "Lauf", 1, start=3, eid=eid, owned=0, date=(NOW + timedelta(days=60)).date().isoformat())
    assert [bool(hear(c, b)) for b in ids] == [True, True]


def test_mitten_in_der_serie_bekannte_stimme_fragt_nicht(c):
    _, ids = series(c, "Mitte", 5)
    c.execute("INSERT INTO user_progress VALUES(1,?,1,1,?)", (ids[0], NOW.isoformat()))
    voices.answer(1, "Stimme A", stars=5)  # von Hand bewertet, ohne Frage
    assert voices.due(1, ids[1]) == []


def test_nie_bei_hoerspiel_ensemble_und_stummen_stimmen(c):
    _, d = series(c, "Spiel", 1, drama=1)
    _, e = series(c, "Viele", 1, narrator="Stimme A, Stimme B, Stimme C")
    _, f = series(c, "Cast", 1, narrator="Full Cast")
    assert [voices.due(1, x[0]) for x in (d, e, f)] == [[], [], []]
    _, g = series(c, "Zwei", 1, narrator="Stimme A und Stimme B")
    assert [q["name"] for q in voices.due(1, g[0])] == ["Stimme A", "Stimme B"]
    voices.answer(1, "Stimme A", muted=True)
    assert [q["name"] for q in voices.due(1, g[0])] == ["Stimme B"]


def test_jetzt_nicht_zaehlt_als_frage_und_doppelte_antwort_nur_einmal(c):
    _, ids = series(c, "Serie", 3)
    client = TestClient(api.app)
    for _ in range(2):
        assert client.post("/api/ratings/narrator", json={"name": "Stimme A", "book_id": ids[0]}).status_code == 200
    assert c.execute("SELECT COUNT(*) FROM narrator_ask").fetchone()[0] == 1 and voices.ratings_of(1) == {}
    assert client.post("/api/ratings/narrator", json={"name": "Fremd", "book_id": ids[0]}).status_code == 404
    assert client.post("/api/ratings/narrator", json={"name": "Stimme A", "stars": 6}).status_code == 422
    # Buch gelöscht: die Frage bleibt gezählt, hängt aber an keinem neuen Buch mit derselben ID
    c.execute("DELETE FROM book WHERE id=?", (ids[0],))
    assert c.execute("SELECT book_id FROM narrator_ask").fetchone()[0] is None


def test_uebersicht_folgen_und_offene_fragen(c):
    _, ids = series(c, "Serie", 3)
    client = TestClient(api.app)
    c.execute("INSERT INTO user_progress VALUES(1,?,1,1,?)", (ids[0], NOW.isoformat()))
    d = client.get("/api/ratings/narrators").json()
    assert [x["name"] for x in d["open"]] == ["Stimme A"] and d["rated"] == [] and d["questions"][0]["title"] == "Serie 1"
    client.post("/api/ratings/narrator", json={"name": "Stimme A", "stars": 5, "book_id": ids[0], "follow": True})
    d = client.get("/api/ratings/narrators").json()
    assert d["rated"][0].pop("heard")[0]["name"] == "Serie" and d["rated"][0].pop("sample") is None
    assert d["rated"] == [{"name": "Stimme A", "books": 1, "series": 1, "stars": 5, "muted": False, "followed": True}] and not d["questions"] and not d["open"]
    client.post("/api/ratings/narrator", json={"name": "Stimme A", "clear": True, "follow": False})
    d = client.get("/api/ratings/narrators").json()
    assert d["rated"] == [] and d["open"][0]["followed"] is False


def test_beliebte_sprecher_mit_ensembles(c):
    _, heard = series(c, "Gehoert", 2)
    c.execute("INSERT INTO user_progress VALUES(1,?,1,1,?)", (heard[0], NOW.isoformat()))
    client = TestClient(api.app)
    assert client.get("/api/discover/narrators").json() == {"voices": [], "ensembles": []}
    voices.answer(1, "Stimme A", stars=5)
    series(c, "Frisch", 3)
    series(c, "Spiel", 2, narrator="Stimme A, Stimme B, Stimme C")
    series(c, "Andere", 1, narrator="Stimme B")
    d = client.get("/api/discover/narrators").json()
    assert [i["title"] for i in d["voices"][0]["items"]] == ["Frisch 1"]  # angefangene Serie fehlt, je Serie der erste Band
    assert [(i["title"], i["voices"]) for i in d["ensembles"]] == [("Spiel 1", ["Stimme A"])]


def test_hoerprobe_nur_von_audible(c, monkeypatch):
    url = ["https://samples.audible.com/bk/x/1.mp3"]
    monkeypatch.setattr(audible, "_get", lambda *a, **k: {"product": {"sample_url": url[0]}})
    client = TestClient(api.app)
    assert client.get("/api/discover/sample?asin=B0ABCDEF01&lang=en").json() == {"url": url[0]}
    url[0] = "https://example.org/x.mp3"
    assert client.get("/api/discover/sample?asin=B0ABCDEF02&lang=en").status_code == 404


def test_fruehere_sprechersterne_werden_uebernommen(c):
    _, ids = series(c, "Alt", 2)
    for b, n in zip(ids, (5, 4)):
        c.execute("INSERT INTO rating(user_id, book_id, stars, narrator_stars, updated) VALUES(1,?,3,?,?)", (b, n, NOW.isoformat()))
    c.execute("DELETE FROM setting WHERE key='mig:narrator_rating'")
    db.init()
    db.init()
    assert voices.ratings_of(1) == {db.norm("Stimme A"): 5}
    assert c.execute("SELECT COUNT(*) FROM narrator_ask").fetchone()[0] == 1
