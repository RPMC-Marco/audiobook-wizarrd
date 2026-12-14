"""MP3-Köpfe mit falscher Länge: die Länge wird dann durch Dekodieren gemessen (Rad der Zeit 9, 14.12.)."""
from pathlib import Path

from abw import verify


def test_implausible():
    # 9,6 MB bei 128 kbit/s sind 10 min, der Kopf nannte 5 h 50 min
    assert verify.implausible(20996.5, 9_599_267, "128000")
    assert not verify.implausible(600, 9_599_267, "128000")
    assert not verify.implausible(20996.5, 9_599_267, None)
    assert not verify.implausible(20996.5, 9_599_267, "N/A")


def test_probe_decodes_when_header_lies(monkeypatch, tmp_path: Path):
    f = tmp_path / "a.mp3"
    f.write_bytes(b"x" * 9_599_267)

    class Out:
        returncode = 0
        stdout = '{"format": {"duration": "20996.5"}, "streams": [{"bit_rate": "128000"}]}'
    monkeypatch.setattr(verify.subprocess, "run", lambda *a, **k: Out())
    monkeypatch.setattr(verify, "decoded_seconds", lambda p: 599.9)
    assert verify._probe(f)["duration"] == 599.9
