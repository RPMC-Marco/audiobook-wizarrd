"""Packs that name their volumes by subtitle behind a shared prefix («Example Saga: Ember + Tide»): search and splitting."""
import json
import secrets
import shutil
import subprocess
from pathlib import Path

import pytest

from abw import bundle, config, db, importer, mcp, rss, scoring, search, tasks, torrent, usenet, verify

PACK = "Example Saga: Ember + Tide - Jane Author [MP3]"
SAGA = {"1": "Example Saga: Dawn", "2": "Example Saga: Ember", "3": "Example Saga: Tide", "4": "Example Saga: Zenith"}
RTS = {"1": 1000, "2": 1032, "3": 987, "4": 1010}


def book(want="2", titles=SAGA, rts=RTS, series="Example Saga", author="Jane Author"):
    return dict(title=titles[want], author=author, series=series, sequence=want, lang="en", runtime_min=rts.get(want),
                seq_runtimes=rts, seq_titles=titles)


def score(b, release, size=1_900_000_000):
    return scoring.score(b, {"title": release, "size": size}, [t for k, t in b["seq_titles"].items() if k != b["sequence"]])


# --- recognition -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("want", ["2", "3"])
@pytest.mark.parametrize("sep", [" + ", " & ", " / ", " and "])
def test_shared_prefix_subtitles_are_a_pack(want, sep):
    r = score(book(want), f"Example Saga: Ember{sep}Tide - Jane Author [MP3]")
    assert r["bundle"] == [2, 3] and r["verdict"] == "unsicher" and r["score"] >= 70, r["reasons"]
    assert not any(x["points"] < 0 for x in r["reasons"]), r["reasons"]


@pytest.mark.parametrize("release", [
    "Example Saga: Ember (Book 2) + Tide (Book 3) - Jane Author [MP3]",
    "Example Saga Books 2-3: Ember + Tide - Jane Author [MP3]",
    "Example Saga Books 2-3 - Jane Author [MP3]",
])
def test_packs_that_also_name_the_volume_numbers_stay_safe(release):
    """Not recognised by subtitle alone. All three are «sicher» without subtitle recognition too."""
    for want in ("2", "3"):
        r = score(book(want), release)
        assert r["bundle"] == [2, 3] and r["verdict"] == "sicher", r["reasons"]


@pytest.mark.parametrize("extra", [
    {"title": "Example Saga: Ember + Tide - Jane Author [German] [MP3]"},  # other language
    {"size": 50_000_000},                                                  # far too small for both volumes
    {"seeders": 0},
])
def test_invalid_subtitle_packs_stay_rejected(extra):
    b = book("2")
    r = scoring.score(b, {"title": PACK, "size": 1_900_000_000, **extra}, [SAGA["1"], SAGA["3"], SAGA["4"]])
    assert r["bundle"] == [2, 3] and r["verdict"] == "verworfen", r["reasons"]


def test_prefix_may_differ_from_series_name():
    titles = {"8": "Silver Coast: Harbor", "9": "Silver Coast: Lantern", "10": "Silver Coast: Meridian"}
    b = book("9", titles, {"8": 1000, "9": 1032, "10": 987}, series="Northern Tales")
    assert score(b, "Silver Coast: Lantern + Meridian - Jane Author [MP3]")["bundle"] == [9, 10]


def test_written_volume_numbers_that_agree_with_the_titles():
    titles = {"8": "Example Saga: Volume Eight", "9": "Example Saga: Volume Nine", "10": "Example Saga: Volume Ten"}
    b = book("9", titles, {"8": 1000, "9": 1032, "10": 987})
    assert score(b, "Example Saga: Volume Nine + Volume Ten - Jane Author [MP3]")["bundle"] == [9, 10]


def test_pack_without_the_wanted_volume_stays_rejected():
    r = score(book("4"), PACK)
    assert r["bundle"] is None and r["verdict"] == "verworfen", r["reasons"]


@pytest.mark.parametrize("release", [
    "Example Saga: Ember - Jane Author [MP3]",            # one volume only
    "Ember + Tide - Jane Author [MP3]",                   # prefix missing: words alone are not enough
    "Example Saga: Ember + Zenith - Jane Author [MP3]",   # gap: volume 3 is not named
    "Example Saga: Ember + Unknown - Jane Author [MP3]",  # second name not in the catalogue
])
def test_no_pack_without_full_evidence(release):
    assert score(book("2"), release)["bundle"] is None


@pytest.mark.parametrize("titles", [
    {"1": "Example Saga: Ember", "2": "Example Saga: Ember World", "3": "Example Saga: Tide"},
    {"1": "Example Saga: Interlude", "2": "Example Saga: Interlude", "3": "Example Saga: Tide"},
])
def test_overlapping_or_duplicate_subtitles_do_not_count(titles):
    b = book("2", titles, {"1": 600, "2": 610, "3": 620})
    assert score(b, "Example Saga: Ember World Interlude + Tide - Jane Author")["bundle"] is None


@pytest.mark.parametrize("want,verdict", [("1", "verworfen"), ("2", "sicher")])
def test_single_word_titles_without_prefix_are_no_pack(want, verdict):
    """Volume 1's title is used as series label: «Drift (Flint, Book 2)» is volume 2 alone."""
    b = book(want, {"1": "Flint", "2": "Drift", "3": "Gravel"}, {"1": 1050, "2": 1080, "3": 720}, series="Quarry")
    r = score(b, "Jane Author - Drift (Flint, Book 2) [M4B]", 1_000_000_000)
    assert r["bundle"] is None and r["verdict"] == verdict, r["reasons"]


def test_genre_subtitles_are_no_pack():
    titles = {"1": "Ironbound: A LitRPG Story", "2": "Stormforged: An Epic Fantasy", "3": "Ashborn: A Progression Tale"}
    b = book("1", titles, {"1": 700, "2": 720, "3": 710}, series="Runesmith")
    r = score(b, "Jane Author - Ironbound - Runesmith - LitRPG Story, Epic Fantasy [M4B]", 700_000_000)
    assert r["bundle"] is None and r["verdict"] == "sicher", r["reasons"]


@pytest.mark.parametrize("release", [
    "Example Saga, Book 3: Tide (sequel to Ember) - Jane Author [M4B]",
    "Example Saga 03 - Tide - after Ember - Jane Author [M4B]",
    "Example Saga: Tide #3 (Ember) - Jane Author [M4B]",
])
def test_explicit_single_volume_number_wins(release):
    """The other subtitle is mentioned, not listed."""
    r = score(book("3"), release, 900_000_000)
    assert r["bundle"] is None and r["verdict"] == "sicher", r["reasons"]
    r = score(book("2"), release, 900_000_000)
    assert r["bundle"] is None and r["verdict"] == "verworfen", r["reasons"]


@pytest.mark.parametrize("release", [
    "Example Saga: Tide - Jane Ember [M4B]",                  # author's surname equals a subtitle
    "Example Saga: Tide (sequel to Ember) - Jane Author",     # mentioned, not included
    "Example Saga: Tide - Jane Author, read by Mary Ember",
])
def test_subtitles_must_be_joined_not_merely_present(release):
    for want in ("2", "3"):
        assert score(book(want, author="Jane Ember, Jane Author"), release)["bundle"] is None


@pytest.mark.parametrize("release", ["Example Saga: Tide, Ember Jones [M4B]", "Ember.Jones-Example.Saga.Tide.M4B", "Example Saga: Tide & Ember Jones"])
def test_author_in_a_list_is_no_volume(release):
    for want in ("2", "3"):
        assert score(book(want, author="Ember Jones"), release)["bundle"] is None
    assert score(book("2", author="Ember Jones"), "Example Saga: Ember + Tide, Ember Jones [M4B]")["bundle"] == [2, 3]


def test_full_title_plus_one_unlisted_subtitle_is_no_pack():
    """Volume 1 has a distinct full title; a lone subtitle word (here the author's surname) must not complete the range."""
    titles = {"1": "Winter Lantern Road", "2": "Example Saga: Ember", "3": "Example Saga: Tide"}
    b = book("1", titles, {"1": 1000, "2": 1032, "3": 987})
    assert score(b, "Example Saga: Winter Lantern Road - Jane Ember [M4B]")["bundle"] is None


@pytest.mark.parametrize("release", [
    "Example Saga: Ember (Book 2), Example Saga: Tide (Book 3) - Jane Author",
    "Jane.Author-Example.Saga.Ember.and.Tide.MP3",
    "Example Saga: Tide + Ember - Jane Author",
    "Example Saga: Dawn, Ember & Tide - Jane Author",
])
def test_other_ways_to_list_volumes(release):
    assert score(book("2"), release)["bundle"] == ([1, 3] if "Dawn" in release else [2, 3])


def test_subtitles_of_several_words_and_with_and():
    titles = {"1": "Example Saga: The Rise of Ember", "2": "Example Saga: Blood and Tide"}
    b = book("1", titles, {"1": 1000, "2": 1032})
    r = score(b, "Example Saga: The Rise of Ember + Blood and Tide - Jane Author")
    assert r["bundle"] == [1, 2] and r["verdict"] == "unsicher"


TWO_WORDS = ("The Rise of Ember", "Blood and Tide")


@pytest.mark.parametrize("series,pattern,release", [
    ("Example Saga", "Example Saga: {}", "Example Saga: {} + {} - Jane Author"),
    ("Example Saga", "Example Saga: {}", "Example Saga: {} + Example Saga: {} - Jane Author"),
    ("Example Saga", "Example Saga: {}", "{} + {} - Jane Author"),
    ("Example Saga", "Example Saga - {}", "Example Saga - {} + {} - Jane Author"),
    ("Example Saga", "Example Saga ({})", "Example Saga: {} + {} - Jane Author"),
    ("Example Saga", "Example Saga {}", "Example Saga {} + {} - Jane Author"),  # no separator in the catalogue
    ("Northern Tales", "Silver Coast: {}", "Silver Coast: {} + {} - Jane Author"),
    ("Northern Tales", "Silver Coast: {}", "Silver Coast: {} + Silver Coast: {} - Jane Author"),
])
@pytest.mark.parametrize("subs", [TWO_WORDS, ("Ember", "Tide")])
def test_subtitle_only_is_manual_on_every_recognition_path(series, pattern, release, subs):
    """titled_span() finds many of these without the new code; how a pack was found must not matter."""
    titles = {str(i): pattern.format(s) for i, s in enumerate(subs, 1)}
    for want in titles:
        r = score(book(want, titles, {"1": 1000, "2": 1032}, series), release.format(*subs))
        assert r["verdict"] != "sicher", r["reasons"]
        if subs is TWO_WORDS and series == "Example Saga":
            assert r["bundle"] == [1, 2] and r["verdict"] == "unsicher", r["reasons"]


@pytest.mark.parametrize("release", [
    "Example Saga Books 1-2: {} + {} - Jane Author",
    "Example Saga: {} (Book 1) + {} (Book 2) - Jane Author",
    "Example Saga: {} 1 + {} 2 - Jane Author",
])
@pytest.mark.parametrize("subs", [TWO_WORDS, ("Ember", "Tide")])
def test_numbered_packs_stay_safe_whatever_the_subtitles(release, subs):
    titles = {str(i): f"Example Saga: {s}" for i, s in enumerate(subs, 1)}
    for want in titles:
        r = score(book(want, titles, {"1": 1000, "2": 1032}), release.format(*subs))
        assert r["bundle"] == [1, 2] and r["verdict"] == "sicher", r["reasons"]


@pytest.mark.parametrize("titles", [
    ("Winter Lantern", "Summer Bridge"),
    ("Winter Lantern: A LitRPG Story", "Summer Bridge: An Epic Tale"),  # the titles differ before the colon already
])
def test_distinct_full_titles_stay_safe(titles):
    b = book("1", dict(zip("12", titles)), {"1": 1000, "2": 1032})
    r = score(b, f"{titles[0]} + {titles[1]} - Jane Author")
    assert r["bundle"] == [1, 2] and r["verdict"] == "sicher", r["reasons"]


def test_one_number_does_not_name_the_whole_pack():
    titles = {str(i): f"Example Saga: {s}" for i, s in enumerate(TWO_WORDS, 1)}
    r = score(book("1", titles, {"1": 1000, "2": 1032}), "Example Saga Book 1: {} + {} - Jane Author".format(*TWO_WORDS))
    assert r["bundle"] == [1, 2] and r["verdict"] == "unsicher", r["reasons"]


@pytest.mark.parametrize("release,span", [
    ("Example Saga Book 2: Ember + Tide - Jane Author", [2, 3]),
    ("Example Saga Book 3: Ember + Tide - Jane Author", [2, 3]),
    ("Example Saga 02: Ember & Tide - Jane Author", [2, 3]),
    ("Example Saga: Ember (Book 2) + Tide - Jane Author", [2, 3]),
    ("Example Saga: Ember 2 + Tide - Jane Author", [2, 3]),
    ("Example Saga: Dawn (Book 1) + Ember + Tide - Jane Author", [1, 3]),
])
def test_incomplete_numbers_are_a_pack_for_manual_choice(release, span):
    """Every number given belongs to a listed volume: the pack is offered, never one volume of it on its own."""
    for want in SAGA:
        r = score(book(want), release)
        inside = span[0] <= int(want) <= span[1]
        assert (r["bundle"], r["verdict"]) == ((span, "unsicher") if inside else (None, "verworfen")), r["reasons"]


@pytest.mark.parametrize("release,named", [
    ("Example Saga Book 4: Ember + Tide - Jane Author", "4"),                # number of a volume that is not listed
    ("Example Saga: Ember (Book 2) + Tide (Book 4) - Jane Author", "24"),
    ("Example Saga Book 7: Ember + Tide - Jane Author", ""),
    ("Example Saga Book 2: Ember + Zenith - Jane Author", "2"),              # volume 3 is missing in between
    ("Example Saga: Ember (Book 2) + Zenith (Book 4) - Jane Author", "24"),
    ("Example Saga Book 2: Ember + Tide + Unknown + Zenith - Jane Author", "2"),
    ("Example Saga Book 2: Ember - Tide - Jane Author", "2"),                # a dash is no clear list, but no single volume either
])
def test_unclear_lists_are_neither_a_pack_nor_a_safe_single_volume(release, named):
    for want in SAGA:
        r = score(book(want), release)
        assert r["bundle"] is None and r["verdict"] == ("unsicher" if want in named else "verworfen"), r["reasons"]
        assert any("keinen klaren Bereich" in x["text"] for x in r["reasons"])


@pytest.mark.parametrize("pattern", ["Example Saga - {}", "Example Saga {}"])
@pytest.mark.parametrize("release", ["Example Saga Book 2: Ember + Tide - Jane Author", "Example Saga Book 2: Ember + Zenith - Jane Author"])
def test_titles_without_a_colon_are_never_a_safe_single_volume_either(pattern, release):
    titles = {k: pattern.format(t.split(": ")[1]) for k, t in SAGA.items()}
    r = score(book("2", titles), release)
    assert r["bundle"] is None and r["verdict"] == "unsicher", r["reasons"]
    r = score(book("2", titles), "Example Saga Book 2: Ember - Jane Author", 900_000_000)
    assert r["verdict"] == "sicher", r["reasons"]


@pytest.mark.parametrize("more", [{}, {"3": "Example Saga: Zenith"}])
def test_one_volume_known_only_by_subtitle_makes_the_pack_manual(more):
    titles = {"1": "Winter Lantern", "2": "Example Saga: Blood and Tide"} | more
    r = score(book("1", titles, {"1": 1000, "2": 1032, "3": 987}), "Winter Lantern + Example Saga: Blood and Tide - Jane Author")
    assert r["bundle"] == [1, 2] and r["verdict"] == "unsicher", r["reasons"]


def test_numeric_and_full_title_packs_are_unchanged():
    assert score(book("2"), "Example Saga Books 1-3 - Jane Author [M4B]")["bundle"] == [1, 3]
    assert score(book("2"), "Example Saga Books 2-3: Ember + Tide - Jane Author [M4B]")["bundle"] == [2, 3]
    assert score(book("4"), "Example Saga Books 1-3 - Jane Author [M4B]")["verdict"] == "verworfen"
    old = {"1": "Rocannon's World", "2": "Planet of Exile", "3": "City of Illusions"}
    assert scoring.titled_span("Rocannon's World; Planet of Exile; City of Illusions", old, "Hainish Cycle") == (1, 3)
    assert not scoring.is_multi(scoring.plain(PACK))


# --- splitting -------------------------------------------------------------------------------------------------------

def rows(*vols, series="Example Saga"):
    return [dict(id=int(n), title=t, sequence=n, runtime_min=rt, series=series) for n, t, rt in vols]


def plan(tmp_path, monkeypatch, files, books, lo=1, hi=2):
    mins = {}
    for name, m in files.items():
        f = tmp_path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x")
        mins[f] = m
    monkeypatch.setattr(verify, "probe", lambda f: {"duration": mins[f] * 60, "tags": {}})
    p = bundle.plan(tmp_path, books, lo, hi)
    return {i: [f.relative_to(tmp_path).as_posix() for f, _, _ in fs] for i, fs in p["parts"].items()}


REVERSED = rows(("1", "Example Saga: Tide", 1032), ("2", "Example Saga: Ember", 1010))  # alphabetical order is not series order


@pytest.mark.parametrize("runtimes", [(1032, 1010), (1032, 1031), (1000, 1000)])
@pytest.mark.parametrize("pre", ["Example Saga - ", ""])
def test_reversed_order_with_near_identical_runtimes_goes_by_subtitle(tmp_path, monkeypatch, runtimes, pre):
    books = [{**b, "runtime_min": rt} for b, rt in zip(REVERSED, runtimes)]
    got = plan(tmp_path, monkeypatch, {f"{pre}Ember.mp3": runtimes[1], f"{pre}Tide.mp3": runtimes[0]}, books)
    assert got == {1: [f"{pre}Tide.mp3"], 2: [f"{pre}Ember.mp3"]}


def test_one_folder_per_volume_is_split_by_subtitle(tmp_path, monkeypatch):
    files = {"Example Saga Ember/01.mp3": 500, "Example Saga Ember/02.mp3": 510, "Example Saga Tide/01.mp3": 1032}
    assert plan(tmp_path, monkeypatch, files, REVERSED) == {
        1: ["Example Saga Tide/01.mp3"], 2: ["Example Saga Ember/01.mp3", "Example Saga Ember/02.mp3"]}


@pytest.mark.parametrize("sub", ["{}.mp3", "{}/01.mp3"])
def test_wrapper_folder_naming_both_never_swaps(tmp_path, monkeypatch, sub):
    """The wrapper carries every subtitle; what counts is the name below it."""
    w = "Example Saga Ember + Tide"
    ember, tide = (f"{w}/{sub.format(x)}" for x in ("Ember", "Tide"))
    assert plan(tmp_path, monkeypatch, {ember: 1010, tide: 1032}, REVERSED) == {1: [tide], 2: [ember]}


def test_wrapper_folder_in_series_order_is_still_split(tmp_path, monkeypatch):
    w = "Example Saga Ember + Tide"
    books = rows(("1", "Example Saga: Ember", 1032), ("2", "Example Saga: Tide", 1010))
    got = plan(tmp_path, monkeypatch, {f"{w}/Ember.mp3": 1032, f"{w}/Tide.mp3": 1010}, books)
    assert got == {1: [f"{w}/Ember.mp3"], 2: [f"{w}/Tide.mp3"]}


@pytest.mark.parametrize("other", ["part2.mp3", "disc b.mp3"])  # «part2» reads as volume 2 (by_lead), «disc b» goes by runtime
def test_one_named_and_one_unnamed_file_in_conflict_is_refused(tmp_path, monkeypatch, other):
    with pytest.raises(ValueError, match="nennt aber"):
        plan(tmp_path, monkeypatch, {"Ember.mp3": 1010, other: 1032} if other[0] == "p" else {"Ember.mp3": 1010, "Z " + other: 1032}, REVERSED)


def test_chapter_named_like_another_volume_does_not_block_numbered_folders(tmp_path, monkeypatch):
    files = {"Book 1/01 Tide.mp3": 500, "Book 1/02 Ember.mp3": 532, "Book 2/01 Start.mp3": 1010}
    got = plan(tmp_path, monkeypatch, files, REVERSED)
    assert got == {1: ["Book 1/01 Tide.mp3", "Book 1/02 Ember.mp3"], 2: ["Book 2/01 Start.mp3"]}


def test_numbered_folders_below_a_wrapper_may_hold_such_chapters(tmp_path, monkeypatch):
    files = {"Pack/Book 1/01 Tide.mp3": 500, "Pack/Book 1/02 Ember.mp3": 532, "Pack/Book 2/01 Start.mp3": 1010}
    got = plan(tmp_path, monkeypatch, files, REVERSED)
    assert got == {1: ["Pack/Book 1/01 Tide.mp3", "Pack/Book 1/02 Ember.mp3"], 2: ["Pack/Book 2/01 Start.mp3"]}


@pytest.mark.parametrize("names,ok", [
    (["Tide", "Two", "Ember", "Four"], True),
    (["Opening", "Ember", "One", "Four"], True),   # a later chapter with such a name is no evidence
    (["Ember", "Two", "Tide", "Four"], False),     # the recording starts with volume 2
])
def test_single_file_is_not_cut_against_its_chapter_titles(tmp_path, monkeypatch, names, ok):
    """Each cut gets the title of its volume as a tag, so the arrival check could not notice a swap."""
    ends = [516, 1032, 1537, 2042]
    (tmp_path / "all.m4b").write_bytes(b"x")
    monkeypatch.setattr(verify, "probe", lambda f: {"duration": ends[-1] * 60, "tags": {}})
    monkeypatch.setattr(bundle, "_chapters", lambda f: [(s * 60, e * 60, n) for s, e, n in zip([0, *ends], ends, names)])
    if ok:
        p = bundle.plan(tmp_path, REVERSED, 1, 2)["parts"]
        assert [(p[i][0][1] / 60, p[i][0][2] / 60) for i in (1, 2)] == [(0, 1032), (1032, 2042)]
    else:
        with pytest.raises(ValueError, match="nennt aber"):
            bundle.plan(tmp_path, REVERSED, 1, 2)


def test_files_naming_both_volumes_keep_the_runtime_order(tmp_path, monkeypatch):
    """No file contradicts its volume: unchanged behaviour, runtime decides."""
    books = rows(("1", "Example Saga: Ember", 1032), ("2", "Example Saga: Tide", 1010))
    got = plan(tmp_path, monkeypatch, {"Ember and Tide 01.mp3": 1032, "Ember and Tide 02.mp3": 1010}, books)
    assert got == {1: ["Ember and Tide 01.mp3"], 2: ["Ember and Tide 02.mp3"]}


def test_first_volume_named_like_the_prefix(tmp_path, monkeypatch):
    """«Example Saga» is volume 1, «Example Saga: Tide» volume 2: the longer name wins."""
    books = rows(("1", "Example Saga", 1010), ("2", "Example Saga: Tide", 1032), series="Other")
    got = plan(tmp_path, monkeypatch, {"A - Example Saga - Tide.mp3": 1032, "B - Example Saga.mp3": 1010}, books)
    assert got == {1: ["B - Example Saga.mp3"], 2: ["A - Example Saga - Tide.mp3"]}


def test_numeric_omnibus_with_plain_titles_keeps_splitting(tmp_path, monkeypatch):
    """The new file check covers shared-prefix subtitles only: volume 1's title in every file name is no conflict."""
    books = rows(("1", "Example Saga", 300), ("2", "Second Light", 600))
    got = plan(tmp_path, monkeypatch, {"Example Saga part a.mp3": 300, "Example Saga part b.mp3": 600}, books)
    assert got == {1: ["Example Saga part a.mp3"], 2: ["Example Saga part b.mp3"]}


# --- automation and import -------------------------------------------------------------------------------------------

def clear():
    """The tests share one database: the same titles left over would count as twins of the new ones."""
    db.init()
    c, mine = db.conn(), "(SELECT id FROM book WHERE author='Jane Author' AND title LIKE 'Example Saga%')"
    for table in ("download", "book_search", "book_result", "rss_hit"):
        c.execute(f"DELETE FROM {table} WHERE book_id IN {mine}")
    c.execute(f"DELETE FROM book WHERE id IN {mine}")


@pytest.fixture(autouse=True)
def _clean():
    clear()
    yield
    clear()


def catalogue(vols):
    c = db.conn()
    sid = c.execute("INSERT INTO series(name, norm) VALUES('Example Saga','examplesaga')").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?,?,?,?)", (sid, "en", "Example Saga", f"examplesaga{sid}")).lastrowid
    return [c.execute("INSERT INTO book(edition_id, lang, title, author, sequence, seq, runtime_min, owned) VALUES(?,?,?,?,?,?,?,0)",
                      (eid, "en", t, "Jane Author", n, float(n), rt)).lastrowid for n, t, rt in vols]


def test_grab_stores_the_span(monkeypatch):
    from abw import preflight, space
    ids = catalogue([("1", "Example Saga: Ember", 1032), ("2", "Example Saga: Tide", 987)])
    monkeypatch.setattr(space, "check", lambda: None)
    monkeypatch.setattr(search, "ensure_release", lambda b, r: None)
    monkeypatch.setattr(usenet, "fetch_nzb", lambda guid: b"")
    monkeypatch.setattr(usenet, "submit", lambda *a: "nzo")
    monkeypatch.setattr(preflight, "nzb_files", lambda nzb: [])
    monkeypatch.setattr(preflight, "before_start", lambda *a: None)
    did = search.grab(ids[0], {"guid": f"g-prefix-{ids[0]}", "title": PACK, "source": "usenet", "size": 1_900_000_000})
    assert json.loads(db.conn().execute("SELECT bundle FROM download WHERE id=?", (did,)).fetchone()["bundle"] or "null") == [1, 2]


def arrived_pack(tmp_path, monkeypatch, files):
    ids = catalogue([("1", "Example Saga: Tide", 1032), ("2", "Example Saga: Ember", 1010)])
    marker = f"abw-t-prefix-{ids[0]}"
    for name in files:
        f = tmp_path / marker / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x")
    monkeypatch.setattr(importer, "source_root", lambda source: tmp_path)
    monkeypatch.setattr(verify, "probe", lambda f: {"duration": (1010 if "Ember" in f.name else 1032) * 60, "tags": {}})
    c = db.conn()
    did = c.execute("INSERT INTO download(book_id, source, release_title, guid, marker, state, auto, created, updated, bundle)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?)", (ids[0], "usenet", PACK, f"g-{marker}", marker, "arrived", 1, "2026", "2026", "[1, 2]")).lastrowid
    return ids, dict(c.execute("SELECT * FROM download WHERE id=?", (did,)).fetchone())


def test_each_child_download_holds_its_own_volume(tmp_path, monkeypatch):
    ids, d = arrived_pack(tmp_path, monkeypatch, ["Ember.mp3", "Tide.mp3"])
    search.split_bundle(d)
    kids = {k["book_id"]: k for k in db.conn().execute("SELECT * FROM download WHERE parent_id=?", (d["id"],))}
    assert {i: [p.name for p in (tmp_path / kids[i]["marker"]).iterdir()] for i in ids} == {ids[0]: ["Tide.mp3"], ids[1]: ["Ember.mp3"]}
    assert all(k["state"] == "arrived" for k in kids.values())  # every volume still goes through the arrival check


def test_conflicting_pack_goes_to_review_and_is_never_imported(tmp_path, monkeypatch):
    ids, d = arrived_pack(tmp_path, monkeypatch, ["Ember.mp3", "part2.mp3"])  # «part2» reads as volume 2, which is Ember
    search.split_bundle(d)
    c = db.conn()
    assert c.execute("SELECT state FROM download WHERE id=?", (d["id"],)).fetchone()["state"] == "review"
    assert not c.execute("SELECT 1 FROM download WHERE parent_id=?", (d["id"],)).fetchone()
    with pytest.raises(ValueError, match="Sammelband"):
        search.import_download(d["id"])
    done = []
    monkeypatch.setattr(db, "setting", lambda key: "1" if key == "auto_import" else None)
    monkeypatch.setattr(search, "import_download", lambda i: done.append(i))
    search.auto_file()
    assert d["id"] not in done


def test_pack_with_unknown_runtime_or_author_is_never_automatic():
    r = score(book("2", rts={k: v for k, v in RTS.items() if k != "3"}), PACK)
    assert r["bundle"] is None and r["verdict"] == "verworfen", r["reasons"]
    assert score(book("2"), "Example Saga: Ember + Tide [MP3]")["verdict"] != "sicher"


def test_rejected_release_stays_blocked():
    ids = catalogue([("1", "Example Saga: Ember", 1032), ("2", "Example Saga: Tide", 987)])
    guid = f"g-prefix-rejected-{ids[0]}"
    db.conn().execute("INSERT INTO download(book_id, source, release_title, guid, marker, state, auto, created, updated) VALUES(?,?,?,?,?,?,?,?,?)",
                      (ids[0], "usenet", PACK, guid, guid, "rejected", 0, "2026", "2026"))
    b, sib = search.book_ctx(ids[0])
    hit = {"guid": guid, "title": PACK, "size": 1_900_000_000}
    hit.update(scoring.score(b, hit, sib))
    search._mark_blocked(ids[0], [hit])
    assert hit["verdict"] == "verworfen"


@pytest.mark.parametrize("files,span", [
    (["Ember.mp3", "Tide.mp3"], (1, 2)),
    (["Example Saga - Tide 1.mp3", "Example Saga - Tide 2.mp3"], None),  # one long volume in two files
    (["Ember.mp3", "Bonus.mp3"], None),
])
def test_pack_started_as_single_volume_is_recognised_by_file_names(tmp_path, monkeypatch, files, span):
    """hidden_bundle() uses by_title() too: only when every loose file names a volume and at least two volumes are named."""
    ids, d = arrived_pack(tmp_path, monkeypatch, files)
    b, _ = search.book_ctx(ids[0])
    root = tmp_path / d["marker"]
    assert search._span_by_title(b, verify.audio_files(root), root) == span


# --- manual choice, never automatic ----------------------------------------------------------------------------------

NUMERIC = "Example Saga Books 1-2 - Jane Author [MP3]"


@pytest.fixture
def found(monkeypatch):
    """Both volumes missing and wanted; the only source returns the given release."""
    def setup(title, runtimes=(1032, 987), size=1_900_000_000):
        subs = TWO_WORDS if title == LONG else ("Ember", "Tide")
        ids = catalogue([(str(i), f"Example Saga: {s}", rt) for i, (s, rt) in enumerate(zip(subs, runtimes), 1)])
        db.conn().execute("UPDATE book SET wanted=99999999999 WHERE id IN (?,?)", ids)
        hit = {"guid": f"g-{secrets.token_hex(4)}", "title": title, "source": "usenet", "indexer": "ix", "size": size}
        monkeypatch.setattr(usenet, "configured", lambda: True)
        monkeypatch.setattr(usenet, "sab_configured", lambda: True)
        monkeypatch.setattr(usenet, "paused", lambda: [])
        monkeypatch.setattr(usenet, "search", lambda b, enough=None: ([dict(hit)], []))
        monkeypatch.setattr(torrent, "configured", lambda: False)
        return ids, hit
    return setup


LONG = "Example Saga: The Rise of Ember + Blood and Tide - Jane Author [MP3]"  # found by titled_span() too


PARTIAL = "Example Saga Book 1: Ember + Tide - Jane Author [MP3]"  # «sicher» as volume 1 alone in 0.37.0
CLASH = "Example Saga: Ember (Book 1) + Tide (Book 5) - Jane Author [MP3]"


@pytest.mark.parametrize("title,automatic", [(PACK, False), (LONG, False), (PARTIAL, False), (CLASH, False), (NUMERIC, True)])
def test_automatic_search_never_takes_a_subtitle_pack(monkeypatch, found, title, automatic):
    from abw import space
    ids, hit = found(title)
    started = []
    monkeypatch.setattr(space, "check", lambda: None)
    monkeypatch.setattr(search, "grab", lambda i, r, auto=False, **kw: started.append((i, auto)))
    db.set_setting("auto_search", "1")
    try:
        search.auto_run()
        search.auto_one(dict(db.conn().execute("SELECT * FROM book WHERE id=?", (ids[1],)).fetchone()))
    finally:
        db.set_setting("auto_search", "0")
    last = {r[0] for r in db.conn().execute("SELECT last_result FROM book_search WHERE book_id IN (?,?)", ids)}
    assert ((ids[0], True) in started, (ids[1], True) in started) == (automatic, automatic)
    if title != CLASH:  # volume 2 has no usable hit there
        assert last == ({"started"} if automatic else {"unsure"})  # «unsure» lists the volume for a manual choice


@pytest.mark.parametrize("title,action", [(PACK, "log"), (LONG, "log"), (PARTIAL, "log"), (CLASH, "log"), (NUMERIC, "queued")])
def test_rss_never_queues_a_subtitle_pack(monkeypatch, found, title, action):
    ids, hit = found(title)
    monkeypatch.setattr(rss, "latest", lambda: ([{**hit, "_source": "usenet"}], []))
    monkeypatch.setattr(tasks, "request", lambda key: None)
    db.set_setting("rss_mode", "on")
    try:
        rss.run()
    finally:
        db.set_setting("rss_mode", "log")
    got = db.conn().execute("SELECT DISTINCT action FROM rss_hit WHERE book_id IN (?,?)", ids).fetchall()
    assert [r[0] for r in got] == [action]


def submit_ok(monkeypatch):
    from abw import preflight, space
    monkeypatch.setattr(space, "check", lambda: None)
    monkeypatch.setattr(search, "ensure_release", lambda b, r: None)
    monkeypatch.setattr(usenet, "fetch_nzb", lambda guid: b"")
    monkeypatch.setattr(usenet, "submit", lambda *a: "nzo-prefix")
    monkeypatch.setattr(preflight, "nzb_files", lambda nzb: [])
    monkeypatch.setattr(preflight, "before_start", lambda *a: None)


@pytest.mark.parametrize("title", [PACK, PARTIAL])
def test_subtitle_pack_can_be_picked_by_hand(monkeypatch, found, title):
    ids, hit = found(title)
    submit_ok(monkeypatch)
    res = search.guided(ids[1])["results"]
    assert [r["verdict"] for r in res] == ["unsicher"] and search.open_unsure(res) == 1 and search.best_sure(res) is None
    monkeypatch.setattr(mcp, "picks_today", lambda: 0)
    db.set_setting("mcp_pick_daily", "5")
    did = mcp._pick(ids[1], hit["guid"], {"name": "test"})["download_id"]
    d = db.conn().execute("SELECT auto, bundle, state FROM download WHERE id=?", (did,)).fetchone()
    assert (d["auto"], json.loads(d["bundle"]), d["state"]) == (0, [1, 2], "queued")


# --- arrival check ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("tag,verdict", [("Example Saga: Tide", "passed"), ("Example Saga: Tide, Book 3", "passed"), ("Example Saga: Ember, Book 2", "rejected")])
def test_arrival_check_still_notices_the_wrong_volume(tmp_path, monkeypatch, tag, verdict):
    (tmp_path / "a.mp3").write_bytes(b"x")
    monkeypatch.setattr(verify, "probe", lambda f: {"duration": 987 * 60, "bitrate": 64000, "codec": "mp3", "tags": {"title": tag, "album": tag, "artist": "Jane Author"}})
    monkeypatch.setattr(verify, "decodes", lambda f, from_end: True)
    v = verify.verify(book("3"), tmp_path, speech=False, siblings=[SAGA["1"], SAGA["2"], SAGA["4"]])
    assert v["verdict"] == verdict, v["checks"]


def test_numbers_in_tags_of_a_shared_prefix_volume():
    b = {"title": "Example Saga: Tide Part 2", "series": "Example Saga", "sequence": "7"}
    nums = lambda tag: verify._own_numbers(b, tag, scoring.numbers(tag, "Example Saga"), "7", ["Example Saga: Ember"])
    assert not nums("Example Saga: Tide Part 2")
    assert nums("Example Saga: Ember, Book 2") == {"2"}


# --- end to end ------------------------------------------------------------------------------------------------------

@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg fehlt")
@pytest.mark.parametrize("folder", ["", "Example Saga Ember + Tide/"])
def test_real_audio_from_manual_choice_to_library(tmp_path, monkeypatch, found, folder):
    """Generated audio, real search result, download record, split, arrival check and import; only the services are replaced.
    Alphabetical order is not series order, and both volumes are equally long."""
    from abw import abs as abs_mod
    from abw import notify
    ids, hit = found(PACK, (1, 1), 1_000_000)
    c = db.conn()
    c.execute("UPDATE book SET title='Example Saga: Tide' WHERE id=?", (ids[0],))
    c.execute("UPDATE book SET title='Example Saga: Ember' WHERE id=?", (ids[1],))
    submit_ok(monkeypatch)
    monkeypatch.setattr(config, "USENET_COMPLETE_ROOT", tmp_path / "complete")
    monkeypatch.setattr(config, "LIBRARY_ROOT", {**config.LIBRARY_ROOT, "en": tmp_path / "library"})
    monkeypatch.setattr(config, "LIBRARY_TRASH", tmp_path / "trash")
    monkeypatch.setattr(config, "IMPORT_ENABLED", True)
    (tmp_path / "library").mkdir()
    monkeypatch.setattr(verify, "speech_available", lambda: False)
    monkeypatch.setattr(abs_mod, "scan", lambda *a: None)
    monkeypatch.setattr(abs_mod, "sync", lambda *a, **k: None)
    monkeypatch.setattr(notify, "send", lambda *a, **k: None)

    pick = next(r for r in search.guided(ids[0])["results"] if r["guid"] == hit["guid"])
    assert pick["verdict"] == "unsicher" and pick["bundle"] == [1, 2]
    did = search.grab(ids[0], pick)
    src = tmp_path / "complete" / c.execute("SELECT marker FROM download WHERE id=?", (did,)).fetchone()["marker"] / folder
    src.mkdir(parents=True)
    for name, freq in (("Ember", 300), ("Tide", 500)):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration=60", "-b:a", "48k", "-metadata",
                        f"title=Example Saga: {name}", "-metadata", "artist=Jane Author", str(src / f"{name}.mp3")], check=True)
    monkeypatch.setattr(usenet, "status", lambda ids: {"nzo-prefix": {"state": "arrived", "progress": 100}})
    search.track()
    db.set_setting("auto_import", "1")
    try:
        search.verify_arrived()
    finally:
        db.set_setting("auto_import", "0")

    kids = {k["book_id"]: dict(k) for k in c.execute("SELECT * FROM download WHERE parent_id=?", (did,))}
    assert c.execute("SELECT state FROM download WHERE id=?", (did,)).fetchone()["state"] == "split"
    assert {i: k["state"] for i, k in kids.items()} == {ids[0]: "imported", ids[1]: "imported"}, kids
    for i, name in zip(ids, ("Tide", "Ember")):
        files = list(Path(kids[i]["imported_to"]).glob("*.mp3"))
        assert len(files) == 1 and tmp_path / "library" in files[0].parents and name in files[0].parent.name
        assert verify.probe(files[0])["tags"]["title"] == f"Example Saga: {name}"
