import pytest

from abw import config, ebook, plugins

from test_ebook_fetch import make_epub, setup


class FakeSource:
    """E-Book-Quelle einer Erweiterung, die direkt lädt (ohne Download-Client)."""
    key, name = "direkt", "Direktquelle"

    def __init__(self, root, title="Matt Dinniman - Dungeon Crawler Carl [EPUB]"):
        self.root, self.title, self.searched, self.fetched = root, title, [], []

    def configured(self):
        return True

    def search(self, book, queries):
        self.searched.append(queries)
        return [{"guid": "d1", "title": self.title, "size": 1_000_000, "indexer": "Buchquelle", "grabs": 0}], []

    def known(self, guid):
        return guid == "d1"

    def folder(self, marker):
        return self.root / marker

    def fetch(self, guid, marker):
        self.fetched.append(guid)
        self.folder(marker).mkdir(parents=True)
        make_epub(self.folder(marker) / "book.epub", "Dungeon Crawler Carl")
        return self.folder(marker)


@pytest.fixture
def source(tmp_path, monkeypatch):
    plugins.reset()
    monkeypatch.setattr(plugins, "_loaded", True)  # keine Erweiterungen von der Platte
    src = FakeSource(tmp_path / "direkt")
    plugins.add_ebook_source(src)
    yield src
    plugins.reset()


def test_erweiterung_vor_torrent_und_ohne_download_client(tmp_path, monkeypatch, source):
    folder, _, c = setup(tmp_path, monkeypatch)
    monkeypatch.setattr(ebook.usenet, "configured", lambda: False)
    monkeypatch.setattr(ebook, "torrent_ready", lambda: True)
    monkeypatch.setattr(ebook, "_query", lambda *a: pytest.fail("Torrent-Quellen nur ohne ladbaren Treffer"))
    monkeypatch.setattr(ebook.torrent, "submit", lambda *a, **k: pytest.fail("kein Torrent für Treffer der Erweiterung"))
    r = ebook.request(1)
    assert r["started"] and source.fetched == ["d1"] and source.searched
    job = dict(c.execute("SELECT * FROM ebook_job WHERE guid='d1'").fetchone())
    assert (job["source"], job["state"], job["client_id"]) == ("direkt", "arrived", None)
    assert ebook.finish(job) == "done"
    assert sorted(p.name for p in folder.iterdir()) == ["Dungeon Crawler Carl.epub", "a.m4b"]
    assert not source.folder(job["marker"]).exists()  # Ordner der Erweiterung wird nach der Prüfung gelöscht


def test_fehler_beim_laden_startet_nichts(tmp_path, monkeypatch, source):
    _, _, c = setup(tmp_path, monkeypatch)
    monkeypatch.setattr(ebook.usenet, "configured", lambda: False)
    monkeypatch.setattr(ebook, "torrent_ready", lambda: False)

    def boom(guid, marker):
        raise ValueError("Der Dienst antwortet mit 502")
    monkeypatch.setattr(source, "fetch", boom)
    r = ebook.request(1)
    assert not r["started"] and "502" in r["message"]
    assert c.execute("SELECT COUNT(*) FROM ebook_job").fetchone()[0] == 0


def test_handauswahl(tmp_path, monkeypatch, source):
    _, _, c = setup(tmp_path, monkeypatch)
    with pytest.raises(LookupError):
        ebook.grab(1, {"guid": "weg", "title": "x", "source": "direkt"})  # der Erweiterung unbekannt
    r = ebook.grab(1, {"guid": "d1", "title": "Matt Dinniman - Dungeon Crawler Carl [EPUB]", "source": "direkt"})
    assert r["started"] and source.fetched == ["d1"]
    assert tuple(c.execute("SELECT state, manual FROM ebook_job WHERE guid='d1'").fetchone()) == ("arrived", 1)


def test_rangfolge_bei_gleicher_bewertung():
    hits = [{"source": s, "verdict": "sicher", "score": 80, "grabs": 0} for s in ("torrent", "direkt", "usenet")]
    order = sorted(hits, key=lambda h: (ebook.RANK[h["verdict"]], ebook.SOURCE_ORDER.get(h["source"], 1), -h["score"], -h["grabs"]))
    assert [h["source"] for h in order] == ["usenet", "direkt", "torrent"]


def test_feste_kennungen_sind_geschuetzt(source):
    with pytest.raises(ValueError):
        plugins.add_ebook_source(type("X", (), {"key": "torrent"})())
