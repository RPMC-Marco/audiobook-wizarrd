"""Sicherheitsprüfung: Dateilisten aus Torrent und NZB, Regeln, Betriebsart «nur melden» und «sperren»."""
import pytest

from abw import db, preflight


def _benc(x) -> bytes:
    if isinstance(x, int):
        return b"i%de" % x
    if isinstance(x, (bytes, str)):
        b = x.encode() if isinstance(x, str) else x
        return b"%d:%s" % (len(b), b)
    if isinstance(x, list):
        return b"l" + b"".join(_benc(v) for v in x) + b"e"
    return b"d" + b"".join(_benc(k) + _benc(v) for k, v in sorted(x.items())) + b"e"


def _torrent(files):
    return _benc({"announce": "x", "info": {"name": "Buch", "piece length": 16384, "pieces": "x" * 20,
                                            "files": [{"length": s, "path": p.split("/")} for p, s in files]}})


def test_dateiliste_aus_torrent_und_nzb():
    t = _torrent([("CD1/01.mp3", 5_000_000), ("cover.jpg", 1000)])
    assert preflight.torrent_files(t) == [("CD1/01.mp3", 5_000_000), ("cover.jpg", 1000)]
    assert preflight.torrent_files(_benc({"info": {"name": "Buch.m4b", "length": 42}})) == [("Buch.m4b", 42)]
    assert preflight.torrent_files(b"kaputt") is None
    nzb = b'''<nzb><file subject="[1/2] - &quot;Buch.part1.rar&quot; yEnc (1/3)"><segments><segment bytes="100">a</segment><segment bytes="50">b</segment></segments></file>
    <file subject="abc123def (1/1)"><segments><segment bytes="9">c</segment></segments></file></nzb>'''
    assert preflight.nzb_files(nzb) == [("Buch.part1.rar", 150)]
    assert preflight.nzb_files(b'<nzb><file subject="a8f7e6 (1/1)"></file></nzb>') is None  # verschleiert


@pytest.mark.parametrize("files, kind, verdict, word", [
    ([("Buch.mp3", 300_000_000)], "torrent", "ok", None),
    ([("Buch.mp3.exe", 3_000_000)], "torrent", "block", "Ausführbare"),
    ([("Setup.exe", 1_000), ("Buch.m4b", 300_000_000)], "folder", "block", "Ausführbare"),
    ([("Buch.rar", 300_000_000)], "torrent", "warn", "Archiv"),
    ([("Buch.part1.rar", 300_000_000)], "usenet", "ok", None),  # Archive gehören bei NZBs dazu
    ([("Buch.mkv", 900_000_000), ("intro.mp3", 9_000_000)], "torrent", "warn", "Audiodateien"),
    ([("Buch.mp3", 20_000_000)], "torrent", "warn", "zu wenig"),  # 20 MB für 10 h
    ([("Buch.m4b", 300_000_000), ("Buch.par2", 900_000_000), ("Buch.r00", 50_000_000)], "folder", "ok", None),  # Beiwerk zählt nicht
])
def test_regeln(files, kind, verdict, word):
    r = preflight.inspect(files, 600, kind)
    assert r["verdict"] == verdict
    if word:
        assert word in r["findings"][0]["text"]


def test_nur_melden_und_sperren(tmp_path):
    db.init()
    c = db.conn()
    c.execute("DELETE FROM preflight_log")
    book = {"id": 4711, "runtime_min": 600}
    bad = [("Buch.mp3.exe", 3_000_000)]
    preflight.before_start(book, {"title": "Fake", "guid": "g1"}, "torrent", "abw-4711-a", bad)  # «log»: kein Fehler
    assert tuple(c.execute("SELECT verdict, mode FROM preflight_log WHERE guid='g1'").fetchone()) == ("block", "log")
    (tmp_path / "Setup.exe").write_bytes(b"x")
    assert preflight.after_arrival({"release_title": "Fake", "marker": "abw-4711-a"}, book, tmp_path) == []
    db.set_setting("preflight_mode", "enforce")
    try:
        with pytest.raises(preflight.Blocked):
            preflight.before_start(book, {"title": "Fake", "guid": "g2"}, "torrent", "abw-4711-b", bad)
        checks = preflight.after_arrival({"release_title": "Fake", "marker": "abw-4711-b"}, book, tmp_path)
        assert checks[0]["name"] == "Sicherheit" and checks[0]["status"] == "fail"
    finally:
        db.set_setting("preflight_mode", "log")
    ov = preflight.overview()
    assert ov["mode"] == "log" and ov["counts"]["block"] == 4 and ov["items"][0]["findings"][0]["level"] == "block"


def test_torrent_wird_nach_dem_abruf_geprueft():
    db.init()
    db.set_setting("preflight_mode", "enforce")
    try:
        preflight.expect("abw-1-t", {"id": 1, "runtime_min": 600}, {"title": "Fake", "guid": "gt"})
        with pytest.raises(preflight.Blocked):
            preflight.on_fetch("abw-1-t", {"file": _torrent([("Buch.mp3.exe", 3_000_000)])})
        preflight.on_fetch("abw-1-t", {"file": _torrent([("Buch.mp3.exe", 3_000_000)])})  # nur einmal angemeldet: kein Fehler
        preflight.expect("abw-1-m", {"id": 1, "runtime_min": 600}, {"title": "Magnet", "guid": "gm"})
        preflight.on_fetch("abw-1-m", {"magnet": "magnet:?xt=urn:btih:" + "a" * 40})  # ohne Dateiliste: erst nach der Ankunft
    finally:
        db.set_setting("preflight_mode", "log")
