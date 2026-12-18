"""GitHub #43: ffprobe-Ergebnisse überstehen einen Neustart, sonst misst die erste Downloadliste alle Dateien neu."""
import os

from abw import db, verify


def _counting(monkeypatch) -> list:
    calls = []

    def fake(path):
        calls.append(path)
        return {"duration": 600.0, "tags": {}, "header_lies": False, "profile": ""}
    monkeypatch.setattr(verify, "_probe", fake)
    return calls


def test_ergebnis_kommt_nach_neustart_aus_der_datenbank(tmp_path, monkeypatch):
    db.init()
    f = tmp_path / "a.m4b"
    f.write_bytes(b"x" * 10)
    calls = _counting(monkeypatch)
    assert verify.probe(f)["duration"] == 600.0
    monkeypatch.setattr(verify, "_probed", {})  # wie nach einem Neustart
    assert verify.probe(f)["duration"] == 600.0
    assert len(calls) == 1


def test_geaenderte_datei_wird_neu_gemessen(tmp_path, monkeypatch):
    db.init()
    f = tmp_path / "b.m4b"
    f.write_bytes(b"x" * 10)
    calls = _counting(monkeypatch)
    verify.probe(f)
    f.write_bytes(b"y" * 20)
    os.utime(f, ns=(1, 2))
    monkeypatch.setattr(verify, "_probed", {})
    verify.probe(f)
    assert len(calls) == 2
    assert db.conn().execute("SELECT COUNT(*) FROM probe WHERE path=?", (str(f),)).fetchone()[0] == 1


def test_ohne_tabelle_wird_gemessen(tmp_path, monkeypatch):
    db.init()
    db.conn().execute("DROP TABLE probe")
    try:
        f = tmp_path / "c.m4b"
        f.write_bytes(b"x")
        calls = _counting(monkeypatch)
        assert verify.probe(f)["duration"] == 600.0
        assert len(calls) == 1
    finally:
        db.init()
