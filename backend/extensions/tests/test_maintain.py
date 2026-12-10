from abw_ext import maintain, match


def _cand(region, asin, title, narrator, runtime, language="english", abridged=False, sequence="1"):
    return {"region": region, "publisher": "Example Press", "abridged": abridged, "product": {
        "asin": asin, "title": title, "language": language, "runtime_length_min": runtime,
        "authors": [{"name": "Ada"}], "narrators": [{"name": n} for n in narrator.split(", ")],
        "series": [{"title": "Sample", "sequence": sequence}],
    }}


def _book(**extra):
    base = {"lang": "en", "title": "Sample Tale", "subtitle": "Unabridged", "author": "Ada", "narrator": "Neil",
            "seq": 1, "sequence": "1", "series": "Sample", "runtime_min": 600, "asin": "B0US111111", "rel_path": "Ada/Sample Tale"}
    base.update(extra)
    return base


def test_canadian_equivalent_keeps_the_original_identifier():
    book = _book()
    found = [
        _cand("us", "B0US111111", "Sample Tale", "Neil", 600),
        _cand("ca", "B0CA111111", "Sample Tale", "Neil", 601),
    ]
    ranked = match.rank(book, found)
    chosen = match.proposal(book, ranked)
    assert chosen["action"] == "propose_canadian"
    assert chosen["proposed_asin"] == "B0CA111111"
    assert chosen["original_asin"] == "B0US111111"
    assert chosen["apply"] is False


def test_different_canadian_recording_is_not_forced():
    book = _book()
    found = [
        _cand("us", "B0US111111", "Sample Tale", "Neil", 600),
        _cand("ca", "B0CA999999", "Sample Tale", "Someone Else", 900),
    ]
    chosen = match.proposal(book, match.rank(book, found))
    assert chosen["action"] == "canadian_recording_differs"
    assert chosen["proposed_asin"] is None
    assert chosen["original_asin"] == "B0US111111"


def test_duration_translation_and_abridgement_do_not_match():
    duration_only = match.rank(_book(), [_cand("ca", "B0CA222222", "Totally Different", "Neil", 600)])
    assert duration_only[0]["equivalent"] is False
    translated = match.rank(_book(), [_cand("ca", "B0DE333333", "Sample Tale", "Neil", 600, language="german")])
    assert translated[0]["verdict"] == "reject"
    abridged = match.rank(_book(), [_cand("ca", "B0AB444444", "Sample Tale", "Neil", 600, abridged=True)])
    assert abridged[0]["verdict"] == "reject"
    hinted = match.rank(_book(title="Wrong Embedded Title"), [_cand("ca", "B0CA111111", "Sample Tale", "Neil", 600)])
    assert hinted[0]["verdict"] == "reject"


def test_chapters_keep_aligned_timestamps_and_reject_a_bad_duration():
    own = [{"title": f"Chapter {i}", "start": i * 10.0, "end": (i + 1) * 10.0} for i in range(4)]
    theirs = [{"title": f"Part {i}", "start": i * 10.0} for i in range(4)]
    plan = maintain.chapter_plan(40, own, theirs, "ca", runtime_s=40)
    assert plan["mode"] == "titles"
    assert plan["chapters"][0]["start"] == 0 and plan["chapters"][0]["title"] == "Part 0"
    assert maintain.chapter_plan(10000, own, theirs, "ca", runtime_s=40)["mode"] == "reject"
    assert maintain.chapter_plan(40, [], theirs, "us", runtime_s=40)["reason"].endswith("region ca")
    full = maintain.chapter_plan(40, [], theirs, "ca", runtime_s=40)
    assert full["mode"] == "full" and full["apply"] is False
    broken = maintain.chapter_plan(40, [], [{"title": "X"}], "ca", runtime_s=40)
    assert broken["mode"] == "reject"
