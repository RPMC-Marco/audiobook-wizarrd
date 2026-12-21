"""Eigene metadata.json im Buchordner: Grundwert an, mit WRITE_METADATA_JSON aus legt ABW keine an."""
import json

from abw import config, importer


def test_schalter_metadata_json(tmp_path, monkeypatch):
    book = {"title": "Eins", "author": "A", "series": "S", "sequence": "1", "lang": "en", "asin": "A1"}
    importer.write_metadata(tmp_path / "metadata.json", book)
    assert json.loads((tmp_path / "metadata.json").read_text())["series"] == ["S #1"]
    monkeypatch.setattr(config, "WRITE_METADATA_JSON", False)
    importer.write_metadata(tmp_path / "x.json", book)
    assert not (tmp_path / "x.json").exists()
