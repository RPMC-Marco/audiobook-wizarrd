"""Weitere Download-Clients: NZBGet, Transmission, Deluge, Debrid. Antworten nachgebildet, keine echten Dienste."""
import time

import httpx
import pytest

from abw import config, dlclients, torrent, usenet


def test_nzbget_auftrag_und_stand(monkeypatch):
    calls = []

    def call(self, method, *params):
        calls.append((method, params))
        if method == "append":
            return 17
        if method == "listgroups":
            return [{"NZBID": 17, "Status": "DOWNLOADING", "FileSizeMB": 100, "RemainingSizeMB": 25}]
        if method == "history":
            return [{"NZBID": 18, "Status": "SUCCESS/ALL", "FinalDir": "/dl/abw-2"}, {"NZBID": 19, "Status": "FAILURE/PAR"}]
    monkeypatch.setattr(dlclients.NZBGet, "call", call)
    monkeypatch.setattr(config, "USENET_CLIENT", "nzbget")
    assert usenet.submit(b"<nzb/>", "abw-1-x") == "17"
    assert calls[0][1][0] == "abw-1-x.nzb" and calls[0][1][2] == config.SAB_CATEGORY
    st = usenet.status({"17", "18", "19"})
    assert st["17"]["state"] == "downloading" and abs(st["17"]["progress"] - 0.75) < 0.01
    assert st["18"] == {"state": "arrived", "progress": 1.0, "path": "/dl/abw-2"} and st["19"]["state"] == "failed"


def test_transmission_sitzung_und_stand(monkeypatch):
    seen = []

    class R:
        def __init__(self, code, data=None, sid=""):
            self.status_code, self._d, self.headers = code, data, {"X-Transmission-Session-Id": sid}

        def raise_for_status(self):
            return self

        def json(self):
            return self._d

    def post(url, json, auth, timeout, headers):
        seen.append(headers["X-Transmission-Session-Id"])
        if not headers["X-Transmission-Session-Id"]:
            return R(409, sid="abc")
        if json["method"] == "torrent-add":
            assert json["arguments"]["download-dir"].endswith("/abw-1-x") and json["arguments"]["labels"] == ["abw-1-x"]
            return R(200, {"result": "success", "arguments": {"torrent-added": {"hashString": "h1"}}})
        return R(200, {"result": "success", "arguments": {"torrents": [
            {"hashString": "h1", "percentDone": 1.0, "status": 6, "error": 0, "addedDate": 1, "activityDate": 2, "metadataPercentComplete": 1}]}})
    monkeypatch.setattr(dlclients.httpx, "post", post)
    monkeypatch.setattr(config, "QBIT_URL", "http://tr:9091")
    monkeypatch.setattr(config, "QBIT_SAVE_ROOT", "/downloads")
    t = dlclients.Transmission(user="", password="")
    assert t.url == "http://tr:9091/transmission/rpc"
    assert t.add({"magnet": "magnet:?xt=urn:btih:x"}, "abw-1-x") == "h1" and seen[:2] == ["", "abc"]
    assert t.get("h1", "abw-1-x")["state"] == "done"


def test_deluge_zustaende(monkeypatch):
    d = dlclients.Deluge.__new__(dlclients.Deluge)
    answers = {"a": {"progress": 0, "state": "Downloading", "total_size": 0, "time_added": time.time()},
               "b": {"progress": 50.0, "state": "Downloading", "total_size": 10, "time_added": 1, "time_since_transfer": 5},
               "c": {"progress": 100.0, "state": "Seeding", "total_size": 10, "time_added": 1},
               "e": {"progress": 3.0, "state": "Error", "total_size": 10, "time_added": 1, "message": "Kaputt"}}
    d.call = lambda method, *p: answers.get(p[0])
    assert d.get("a", "")["state"] == "meta"
    b = d.get("b", "")
    assert b["state"] == "downloading" and b["progress"] == 0.5 and time.time() - b["last_activity"] < 10
    assert d.get("c", "")["state"] == "done" and d.get("e", "")["error"] == "Kaputt" and d.get("x", "") is None


class FakeClient:
    def __init__(self, states):
        self.states, self.stopped, self.removed = states, [], []

    def get(self, cid, marker):
        return self.states.get(cid)

    def stop(self, cid):
        self.stopped.append(cid)

    def remove(self, cid, delete):
        self.removed.append((cid, delete))


def test_stand_fuer_alle_clients():
    now = time.time()
    fc = FakeClient({"done": {"state": "done", "progress": 1, "added_on": now},
                     "meta": {"state": "meta", "progress": 0, "added_on": now - 3600},
                     "slow": {"state": "downloading", "progress": 0.4, "added_on": now - 90000, "last_activity": now - 50000},
                     "run": {"state": "downloading", "progress": 0.4, "added_on": now, "last_activity": now}})
    rows = [{"id": i, "client_id": c, "marker": f"abw-{i}"} for i, c in enumerate(("done", "meta", "slow", "run", "weg"))]
    st = torrent.status_generic(rows, fc)
    assert st[0]["state"] == "arrived" and fc.stopped == ["done"]
    assert st[1]["state"] == "failed" and "keine Quelle" in st[1]["error"]
    assert st[2]["state"] == "failed" and "40 %" in st[2]["error"]
    assert st[3] == {"state": "downloading", "progress": 0.4}
    assert st[4]["state"] == "failed"
    assert ("meta", True) in fc.removed and ("slow", True) in fc.removed


def test_debrid_holt_dateien(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "TORRENT_COMPLETE_ROOT", tmp_path)
    real = httpx.Client

    def handler(request):
        return httpx.Response(200, content=b"x" * 1000)
    monkeypatch.setattr(dlclients.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **{k: v for k, v in kw.items() if k != "transport"}))
    files = [("Buch/01.mp3", "https://cdn/1"), ("../02.mp3", "https://cdn/2")]
    first = dlclients._local("abw-9-x", lambda: files, 2000)
    assert first["state"] == "downloading"
    for _ in range(50):
        if dlclients._local("abw-9-x", lambda: files, 2000)["state"] == "done":
            break
        time.sleep(0.05)
    folder = tmp_path / "abw-9-x"
    assert (folder / "Buch" / "01.mp3").stat().st_size == 1000 and (folder / "02.mp3").is_file()  # «..» fällt weg
    assert not (tmp_path / ".teil-abw-9-x").exists()


def test_eingerichtet_je_client(monkeypatch):
    monkeypatch.setattr(config, "TORRENT_CLIENT", "torbox")
    monkeypatch.setattr(config, "secret", lambda n: "k" if n == "DEBRID_API_KEY" else "")
    assert torrent.client_ready()
    monkeypatch.setattr(config, "TORRENT_CLIENT", "transmission")
    monkeypatch.setattr(config, "QBIT_URL", "http://tr")
    monkeypatch.setattr(config, "QBIT_SAVE_ROOT", "/dl")
    assert torrent.client_ready()
    monkeypatch.setattr(config, "TORRENT_CLIENT", "qbittorrent")
    assert not torrent.client_ready()  # qBittorrent braucht Benutzer
    monkeypatch.setattr(config, "TORRENT_CLIENT", "unsinn")
    assert dlclients.torrent_client() == "qbittorrent"


def _rd(monkeypatch, info: dict, unrestrict=None):
    def handler(request):
        if request.url.path.endswith("/unrestrict/link"):
            link = dict(httpx.QueryParams(request.content.decode()))["link"]
            return httpx.Response(200, json=unrestrict[link])
        return httpx.Response(200, json=info)
    rd = dlclients.RealDebrid(key="k")
    rd.http = httpx.Client(base_url=rd.BASE, transport=httpx.MockTransport(handler))
    return rd


def test_realdebrid_ohne_quelle_und_stillstand(monkeypatch):
    dlclients._rd_seen.clear()
    rd = _rd(monkeypatch, {"status": "downloading", "progress": 0, "seeders": 0, "added": "2026-12-01T10:00:00.000Z"})
    assert rd.get("t1", "abw-1-x")["state"] == "meta"  # tot: das Aufgeben nach META_TIMEOUT_MIN greift
    info = {"status": "downloading", "progress": 40, "seeders": 2, "added": "2026-12-01T10:00:00.000Z"}
    rd = _rd(monkeypatch, info)
    first = rd.get("t2", "abw-2-x")["last_activity"]
    dlclients._rd_seen["t2"] = (40, first - 50000)  # seit langem kein Fortschritt
    assert rd.get("t2", "abw-2-x")["last_activity"] == first - 50000
    info["progress"] = 41
    assert rd.get("t2", "abw-2-x")["last_activity"] > first - 10


def test_realdebrid_behaelt_unterordner(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "TORRENT_COMPLETE_ROOT", tmp_path)
    info = {"status": "downloaded", "bytes": 10, "added": "2026-12-01T10:00:00.000Z", "links": ["L1", "L2"],
            "files": [{"id": 1, "path": "/CD1/01.mp3", "selected": 1}, {"id": 2, "path": "/cover.nfo", "selected": 0},
                      {"id": 3, "path": "/CD2/01.mp3", "selected": 1}]}
    rd = _rd(monkeypatch, info, {"L1": {"filename": "01.mp3", "download": "https://cdn/1"},
                                 "L2": {"filename": "01.mp3", "download": "https://cdn/2"}})
    got = []
    monkeypatch.setattr(dlclients, "_local", lambda marker, files_fn, total: got.extend(files_fn()) or {"state": "downloading", "progress": 0.9})
    rd.get("t3", "abw-3-x")
    assert got == [("/CD1/01.mp3", "https://cdn/1"), ("/CD2/01.mp3", "https://cdn/2")]
    info["links"] = ["L1"]  # Real-Debrid hat gepackt: Anzahl passt nicht, Dateiname vom Dienst
    got.clear()
    rd.get("t3", "abw-3-x")
    assert got == [("01.mp3", "https://cdn/1")]


def test_fehler_bei_einem_torrent_haelt_die_anderen_nicht_auf():
    now = time.time()

    class Boom(FakeClient):
        def get(self, cid, marker):
            if cid == "kaputt":
                raise httpx.HTTPStatusError("429", request=httpx.Request("GET", "http://x"), response=httpx.Response(429))
            return super().get(cid, marker)
    fc = Boom({"done": {"state": "done", "progress": 1, "added_on": now}})
    st = torrent.status_generic([{"id": 1, "client_id": "kaputt", "marker": "abw-1"}, {"id": 2, "client_id": "done", "marker": "abw-2"}], fc)
    assert 1 not in st and st[2]["state"] == "arrived"


def test_debrid_wartet_nach_fehler_beim_freischalten(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "TORRENT_COMPLETE_ROOT", tmp_path)
    dlclients._fetching.pop("abw-8-x", None)
    calls = []

    def files_fn():
        calls.append(1)
        raise httpx.HTTPStatusError("429", request=httpx.Request("POST", "http://x"), response=httpx.Response(429))
    assert dlclients._local("abw-8-x", files_fn, 100)["state"] == "downloading"  # freigeschaltet wird im Hintergrund
    dlclients._fetching["abw-8-x"]["thread"].join(5)
    st = dlclients._local("abw-8-x", files_fn, 100)
    assert "429" in st["error"] and len(calls) == 1  # Wartezeit: kein neuer Versuch
    dlclients._fetching["abw-8-x"]["retry_at"] = 0
    dlclients._local("abw-8-x", files_fn, 100)
    dlclients._fetching["abw-8-x"]["thread"].join(5)
    assert len(calls) == 2
    dlclients._fetching.pop("abw-8-x", None)


def test_realdebrid_freischalten_im_takt_und_nach_429_erneut(monkeypatch):
    monkeypatch.setattr(dlclients, "RD_PACE_S", 0.01)
    slept = []
    real_sleep = time.sleep
    monkeypatch.setattr(dlclients.time, "sleep", lambda s: slept.append(s) if s >= 1 else real_sleep(s))
    answers = [httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(429),
               httpx.Response(200, json={"filename": "a.mp3", "download": "https://cdn/a"})]
    rd = dlclients.RealDebrid(key="k")
    rd.http = httpx.Client(base_url=rd.BASE, transport=httpx.MockTransport(lambda request: answers.pop(0)))
    assert rd._unrestrict("L1")["download"] == "https://cdn/a"
    assert slept == [7, dlclients.RD_WAIT_S]  # Wartezeit des Dienstes, sonst die eigene
    monkeypatch.setattr(dlclients, "RD_TRIES", 2)
    answers[:] = [httpx.Response(429), httpx.Response(429)]
    with pytest.raises(httpx.HTTPStatusError):
        rd._unrestrict("L1")  # gibt nach RD_TRIES auf; der Download versucht es nach FETCH_RETRY_S neu
