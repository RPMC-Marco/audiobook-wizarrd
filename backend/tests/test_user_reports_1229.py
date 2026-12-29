"""Sammelband in «To Read» (#60), Markierung «in der Bibliothek», Zählen ohne Absturz und neuer Versuch (#59)."""
from pathlib import Path

from abw import api, cleanup, convert, db, toread


def _clean():
    db.init()
    c = db.conn()
    for t in ("convert_job", "user_progress", "book", "edition", "series"):
        c.execute(f"DELETE FROM {t}")
    return c


def _entry(books, prog=None):
    return {"name": "Serie", "_prog": prog or {}, "_books": [b for b, _ in books], "_states": [s for _, s in books]}


def _book(i, sequence, seq):
    return {"id": i, "title": f"T{i}", "sequence": sequence, "seq": seq, "rel_path": None}


def test_omnibus_stands_in_for_its_volumes():
    e = _entry([(_book(1, "1", 1.0), "missing"), (_book(2, "2", 2.0), "missing"), (_book(3, "3", 3.0), "owned"),
                (_book(9, "1-2", None), "owned")])
    assert [(b["id"], b["seq"]) for b, _ in toread._numbered(e)] == [(9, 1.0), (3, 3.0)]
    assert toread.next_of(e)[0]["id"] == 9


def test_omnibus_ignored_when_all_volumes_are_owned_or_missing_itself():
    owned = _entry([(_book(1, "1", 1.0), "owned"), (_book(2, "2", 2.0), "owned"), (_book(9, "1-2", None), "owned")])
    assert [b["id"] for b, _ in toread._numbered(owned)] == [1, 2]
    missing = _entry([(_book(1, "1", 1.0), "missing"), (_book(9, "1-2", None), "missing")])
    assert [b["id"] for b, _ in toread._numbered(missing)] == [1]


def test_in_library_also_for_another_edition_but_not_another_volume():
    c = _clean()
    c.execute("INSERT INTO book(lang, title, author, asin, owned) VALUES('en','Dracula (Unabridged)','Bram Stoker','OWN1',1)")
    item = {"asin": "OTHER", "lang": "en", "title": "Dracula", "author": "Bram Stoker, Some Adapter"}
    got = api._annotate([item, {**item, "title": "Dracula: The Return"}, {**item, "lang": "de"}])
    assert [i["in_library"] for i in got] == [True, False, False]


def test_size_skips_files_that_disappear(tmp_path, monkeypatch):
    (tmp_path / "a").write_bytes(b"123")
    (tmp_path / "weg").write_bytes(b"45")
    real = Path.is_file

    def vanishing(p):
        ok = real(p)
        if ok and p.name == "weg":
            p.unlink()
        return ok

    monkeypatch.setattr(Path, "is_file", vanishing)
    assert cleanup._size(tmp_path) == (3, 1)


def test_unreachable_folder_is_tried_again_after_a_day():
    c = _clean()
    bid = c.execute("INSERT INTO book(lang, title, owned, num_files, rel_path) VALUES('en','X',1,3,'A/X')").lastrowid
    c.execute("INSERT INTO convert_job(book_id, state, started, finished, message) VALUES(?, 'skipped', ?, ?, ?)",
              (bid, convert._now(), convert._now(), convert.UNREACHABLE))
    assert not c.execute(convert.pending_sql()).fetchall()
    c.execute("UPDATE convert_job SET finished='2020-01-01T00:00:00+00:00'")
    assert [r["id"] for r in c.execute(convert.pending_sql())] == [bid]


def test_title_ignores_promo_and_series_suffix_but_keeps_real_subtitles():
    same = api._same_title
    assert same("Kin: Oprah's Book Club") == same("Kin (Unabridged)") == same("Kin: A Novel")
    assert same("Carl's Doomsday Scenario: Dungeon Crawler Carl, Book 2") == same("Carl's Doomsday Scenario")
    assert same("Mistborn: The Final Empire") != same("Mistborn: The Well of Ascension")
    assert same("Some Saga: Some Saga, Book 2") != same("Some Saga")
