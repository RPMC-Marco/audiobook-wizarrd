"""Audible führt dasselbe Hörbuch manchmal doppelt (zwei ASIN, zwei Bandnummern): nur einmal laden."""
import pytest

from abw import db, search


def _book(c, **kw):
    cols = ", ".join(kw)
    return c.execute(f"INSERT INTO book({cols}) VALUES({', '.join('?' * len(kw))})", tuple(kw.values())).lastrowid


def test_duplicate_audible_entry_counts_as_owned_and_is_not_grabbed():
    db.init()
    c = db.conn()
    base = dict(lang="en", title="Star Wars Jedi: Battle Scars", narrator="Sean Kenin Elias-Reyes")
    have = _book(c, **base, asin="B0TWINAAAA", runtime_min=628, owned=1, sequence="26")
    twin = _book(c, **base, asin="B0TWINBBBB", runtime_min=629, owned=0, sequence="25")
    other_len = _book(c, **base, asin="TWINC", runtime_min=700, owned=0)                       # andere Fassung
    other_voice = _book(c, **{**base, "narrator": "Someone Else"}, asin="TWIND", runtime_min=628, owned=0)
    other_lang = _book(c, **{**base, "lang": "de"}, asin="TWINE", runtime_min=628, owned=0)
    _book(c, lang="en", title="Platzhalter A", asin="0", runtime_min=100, owned=1)
    placeholder = _book(c, lang="en", title="Platzhalter B", asin="0", runtime_min=300, owned=0)
    ids = {r["id"] for r in c.execute(db.HAVE_TWIN)}
    assert placeholder not in ids
    assert twin in ids and not ids & {have, other_len, other_voice, other_lang}
    with pytest.raises(ValueError, match="schon im Bestand"):
        search.grab(twin, {"guid": "x", "title": "x", "source": "audiobookbay"})


def test_twin_of_a_running_download_is_busy():
    db.init()
    c = db.conn()
    a = _book(c, lang="en", title="Shadow of the Sith Test", asin="BUSYA", runtime_min=1032, owned=0)
    b = _book(c, lang="en", title="Shadow of the Sith Test", asin="BUSYB", runtime_min=1033, owned=0)
    c.execute("INSERT INTO download(book_id, source, release_title, guid, marker, state, created, updated) VALUES(?,?,?,?,?,?,?,?)",
              (a, "usenet", "R", "gb", "abw-test-twin", "downloading", "2026", "2026"))
    assert b in {r["id"] for r in c.execute(db.BUSY_TWIN)}
    with pytest.raises(ValueError, match="läuft schon"):
        search.grab(b, {"guid": "y", "title": "y", "source": "usenet"})


def test_gleich_benannte_baende_einer_fassung_sind_keine_doppel():
    """Alle Bände heissen wie die Serie und sind fast gleich lang: verschiedene Nummer und verschiedener Termin = zwei Bände."""
    db.init()
    c = db.conn()
    sid = c.execute("INSERT INTO series(name, norm) VALUES('Same Name Saga','same name saga')").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,'en','Same Name Saga','same name saga')", (sid,)).lastrowid
    base = dict(lang="en", title="Same Name Saga", narrator="N", edition_id=eid)
    _book(c, **base, asin="B0SAMENM12", runtime_min=518, owned=1, sequence="12", seq=12, release_date="2026-08-11")
    other = _book(c, **base, asin="B0SAMENM17", runtime_min=517, owned=0, sequence="17", seq=17, release_date="2026-11-24")
    double = _book(c, **base, asin="B0SAMENM13", runtime_min=518, owned=0, sequence="13", seq=13, release_date="2026-08-11")
    undated = _book(c, **base, asin="B0SAMENM14", runtime_min=518, owned=0, sequence="14", seq=14)
    year_only = _book(c, **base, asin="B0SAMENM15", runtime_min=518, owned=0, sequence="15", seq=15, release_date="2025-01-01")
    ids = {r["id"] for r in c.execute(db.HAVE_TWIN)}
    c.execute("DELETE FROM book WHERE edition_id=?", (eid,))
    c.execute("DELETE FROM edition WHERE id=?", (eid,))
    c.execute("DELETE FROM series WHERE id=?", (sid,))
    assert other not in ids and {double, undated, year_only} <= ids
