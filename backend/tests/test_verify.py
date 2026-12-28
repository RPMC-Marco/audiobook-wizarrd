import pytest

from abw.verify import _result


def c(name, status, text=""):
    return {"name": name, "status": status, "text": text}


def test_all_ok_passes():
    assert _result([c("Dateien", "ok"), c("Laufzeit", "ok")], 1)["verdict"] == "passed"


def test_any_fail_rejects():
    assert _result([c("Dateien", "ok"), c("Laufzeit", "fail")], 1)["verdict"] == "rejected"


def test_warning_goes_to_review():
    assert _result([c("Dateien", "ok"), c("Laufzeit", "warn")], 1)["verdict"] == "review"


def test_tag_warning_alone_passes_when_intro_names_the_book():
    checks = [c("Dateien", "ok"), c("Laufzeit", "ok"), c("Tags", "warn"), c("Ansage", "ok", "Englisch, Titel oder Autor werden genannt. Gehört")]
    assert _result(checks, 1)["verdict"] == "passed"


def _tag_check(monkeypatch, tmp_path, book, album, siblings):
    from abw import verify
    (tmp_path / "Track01.mp3").write_bytes(b"x")
    monkeypatch.setattr(verify, "probe", lambda f: {"duration": book["runtime_min"] * 60, "tags": {"album": album, "artist": "Dan Brown"}})
    monkeypatch.setattr(verify, "decodes", lambda f, end: True)
    monkeypatch.setattr(verify, "_holes", lambda files: "")
    r = verify.verify(book, tmp_path, speech=False, siblings=siblings)
    return next(x for x in r["checks"] if x["name"] == "Tags")


LANGDON = dict(id=1, lang="en", title="The Lost Symbol", author="Dan Brown", series="Robert Langdon", sequence="3", runtime_min=1066)


def test_tags_mit_anderem_band_der_serie_fallen_durch(monkeypatch, tmp_path):
    """17.11.: «Origin (Disc 02)» lag als «The Lost Symbol» im Bestand, die Prüfung warnte nur."""
    t = _tag_check(monkeypatch, tmp_path, LANGDON, "Origin (Disc 02)", ["Angels and Demons", "Origin", "Inferno"])
    assert t["status"] == "fail" and "Origin" in t["text"]


@pytest.mark.parametrize("book, album, siblings", [
    (LANGDON, "The Lost Symbol (Disc 02)", ["Origin", "Inferno"]),  # eigener Titel
    (dict(LANGDON, title="Die Pflicht eines Nachkommen, Buch 6", series="Das Große Spiel", author="Tom Elliot", sequence="6"),
     "Die Pflicht eines Nachkommen (Das Große Spiel 6)", ["Das Große Spiel"]),  # Serie in Klammern, nicht Band 1
    (dict(LANGDON, title="Die drei ??? und die verlorene Zeit", series="Die drei ???", author="Kari Erlhoff", sequence="215"),
     "Folge 215: und die verlorene Zeit", ["Folge 240: und die schwarze Rose"]),  # «Folge» allein ist kein Titel
    (dict(LANGDON, title="Children of Dune", series="Dune", author="Frank Herbert", sequence="3"), "Dune Chronicles 3", ["Dune", "Dune Messiah"]),
])
def test_tags_ohne_fremden_band_bleiben(monkeypatch, tmp_path, book, album, siblings):
    assert _tag_check(monkeypatch, tmp_path, book, album, siblings)["status"] != "fail"


BLACK_WITCH = dict(LANGDON, lang="de", title="Offenbarung - Teil 1", author="Laurie Forest", series="Black Witch", sequence="5.1")


def test_teilband_mit_getrennter_band_und_teilnummer_passt(monkeypatch, tmp_path):
    """19.12.: Band 5.1 verworfen, weil «Offenbarung, Teil 1 (Black Witch 5)» Band 1 und 5 nennt."""
    album = "Offenbarung, Teil 1 (Black Witch 5) (Ungekürzt)"
    assert _tag_check(monkeypatch, tmp_path, BLACK_WITCH, album, [])["status"] != "fail"
    assert _tag_check(monkeypatch, tmp_path, dict(BLACK_WITCH, sequence="5.2"), album, [])["status"] == "fail"
    assert _tag_check(monkeypatch, tmp_path, BLACK_WITCH, "Sturm, Teil 1 (Black Witch 4)", [])["status"] == "fail"


JANE = dict(id=7605, lang="en", title="Judicator Jane 5", author="Brian Rouleau", series="Judicator Jane", sequence="5", runtime_min=943)


def _jane(monkeypatch, tmp_path, minutes, heard):
    from abw import verify
    (tmp_path / "jj5.m4b").write_bytes(b"x")
    monkeypatch.setattr(verify, "probe", lambda f: {"duration": minutes * 60, "tags": {"album": "Judicator Jane 4", "artist": "Brian Rouleau"}})
    monkeypatch.setattr(verify, "decodes", lambda f, end: True)
    monkeypatch.setattr(verify, "_holes", lambda files: "")
    monkeypatch.setattr(verify, "intro", lambda f: {"language": "en", "probability": 0.99, "text": heard})
    return verify.verify(JANE, tmp_path)


def test_falscher_band_im_tag_zaehlt_nicht_wenn_ansage_und_laufzeit_passen(monkeypatch, tmp_path):
    """20.11.: Judicator Jane 5 verworfen, weil der Album-Tag «Judicator Jane 4» lautet; Ansage sagt «Book 5»."""
    r = _jane(monkeypatch, tmp_path, 944, "This is Audible. Judicator Jane, Book 5. Written by Brian Roulot, narrated by Angela Clark.")
    tags = next(x for x in r["checks"] if x["name"] == "Tags")
    assert tags["status"] == "warn" and r["verdict"] != "rejected"


def test_falscher_band_im_tag_bleibt_fail_wenn_ansage_ihn_bestaetigt(monkeypatch, tmp_path):
    r = _jane(monkeypatch, tmp_path, 944, "This is Audible. Judicator Jane, Book Four. Written by Brian Roulot.")
    assert r["verdict"] == "rejected"


def test_falscher_band_im_tag_bleibt_fail_wenn_laufzeit_nicht_passt(monkeypatch, tmp_path):
    r = _jane(monkeypatch, tmp_path, 700, "This is Audible. Judicator Jane, Book 5. Written by Brian Roulot.")
    assert r["verdict"] == "rejected"


def test_gesprochene_zahlwoerter():
    from abw.verify import spoken_numbers
    assert spoken_numbers("Judicator Jane, Book Two Written by", "Judicator Jane") == {"2"}
    assert spoken_numbers("Das Große Spiel, Band drei", "Das Große Spiel") == {"3"}


DAEMON = dict(id=6878, lang="de", title="Dämon der Rache", author="Ben Nevis", series="Die drei ???", sequence="173", runtime_min=70)


def test_dateiteil_im_titel_ist_keine_bandnummer(monkeypatch, tmp_path):
    """21.11.: «173 - Dämon der Rache (Teil 01)» im Titel der ersten Datei galt als Band 1."""
    from abw import verify
    for i in (1, 2):
        (tmp_path / f"{i:02d}.mp3").write_bytes(b"x")
    monkeypatch.setattr(verify, "probe", lambda f: {"duration": 35 * 60, "tags": {
        "title": "173 - Dämon der Rache (Teil 01)", "album": "173/Dämon der Rache", "artist": "Die Drei ???"}})
    monkeypatch.setattr(verify, "decodes", lambda f, end: True)
    monkeypatch.setattr(verify, "_holes", lambda files: "")
    tags = next(x for x in verify.verify(DAEMON, tmp_path, speech=False)["checks"] if x["name"] == "Tags")
    assert tags["status"] != "fail"


VOYAGER = dict(id=3, lang="en", title="Voyager", author="Diana Gabaldon", series="Outlander", sequence="3", runtime_min=70)


@pytest.mark.parametrize("titles,ok", [
    (["part 1", "part 10", "part 2"], True),              # nach Namen sortiert folgt «part 10»
    (["Voyager - Part 001", "Voyager - Part 002"], True),
    (["part 1", "part 1"], False),                        # zählt die Dateien nicht: könnte der Band sein
    (["Outlander Part 1", "Something else 2"], False),
    (["part 1"], False),                                  # einzige Datei
])
def test_dateiteil_ohne_klammern_ist_keine_bandnummer(monkeypatch, tmp_path, titles, ok):
    """Diskussion #46: «Voyager» (Band 3) mit den MP3-Titeln «part 1», «part 2» galt als Band 1."""
    from abw import verify
    for i, _ in enumerate(titles):
        (tmp_path / f"Part {i:03d}.mp3").write_bytes(b"x")
    monkeypatch.setattr(verify, "probe", lambda f: {"duration": 70 * 60 / len(titles), "tags": {
        "title": titles[int(f.stem[-3:])], "album": "Voyager", "artist": "Diana Gabaldon"}})
    monkeypatch.setattr(verify, "decodes", lambda f, end: True)
    monkeypatch.setattr(verify, "_holes", lambda files: "")
    tags = next(x for x in verify.verify(VOYAGER, tmp_path, speech=False)["checks"] if x["name"] == "Tags")
    assert (tags["status"] != "fail") == ok, tags


def _ffmpeg(monkeypatch, err, done_us, duration=1001.04):
    from abw import verify
    import subprocess
    pcm = b"\0" * int(done_us / 1e6 * 2 * verify.PCM_RATE)  # so viel Ton kam beim Dekodieren heraus
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, pcm, err.encode()))
    monkeypatch.setattr(verify, "probe", lambda f: {"duration": duration, "tags": {}})
    return verify


HEADER = "[mp3float @ 0x1] Header missing\n[aist#0:0/mp3 @ 0x2] Error submitting packet to decoder: Invalid data found when processing input\n"


def test_rest_frame_am_ende_ist_kein_schaden(monkeypatch, tmp_path):
    """21.11.: Die drei ??? verworfen, obwohl nur 0,03 s vor dem ID3v1-Tag fehlten."""
    assert _ffmpeg(monkeypatch, HEADER, 29974943).decodes(tmp_path / "x.mp3", True)


def test_fehler_am_anfang_bleibt_schaden(monkeypatch, tmp_path):
    assert not _ffmpeg(monkeypatch, HEADER, 12_000_000).decodes(tmp_path / "x.mp3", False)  # Ton bricht nach 12 s ab


def test_abgebrochenes_ende_bleibt_schaden(monkeypatch, tmp_path):
    assert not _ffmpeg(monkeypatch, HEADER, 12_000_000).decodes(tmp_path / "x.mp3", True)


def test_viele_fehler_am_ende_bleiben_schaden(monkeypatch, tmp_path):
    assert not _ffmpeg(monkeypatch, HEADER * 4, 29974943).decodes(tmp_path / "x.mp3", True)


def test_einzelne_ungueltige_rahmen_am_anfang_sind_kein_schaden(monkeypatch, tmp_path):
    """14.12.: 27 MP3-Hörbücher verworfen, die sich ganz abspielen liessen (3520 von 3520 s)."""
    assert _ffmpeg(monkeypatch, HEADER * 2, 30_000_000).decodes(tmp_path / "x.mp3", False)


def test_xhe_aac_ist_nicht_prüfbar_statt_kaputt(monkeypatch, tmp_path):
    err = "[aac @ 0x1] Error submitting packet to decoder: Not yet implemented in FFmpeg, patches welcome\n"
    v = _ffmpeg(monkeypatch, err, 0)
    assert not v.decodes(tmp_path / "x.m4b", False)
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", err))
    assert v.codec_gap(tmp_path / "x.m4b")



def test_ohne_spracherkennung_wird_die_ansage_uebersprungen(monkeypatch, tmp_path):
    """Schlankes Image ohne faster-whisper: kein Hinweis, der die Ablage aufhält."""
    from abw import verify
    monkeypatch.setattr(verify, "speech_available", lambda: False)
    monkeypatch.setattr(verify, "intro", lambda f: (_ for _ in ()).throw(AssertionError("darf nicht laufen")))
    (tmp_path / "jj5.m4b").write_bytes(b"x")
    monkeypatch.setattr(verify, "probe", lambda f: {"duration": 944 * 60, "tags": {"album": "Judicator Jane 5", "artist": "Brian Rouleau"}})
    monkeypatch.setattr(verify, "decodes", lambda f, end: True)
    monkeypatch.setattr(verify, "_holes", lambda files: "")
    r = verify.verify(JANE, tmp_path)
    ansage = [c for c in r["checks"] if c["name"] == "Ansage"]
    assert ansage and ansage[0]["status"] == "ok" and "nicht installiert" in ansage[0]["text"]


TAGS = "Cannot read BOM value, input too short\nError reading frame TYER, skipped\nIncorrect BOM value\nError reading comment frame, skipped\n"


def test_kaputte_id3_felder_sind_kein_schaden(monkeypatch, tmp_path):
    """14.12.: «High Druid of Shannara: Straken» verworfen, obwohl nur Jahr- und Kommentar-Tag defekt waren."""
    assert _ffmpeg(monkeypatch, TAGS, 30_000_000).decodes(tmp_path / "x.mp3", False)
    assert _ffmpeg(monkeypatch, TAGS * 2, 30_000_000).decodes(tmp_path / "x.mp3", True)
    assert not _ffmpeg(monkeypatch, TAGS + HEADER, 5_000_000).decodes(tmp_path / "x.mp3", False)


def test_other_volume_by_runtime_and_title():
    """Download ist ein anderer Band der Serie: Laufzeit trifft ihn auf die Minute, Tags oder Ansage nennen seinen Titel."""
    from abw.verify import other_volume
    short = [{"name": "Laufzeit", "status": "fail", "kind": "short"}]
    lesser = {"title": "Star Wars: Thrawn Ascendancy: Lesser Evil", "sequence": "17",
              "seq_runtimes": {"17": 1393, "28": 1016, "30": 802}, "seq_titles": {"17": "Lesser Evil", "28": "Thrawn (Star Wars)", "30": "Thrawn: Alliances"}}
    assert other_volume(lesser, short, 1017, "Star Wars: Thrawn A long time ago. Star Wars. Thrawn. By Timothy Zahn")[0] == "28"
    mage = {"title": "Overpowered Level 1 Mage", "sequence": "1", "seq_runtimes": {"1": 837, "2": 541},
            "seq_titles": {"1": "Overpowered Level 1 Mage", "2": "Overpowered Level 1 Mage Book Two: OP MC Cozy Slice of Life Litrpg"}}
    assert other_volume(mage, short, 541, "Overpowered Level 1 Mage Book Two")[0] == "2"
    # Nur die Laufzeit trifft, der Titel des anderen Bandes fällt nicht: keine Aussage
    assert other_volume(lesser, short, 1017, "Lesser Evil by Timothy Zahn") is None
    # Laufzeit passt zum gesuchten Band: nichts zu prüfen
    assert other_volume(mage, [{"name": "Laufzeit", "status": "ok", "kind": "ok"}], 541, "Book Two") is None


def test_spoken_lang_from_intro_phrases():
    from abw.verify import spoken_lang
    assert spoken_lang("James Islington Hierarchy The Strength of the Few Aus dem Englischen übersetzt von Gerda M. Pum Gelesen von Stefan Kaminski") == "de"
    assert spoken_lang("Written by Sean Sears, read by Tim Drew") == "en"
    assert spoken_lang("The Strength of the Few") is None


OPF = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
<dc:identifier opf:scheme="ISBN">9798855434477</dc:identifier>
<dc:identifier opf:scheme="ASIN">{asin}</dc:identifier></metadata></package>"""


def _opf(monkeypatch, tmp_path, album, asin, book=None):
    from abw import verify
    (tmp_path / "metadata.opf").write_text(OPF.format(asin=asin), encoding="utf-8")
    book = book or dict(LANGDON, asin="B0LOSTSYM1")
    monkeypatch.setattr(verify, "probe", lambda f: {"duration": book["runtime_min"] * 60, "tags": {"album": album, "artist": "Dan Brown"}})
    monkeypatch.setattr(verify, "decodes", lambda f, end: True)
    monkeypatch.setattr(verify, "_holes", lambda files: "")
    (tmp_path / "Track01.mp3").write_bytes(b"x")
    return verify.verify(book, tmp_path, speech=False)


def _check(r, name):
    return next((x for x in r["checks"] if x["name"] == name), None)


def test_opf_mit_gesuchter_asin_bestaetigt_unklare_tags(monkeypatch, tmp_path):
    """Scout-Idee 1: Release-Gruppen legen eine metadata.opf mit ASIN bei."""
    r = _opf(monkeypatch, tmp_path, "Symbol", "B0LOSTSYM1")
    assert _check(r, "OPF")["status"] == "ok" and _check(r, "Tags")["status"] == "ok" and r["verdict"] == "passed"


def test_opf_entschaerft_falschen_band_im_tag(monkeypatch, tmp_path):
    r = _opf(monkeypatch, tmp_path, "Robert Langdon 4", "B0LOSTSYM1")
    assert _check(r, "Tags")["status"] == "warn" and r["verdict"] == "review"


def test_opf_mit_anderem_band_der_serie_faellt_durch(monkeypatch, tmp_path):
    from abw import db
    db.init()
    c = db.conn()
    sid = c.execute("INSERT INTO series(name, norm) VALUES('OPF Serie', 'opfserie')").lastrowid
    eid = c.execute("INSERT INTO edition(series_id, lang, name, norm) VALUES(?, 'en', 'OPF Serie', 'opfserieen')", (sid,)).lastrowid
    own = c.execute("INSERT INTO book(edition_id, lang, title, asin, sequence) VALUES(?, 'en', 'The Lost Symbol', 'B0LOSTSYM1', '3')", (eid,)).lastrowid
    c.execute("INSERT INTO book(edition_id, lang, title, asin, sequence) VALUES(?, 'en', 'Inferno', 'B0INFERNO1', '4')", (eid,))
    try:
        r = _opf(monkeypatch, tmp_path, "The Lost Symbol", "B0INFERNO1", dict(LANGDON, id=own, asin="B0LOSTSYM1", edition_id=eid))
        assert _check(r, "OPF")["status"] == "fail" and "Band 4" in _check(r, "OPF")["text"] and r["verdict"] == "rejected"
        # Unbekannte andere ASIN (andere Ausgabe, E-Book): ohne Wirkung
        r = _opf(monkeypatch, tmp_path, "The Lost Symbol", "B0UNBEKANN", dict(LANGDON, id=own, asin="B0LOSTSYM1", edition_id=eid))
        assert _check(r, "OPF")["status"] == "ok" and r["verdict"] == "passed"
    finally:
        c.execute("DELETE FROM book WHERE edition_id=?", (eid,))
        c.execute("DELETE FROM edition WHERE id=?", (eid,))
        c.execute("DELETE FROM series WHERE id=?", (sid,))


def test_opf_aus_ebook_ohne_asin_wird_uebergangen(tmp_path):
    from abw import verify
    (tmp_path / "Buch.opf").write_text('<dc:identifier opf:scheme="calibre">5</dc:identifier><dc:identifier opf:scheme="ISBN">9780345519597</dc:identifier>')
    assert verify.opf_asins(tmp_path) == set()


def test_teilband_mit_nur_der_teilnummer_passt(monkeypatch, tmp_path):
    """20.12.: «Black Witch - Offenbarung - Teil 1» galt als Band 1."""
    assert _tag_check(monkeypatch, tmp_path, BLACK_WITCH, "Black Witch - Offenbarung - Teil 1", [])["status"] != "fail"
    assert _tag_check(monkeypatch, tmp_path, dict(BLACK_WITCH, sequence="5.2"), "Black Witch - Offenbarung - Teil 1", [])["status"] == "fail"
    assert _tag_check(monkeypatch, tmp_path, BLACK_WITCH, "Black Witch 1", [])["status"] == "fail"  # Band 1, nicht Teil 1
