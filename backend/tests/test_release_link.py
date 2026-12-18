"""Gespeicherte Treffer behalten ihre Download-Adresse über die Stunde im Speicher und über einen Neustart hinaus,
aber nie mit einem API-Schlüssel in der Datenbank."""
from datetime import datetime, timedelta, timezone

import pytest

from abw import config, db, links, torrent, usenet

PROWLARR_KEY = "prowlarrgeheim123"  # gitleaks:allow (Testwert)
NZ_KEY = "newznabgeheim456"  # gitleaks:allow (Testwert)


@pytest.fixture(autouse=True)
def _keys(monkeypatch):
    db.init()
    db.conn().execute("DELETE FROM release_link")
    monkeypatch.setattr(config, "secret", lambda name: PROWLARR_KEY if name == "PROWLARR_API_KEY" else "")
    monkeypatch.setattr(config, "NEWZNAB_INDEXERS", [{"name": "Geek", "url": "https://geek.example", "key": NZ_KEY, "cats": []}])
    torrent._releases.clear()
    usenet._releases.clear()


def _dump() -> str:
    return " ".join(r["data"] for r in db.conn().execute("SELECT data FROM release_link"))


def test_prowlarr_adresse_ohne_schluessel_und_nach_neustart_abrufbar():
    raw = {"guid": "http://audiobookbay.is/abss/the-book/", "title": "The Book", "protocol": "torrent",
           "downloadUrl": f"http://prowlarr:9696/17/download?apikey={PROWLARR_KEY}&link=abc%2Bdef&file=The+Book"}
    torrent._releases[raw["guid"]] = (0, raw)
    links.save_results([{"guid": raw["guid"], "source": "audiobookbay"}])
    assert PROWLARR_KEY not in _dump()
    torrent._releases.clear()  # Neustart: Speicher leer
    assert torrent.known(raw["guid"])
    assert torrent._releases[raw["guid"]][1]["downloadUrl"] == "http://prowlarr:9696/17/download?link=abc%2Bdef&file=The+Book"


def test_schluessel_am_ende_der_adresse():
    raw = {"guid": "u1", "downloadUrl": f"http://prowlarr:9696/18/download?link=x&apikey={PROWLARR_KEY}"}
    links.save("usenet", [raw])
    assert links.load("usenet", "u1")["downloadUrl"] == "http://prowlarr:9696/18/download?link=x"


def test_newznab_schluessel_als_platzhalter():
    raw = {"guid": "nz1", "newznab": "https://geek.example", "downloadUrl": f"https://geek.example/api?t=get&id=1&apikey={NZ_KEY}"}
    usenet._releases["nz1"] = (0, raw)
    links.save_results([{"guid": "nz1", "source": "usenet"}])
    assert NZ_KEY not in _dump() and links.KEY in _dump()
    usenet._releases.clear()
    assert usenet._hit("nz1")[1]["downloadUrl"] == raw["downloadUrl"]


def test_ausgetragener_newznab_indexer_gilt_als_unbekannt(monkeypatch):
    links.save("usenet", [{"guid": "nz2", "newznab": "https://geek.example", "downloadUrl": f"https://geek.example/get?r={NZ_KEY}"}])
    monkeypatch.setattr(config, "NEWZNAB_INDEXERS", [])
    assert not usenet.known("nz2")


def test_unbekannter_schluessel_wird_nicht_gespeichert():
    # Schlüssel steckt an einer Stelle, die clean nicht kennt: lieber nicht speichern
    links.save("usenet", [{"guid": "x", "downloadUrl": f"http://prowlarr:9696/1/download?key={PROWLARR_KEY}"}])
    assert links.load("usenet", "x") is None


def test_magnet_bleibt_und_quellen_getrennt():
    links.save("audiobookbay", [{"guid": "m1", "magnetUrl": "magnet:?xt=urn:btih:" + "a" * 40}])
    assert links.load("torrent", "m1")["magnetUrl"].startswith("magnet:")
    assert links.load("usenet", "m1") is None
    assert links.load("myplugin", "m1") is None


def test_alte_eintraege_laufen_ab():
    links.save("usenet", [{"guid": "alt", "downloadUrl": "http://prowlarr:9696/1/download?link=a"}])
    old = (datetime.now(timezone.utc) - timedelta(days=links.KEEP_DAYS + 1)).isoformat()
    db.conn().execute("UPDATE release_link SET saved=? WHERE guid='alt'", (old,))
    assert links.load("usenet", "alt") is None
    links.save("usenet", [])
    assert not db.conn().execute("SELECT 1 FROM release_link WHERE guid='alt'").fetchone()
