"""Zusammengesetzte Meldungen, die auf Englisch und Französisch früher ganz oder halb deutsch blieben."""
import re

import pytest

from abw import i18n, listening

GERMAN = re.compile(r"[äöüß]|\b(?:Band|Bände|Bänden|Alle|abgelegt|nicht|möglich|Doppelt|Dateien|Ton|geschnitten|Sammelband|unbekannter|erreichbar|nennt|Ersetzen|Kopieren)\b")


@pytest.mark.parametrize("text", [
    "Sammelband Band 3–9, enthält Band 9: wird nach dem Download in Einzelbände aufgeteilt",
    "Sammelband nennt die Titel der Bände 1–3, enthält Band 2: wird nach dem Download in Einzelbände aufgeteilt",
    "Ersetzen nicht möglich: x",
    "Audible oder Audiobookshelf ist gerade nicht erreichbar: timed out",
    "2 Dateien zu einer M4B, 12 h 43 min, Ton übernommen",
    "2 Dateien zu einer M4B, 12 h 43 min, Ton 128 kbit/s",
    "Doppelt",
    "Band 1–5 nach den Kapiteltiteln geschnitten. Alle Bände abgelegt. Sammelband in den Papierkorb verschoben (2026-12-27/en/x)",
    "Band 1–5 an den Kapitelgrenzen geschnitten. 2 von 5 Bänden nicht abgelegt (Prüfung durchgefallen oder verworfen); der Sammelband bleibt im Bestand.",
    "Alle Bände abgelegt, Papierkorb nicht möglich: Im Papierkorb liegt heute schon ein Ordner dieses Sammelbands",
    "Kopieren fehlgeschlagen: x",
    "ntfy erreichbar",
    "SABnzbd lehnt ab: unbekannter Grund",
    "Die Serie gibt es im Bestand nicht mehr",
])
@pytest.mark.parametrize("to", ["en", "fr"])
def test_meldung_bleibt_nicht_deutsch(text, to):
    # é und è sind französisch, ä, ö, ü und ß nie
    assert not GERMAN.search(i18n.tr(text, to)), i18n.tr(text, to)


def test_monatsname_in_der_sprache_der_anfrage():
    names = {}
    for code in ("de", "en", "fr"):
        token = i18n.lang.set(code)
        try:
            names[code] = listening.month_name(12), listening.month_name(3)
        finally:
            i18n.lang.reset(token)
    assert names == {"de": ("Dezember", "März"), "en": ("December", "March"), "fr": ("décembre", "mars")}
    assert i18n.tr("Juli", "en") == "Juli"  # kann auch ein Benutzername sein


def test_kontenuebernahme_nennt_den_grund_in_der_sprache(monkeypatch):
    from abw import api, auth
    monkeypatch.setattr(api, "abs_user_list", lambda: [{"id": "a", "username": "Kim", "isActive": True, "linked": None, "skip_all": False}])

    def fail(a):
        raise ValueError("Bitte anmelden.")
    monkeypatch.setattr(auth, "import_abs", fail)
    token = i18n.lang.set("en")
    try:
        got = api.abs_user_import(api.AbsImport())["errors"]
    finally:
        i18n.lang.reset(token)
    assert got == ["Kim: " + i18n.tr("Bitte anmelden.", "en")] and "Bitte" not in got[0]


def test_metadaten_luecken_werden_uebersetzt():
    from abw import api
    assert api.TRANSLATE.match("/api/gaps") and api.TRANSLATE.match("/api/gaps/fill")
    assert i18n.tr_tree({"fill": "Fehler: x", "title": "Fehler: x"}, "en") == {"fill": "Error: x", "title": "Fehler: x"}


def test_ablageregeln_zeigen_uebersetzte_werte(monkeypatch):
    from abw import api, placement
    monkeypatch.setattr(placement, "values", lambda: {"genre": ["Geschichte", "History"], "tag": ["Drachen"]})
    token = i18n.lang.set("en")
    try:
        got = api.placement_get()
    finally:
        i18n.lang.reset(token)
    assert got["values"]["tag"] == ["Drachen"] and got["names"] == {"Geschichte": "History (Geschichte)", "Drachen": "Dragons"}
