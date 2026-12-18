"""Tests arbeiten nie mit der echten Datenbank: Datenordner vor dem ersten Import umlenken."""
import os
import sys
import tempfile
from pathlib import Path

os.environ["ABW_DATA_DIR"] = tempfile.mkdtemp(prefix="abw-test-")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugins"))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _spracherkennung_wie_im_image(monkeypatch):
    """Die Tests prüfen die Ansage mit nachgebildetem Whisper; ob faster-whisper hier installiert ist, spielt keine Rolle."""
    from abw import verify
    monkeypatch.setattr(verify, "speech_available", lambda: True)


@pytest.fixture(autouse=True)
def _keine_audible_suche_in_der_pruefung(monkeypatch):
    """Die Ankunftsprüfung fragt bei abweichendem Sprecher Audible nach anderen Ausgaben; Tests laufen ohne Netz."""
    from abw import verify
    monkeypatch.setattr(verify, "other_edition", lambda book, minutes, text: None)
