"""Synthetic library. Names are fixtures, not a personal catalogue."""
from datetime import date, datetime, timedelta, timezone

from abw import db


def _ago(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def _day(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


def build() -> dict:
    db.init()
    c = db.conn()
    for name in ("zz-ada", "zz-bea"):
        c.execute("DELETE FROM user WHERE name=?", (name,))
    c.execute("DELETE FROM listen_session WHERE id LIKE 'zzext-%'")
    ada = c.execute(
        "INSERT INTO user(name, hash, role, created, abs_user_id, abs_name, abs_active) VALUES(?,?,?,?,?,?,1)",
        ("zz-ada", "x", "user", "2020-01-01", "ext-listener-a", "Ada")).lastrowid
    bea = c.execute(
        "INSERT INTO user(name, hash, role, created, abs_user_id, abs_name, abs_active) VALUES(?,?,?,?,?,?,1)",
        ("zz-bea", "x", "user", "2020-01-01", "ext-listener-b", "Bea")).lastrowid

    def edition(name: str, asin: str | None, monitored=None) -> tuple[int, int]:
        sid = c.execute("INSERT INTO series(name, norm) VALUES(?,?)", (name, db.norm(name))).lastrowid
        eid = c.execute(
            "INSERT INTO edition(series_id, lang, name, norm, audible_asin, monitored) VALUES(?,?,?,?,?,?)",
            (sid, "en", name, db.norm(name), asin, monitored)).lastrowid
        return sid, eid

    def book(eid, n, title, owned=1, seq=None, **extra):
        seq = float(n) if seq is None else seq
        sequence = extra.pop("sequence", str(n) if seq is not None else None)
        values = {
            "edition_id": eid, "lang": "en", "title": title, "author": extra.pop("author", "Ada Ext"),
            "narrator": extra.pop("narrator", "Neil"), "sequence": sequence, "seq": seq,
            "owned": owned, "runtime_min": extra.pop("runtime_min", 600),
            "release_date": extra.pop("release_date", "2020-01-01"),
            "asin": extra.pop("asin", f"B0{eid % 100000:05d}{n % 100:02d}X"),
            "abs_item_id": extra.pop("abs_item_id", f"zz-item-{eid}-{n}") if owned else None,
            "added_at": extra.pop("added_at", "2020-01-02"),
            "num_chapters": extra.pop("num_chapters", 10),
            "num_files": 1,
        }
        values.update(extra)
        cols = ", ".join(values)
        c.execute(f"INSERT INTO book({cols}) VALUES({', '.join('?' * len(values))})", tuple(values.values()))
        return c.execute("SELECT last_insert_rowid()").fetchone()[0]

    finished_s, finished_e = edition("ZZExt Finished", "B0FINISH01")
    finished_ids = [book(finished_e, n, f"Finished {n}") for n in (1, 2, 3)]
    gap_s, gap_e = edition("ZZExt Gap", "B0GAP00001", monitored=None)
    gap_owned = [book(gap_e, n, f"Gap {n}") for n in (1, 2)]
    gap_missing = book(gap_e, 3, "Gap 3", owned=0, abs_item_id=None)
    binge_s, binge_e = edition("ZZExt Binge", "B0BINGE001")
    binge_done = book(binge_e, 1, "Binge 1")
    binge_deep = book(binge_e, 2, "Binge Deep")
    binge_rest = [book(binge_e, n, f"Binge {n}") for n in (3, 4, 5)]
    book(binge_e, 6, "Binge Missing", owned=0, abs_item_id=None)
    barely_s, barely_e = edition("ZZExt Barely", "B0BARELY01")
    barely = book(barely_e, 1, "Barely Started", author="Cora")
    shelf_s, shelf_e = edition("ZZExt Ada Shelf", "B0SHELF001")
    shelf = [book(shelf_e, n, f"Shelf {n}") for n in (1, 2)]
    bea_s, bea_e = edition("ZZExt Bea Tale", "B0BEA00001")
    bea_book = book(bea_e, 1, "Bea Only", author="Bea")
    cradle_s, cradle_e = edition("ZZExt Cradle", "B0CRADLE01")
    unsouled = book(cradle_e, 1, "ZZ Unsouled", author="Wynn", asin="B0UNSOUL01")
    book(cradle_e, 2, "ZZ Soulsmith", author="Wynn", asin="B0SOULSM01")
    unmatched_s, unmatched_e = edition("ZZExt Unmatched", None)
    book(unmatched_e, 1, "No Catalogue Id", asin=None, num_chapters=1, runtime_min=120, added_at=_ago(1))
    later_s, later_e = edition("ZZExt Later", "B0LATER001")
    book(later_e, 1, "Later Owned")
    book(later_e, 2, "Later Soon", owned=0, abs_item_id=None, release_date="2099-01-01")
    audit_s, audit_e = edition("ZZExt Audit", "B0AUDIT001")
    book(audit_e, 1, "Audit One", narrator="Neil")
    book(audit_e, 2, "Audit Two", narrator="Maya", seq=1.5, sequence="1.5")
    book(audit_e, 4, "Audit Four", narrator="Neil")
    c.execute(
        "INSERT INTO book(edition_id, lang, title, author, narrator, sequence, seq, owned, runtime_min, release_date, num_chapters)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (audit_e, "en", "Audit Box", "Ada Ext", "Neil", "1-3", None, 1, 600, "2020-01-01", 1))

    def done(uid, bid, progress=1, finished=1, days=3):
        c.execute("INSERT INTO user_progress(user_id, book_id, progress, finished, updated) VALUES(?,?,?,?,?)",
                  (uid, bid, progress, finished, _ago(days)))

    for bid in finished_ids + gap_owned + [binge_done, bea_book]:
        done(ada if bid != bea_book else bea, bid)
    done(ada, binge_deep, 0.96, 0, 200)
    done(ada, barely, 0.01, 0, 90)
    later_owned = c.execute("SELECT id FROM book WHERE edition_id=? AND owned=1", (later_e,)).fetchone()[0]
    done(ada, later_owned)

    day = _day(1)
    c.execute("INSERT INTO listen_session(id, abs_user_id, title, day, started, updated, seconds) VALUES(?,?,?,?,?,?,?)",
              ("zzext-a", "ext-listener-a", "Finished 1", day, day + "T12:00:00+00:00", day + "T14:00:00+00:00", 7200))
    c.execute("INSERT INTO listen_session(id, abs_user_id, title, day, started, updated, seconds) VALUES(?,?,?,?,?,?,?)",
              ("zzext-b", "ext-listener-b", "Bea Only", day, day + "T12:00:00+00:00", day + "T17:00:00+00:00", 18000))
    c.execute("INSERT INTO rating(user_id, book_id, stars, updated) VALUES(?,?,?,?)", (ada, finished_ids[0], 5, _ago(1)))
    c.execute("INSERT INTO toread(user_id, kind, ref_id, pos, source, added) VALUES(?,?,?,?,?,?)",
              (ada, "edition", finished_e, 0, "manual", _ago(1)))
    plain = book(finished_e, 9, "Queued Next", asin="B0QUEUED01")
    # finished edition is fully heard, so next_of may skip it. Point the queue at the shelf instead.
    c.execute("DELETE FROM toread WHERE user_id=? AND ref_id=?", (ada, finished_e))
    c.execute("INSERT INTO toread(user_id, kind, ref_id, pos, source, added) VALUES(?,?,?,?,?,?)",
              (ada, "edition", shelf_e, 1, "manual", _ago(1)))
    c.execute("DELETE FROM book WHERE id=?", (plain,))

    return {
        "ada": ada, "bea": bea, "user": {"id": ada, "role": "user", "abs_user_id": "ext-listener-a", "abs_name": "Ada", "name": "zz-ada"},
        "bea_user": {"id": bea, "role": "user", "abs_user_id": "ext-listener-b", "abs_name": "Bea", "name": "zz-bea"},
        "finished": finished_s, "gap": gap_s, "gap_edition": gap_e, "binge": binge_s, "barely": barely_s,
        "shelf": shelf_s, "bea_series": bea_s, "cradle": cradle_s, "unmatched": unmatched_s, "later": later_s,
        "audit": audit_s, "bea_book": bea_book, "unsouled": unsouled, "binge_deep": binge_deep, "barely_book": barely,
        "missing_asin_series": unmatched_s,
    }


def drop(ids: dict) -> None:
    c = db.conn()
    c.execute("DELETE FROM listen_session WHERE id LIKE 'zzext-%'")
    for uid in (ids["ada"], ids["bea"]):
        for table in ("user_progress", "rating", "toread"):
            c.execute(f"DELETE FROM {table} WHERE user_id=?", (uid,))
        c.execute("DELETE FROM user WHERE id=?", (uid,))
    eids = [r["id"] for r in c.execute("SELECT id FROM edition WHERE name LIKE 'ZZExt %'")]
    for eid in eids:
        c.execute("DELETE FROM book WHERE edition_id=?", (eid,))
    c.execute("DELETE FROM edition WHERE name LIKE 'ZZExt %'")
    c.execute("DELETE FROM series WHERE name LIKE 'ZZExt %'")
