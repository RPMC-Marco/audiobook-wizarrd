"""E-Books in Stufen: gerade gehörte Serien, Wiedergabelisten, schon gehörte Serien, übrige Hörbücher; gehörter Band und folgende vorn."""
from datetime import datetime, timedelta, timezone

from abw import config, db, ebook


def _setup(monkeypatch, updated=None):
    db.init()
    c = db.conn()
    for t in ("user_progress", "ebook_search", "ebook_job", "playlist_item", "playlist", "download", "book", "edition", "series"):
        c.execute(f"DELETE FROM {t}")
    monkeypatch.setattr(config, "IMPORT_ENABLED", True)
    updated = updated or datetime.now(timezone.utc).isoformat()
    sid = c.execute("INSERT INTO series(name, norm) VALUES('S','s')").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,?,?,?)", (sid, "en", "S", "s")).lastrowid
    ids = {}
    for n in range(1, 6):
        ids[n] = c.execute("INSERT INTO book(edition_id, lang, title, seq, owned, rel_path, epub) VALUES(?,?,?,?,1,?,?)",
                           (eid, "en", f"B{n}", float(n), f"S/{n}", 1 if n == 4 else 0)).lastrowid
    ids[6] = c.execute("INSERT INTO book(edition_id, lang, title, seq, owned, release_date) VALUES(?,?,?,?,0,'2200-01-01')",
                       (eid, "en", "B6", 6.0)).lastrowid
    ids[7] = c.execute("INSERT INTO book(edition_id, lang, title, seq, owned, release_date) VALUES(?,?,?,?,0,'2020-01-01')",
                       (eid, "en", "B7", 7.0)).lastrowid  # erschienen, fehlt: kein Ordner, kein EPUB
    c.execute("INSERT INTO user_progress VALUES(3,?,0.01,0,?)", (ids[3], updated))  # anderer Benutzer fängt Band 3 an
    return c, ids


def test_gehoerte_serie_zuerst_ab_dem_gehoerten_band(monkeypatch):
    c, ids = _setup(monkeypatch)
    # Band 3 und die folgenden (4 hat schon ein EPUB), dann der angekündigte, dann die früheren
    assert ebook.listening_candidates(10) == [ids[3], ids[5], ids[6], ids[1], ids[2]]
    assert ebook.listening_candidates() == [ids[3], ids[5], ids[6]]
    # Wartezeit nach erfolgloser Suche gilt weiter
    later = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    c.execute("INSERT INTO ebook_search(book_id, attempts, next_search) VALUES(?,1,?)", (ids[5], later))
    assert ebook.listening_candidates(10) == [ids[3], ids[6], ids[1], ids[2]]


def test_lange_nicht_gehoert_zaehlt_nicht(monkeypatch):
    _setup(monkeypatch, updated="2026-01-01T00:00:00+00:00")
    assert ebook.listening_candidates(10) == []


def test_automatik_sucht_gehoerte_serie_vor_den_anderen(monkeypatch):
    c, ids = _setup(monkeypatch)
    for k in ("auto_ebook", "auto_ebook_upcoming"):
        db.set_setting(k, "0")
    db.set_setting("auto_ebook_listening", "1")
    asked = []
    monkeypatch.setattr(ebook, "request", lambda book_id, auto=False: asked.append(book_id) or {"started": False})
    msg = ebook.auto()
    # danach die früheren Bände derselben Serie als «schon gehört»
    assert asked == [ids[3], ids[5], ids[6], ids[1], ids[2]] and msg.startswith("3 Bände gerade gehörter Serien, 0 von Wiedergabelisten, 2 schon")
    db.set_setting("auto_ebook_listening", "0")
    assert ebook.auto() == "Alle E-Book-Schalter sind aus"


def _edition(c, name, n=3, owned=True, abw=False):
    sid = c.execute("INSERT INTO series(name, norm) VALUES(?,?)", (name, name.lower())).lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,?,?,?)", (sid, "en", name, name.lower())).lastrowid
    ids = [c.execute("INSERT INTO book(edition_id, lang, title, seq, owned, rel_path, epub) VALUES(?,?,?,?,?,?,0)",
                     (eid, "en", f"{name}{k}", float(k), int(owned), f"{name}/{k}" if owned else None)).lastrowid for k in range(1, n + 1)]
    if abw:
        for b in ids:
            c.execute("INSERT INTO download(book_id, source, release_title, marker, state, created, updated) VALUES(?,'usenet','R',?,'done','x','x')",
                      (b, f"m{b}"))
    return eid, ids


def test_stufen_hoeren_to_read_gehoert_rest(monkeypatch):
    c, ids = _setup(monkeypatch)  # Serie S: Band 3 wird gerade gehört
    c.execute("DELETE FROM playlist_item")
    c.execute("DELETE FROM download")
    t_eid, t_ids = _edition(c, "T")  # auf einer Liste
    _, e_ids = _edition(c, "E")  # lange nicht mehr gehört
    _, r_ids = _edition(c, "R", n=4)  # nie gehört, nicht auf einer Liste
    _, a_ids = _edition(c, "A", n=1, abw=True)  # von ABW abgelegt: im Rest zuerst
    single = c.execute("INSERT INTO book(lang, title, owned, rel_path, epub) VALUES('en','Einzel',1,'Einzel',0)").lastrowid
    c.execute("INSERT INTO playlist_item VALUES(2,2,'edition',?,2,'user','2026-12-01')", (t_eid,))
    c.execute("INSERT INTO playlist_item VALUES(5,5,'book',?,1,'user','2026-12-02')", (single,))
    c.execute("INSERT INTO user_progress VALUES(4,?,0.5,1,'2026-03-01T00:00:00+00:00')", (e_ids[0],))
    assert ebook.toread_candidates(10) == [single, *t_ids]  # vorderster Platz zuerst, egal welcher Benutzer
    # zuletzt gehörte Serie zuerst: die früheren Bände von S, dann E; die Bände aus der ersten Stufe fallen weg
    assert ebook.heard_candidates(10, skip=ebook.listening_candidates()) == [ids[1], ids[2], *e_ids]
    for k, v in (("auto_ebook", "1"), ("auto_ebook_upcoming", "0"), ("auto_ebook_listening", "1")):
        db.set_setting(k, v)
    asked = []
    monkeypatch.setattr(ebook, "request", lambda book_id, auto=False: asked.append(book_id) or {"started": False})
    msg = ebook.auto()
    assert asked[:9] == [ids[3], ids[5], ids[6], single, t_ids[0], t_ids[1], ids[1], ids[2], e_ids[0]]
    # Rest: zuerst die von ABW abgelegten, dann alle übrigen Hörbücher ohne EPUB (auch nie gehörte, nicht von ABW)
    assert asked[9:] == [a_ids[0], *sorted([t_ids[2], *e_ids[1:], *r_ids])[:2]]
    assert msg.startswith("3 Bände gerade gehörter Serien, 3 von Wiedergabelisten, 3 schon gehörter Serien, 3 übrige Hörbücher")


def test_rest_umfasst_die_ganze_bibliothek(monkeypatch):
    c, _ = _setup(monkeypatch)
    c.execute("DELETE FROM user_progress")
    c.execute("DELETE FROM playlist_item")
    c.execute("DELETE FROM download")
    _, r_ids = _edition(c, "R", n=2)  # nicht von ABW abgelegt: früher nie gesucht
    found = [r["id"] for r in c.execute(ebook.AUTO_CANDIDATES, (ebook._now(),))]
    assert set(r_ids) <= set(found)
