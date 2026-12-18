"""Jede Einstellung hat in der Oberfläche einen Ort: das Verzeichnis frontend/src/settings/registry.ts nennt jeden Wert
aus config.FIELDS und db.DEFAULTS, damit die Suche «Wo ist …?» ihn findet und nichts ohne Oberfläche bleibt."""
import re
from pathlib import Path

import pytest

from abw import config, db, langs

REGISTRY = Path(__file__).resolve().parents[2] / "frontend/src/settings/registry.ts"
# Nur intern gespeichert, keine Einstellung: Abschluss des Assistenten
INTERNAL = {"setup_done"}


def _keys() -> set[str]:
    if not REGISTRY.is_file():
        pytest.skip("frontend fehlt (nur im Repo)")
    text = REGISTRY.read_text(encoding="utf-8")
    found: set[str] = set()
    for group in re.findall(r"keys: \[([^\]]*)\]", text):
        for key in re.findall(r"'([^']+)'", group):
            if "*" in key:
                # Platzhalter für die Sprache (ABS_LIBRARY_*) oder die Funktion (feature_*)
                parts = [x.code.upper() for x in langs.LANGS] if key.isupper() else list(db.FEATURES)
                found |= {key.replace("*", p) for p in parts}
            else:
                found.add(key)
    return found


def test_jeder_wert_des_servers_hat_einen_ort():
    have = _keys()
    missing = [k for k in [*config.FIELDS, *db.DEFAULTS] if k not in have and k not in INTERNAL]
    assert missing == [], f"In registry.ts ohne Ort: {missing}"


def test_keine_veralteten_eintraege():
    """Ein Eintrag im Verzeichnis, den es auf dem Server nicht mehr gibt, zeigte auf eine tote Stelle."""
    known = {*config.FIELDS, *db.DEFAULTS}
    assert sorted(k for k in _keys() if k not in known) == []
