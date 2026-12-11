"""Real-Debrid personal inventory as an ABW acquisition source.

Searches torrents already on the user's Real-Debrid account. Never adds magnets,
selects files, or deletes account records.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

from abw import config, db, dlclients, scoring

log = logging.getLogger("abw.plugins.rdinventory")

KEY = "rdinventory"
GUID_PREFIX = "rd:"
DONE_FILE = ".abw-fertig"
AUDIO = {".m4b", ".m4a", ".mp3", ".flac", ".ogg", ".opus", ".aac", ".wma", ".mp4"}
ADOPT_BLOCKING = ("queued", "downloading", "arrived", "verified", "review", "imported", "done", "split")
ADOPT_LOCK = threading.Lock()

_cache: dict = {"at": 0.0, "rows": [], "truncated": False}
_fetching: dict[str, dict] = {}
_fetch_lock = threading.Lock()
_info_cache: dict[str, dict] = {}
_adopt_locks: dict[str, threading.Lock] = {}
_reservations: dict[str, tuple[str, float]] = {}  # torrent id -> (marker, expires)
_hash_reservations: dict[str, str] = {}  # hash -> torrent id
_marker_plans: dict[str, dict] = {}


def _enabled() -> bool:
    return os.environ.get("ABW_RD_INVENTORY", "0") == "1"


def _cache_sec() -> int:
    try:
        return max(0, int(os.environ.get("ABW_RD_INVENTORY_CACHE_SEC", "30")))
    except ValueError:
        return 30


def _max_scan() -> int:
    try:
        return max(1, int(os.environ.get("ABW_RD_INVENTORY_MAX", "2000")))
    except ValueError:
        return 2000


def _page_limit() -> int:
    try:
        n = int(os.environ.get("ABW_RD_INVENTORY_PAGE_LIMIT", "100"))
        return min(5000, max(1, n))
    except ValueError:
        return 100


def _reserve_sec() -> int:
    try:
        return max(30, int(os.environ.get("ABW_RD_INVENTORY_RESERVE_SEC", "120")))
    except ValueError:
        return 120


def _fetch_tries() -> int:
    try:
        return max(1, int(os.environ.get("ABW_RD_INVENTORY_FETCH_TRIES", "5")))
    except ValueError:
        return 5


def _fetch_backoff() -> int:
    try:
        return max(5, int(os.environ.get("ABW_RD_INVENTORY_FETCH_BACKOFF", "30")))
    except ValueError:
        return 30


def _safe_rel(name: str) -> Path:
    parts = [p for p in re.split(r"[\\/]+", name) if p not in ("", ".", "..")]
    return Path(*parts) if parts else Path("datei")


def _safe_error(exc: BaseException) -> str:
    text = str(exc).split("://", 1)[0]
    return text[:200] if "://" not in str(exc) else "Download fehlgeschlagen"


def _validate_download_url(url: str) -> None:
    scheme = urlparse(url).scheme.lower()
    if scheme not in ("http", "https"):
        raise RuntimeError("Real-Debrid Inventory: ungültiges Download-Schema")


def _names_compatible(path: str, remote: str) -> bool:
    left = scoring.plain(Path(path).name)
    right = scoring.plain(Path(remote).name)
    if not left or not right:
        return True
    return left == right or left in right or right in left


def _parse_guid(guid: str) -> str:
    if not guid.startswith(GUID_PREFIX):
        raise ValueError("Ungültiger Treffer für Real-Debrid Inventory")
    tid = guid[len(GUID_PREFIX) :].strip()
    if not tid:
        raise ValueError("Ungültiger Treffer für Real-Debrid Inventory")
    return tid


def _has_audio(files: list[dict]) -> bool:
    for item in files:
        if not item.get("selected"):
            continue
        path = item.get("path") or ""
        if Path(path).suffix.lower() in AUDIO:
            return True
    return False


def _selected_size(info: dict) -> int:
    total = 0
    for item in info.get("files") or []:
        if item.get("selected"):
            total += int(item.get("bytes") or 0)
    return total or int(info.get("bytes") or 0)


def _title(info: dict) -> str:
    return (info.get("original_filename") or info.get("filename") or "").strip() or f"rd-{info.get('id', '?')}"


def _filename_plain(row: dict) -> str:
    return scoring.plain(f"{row.get('original_filename') or ''} {row.get('filename') or ''}")


def _query_match_sets(queries: list[str]) -> tuple[frozenset[str], list[str]]:
    words: set[str] = set()
    phrases: list[str] = []
    for q in queries:
        plain = scoring.plain(q)
        if len(plain) >= 5:
            phrases.append(plain)
        for w in scoring.significant(q):
            if len(w) >= 3:
                words.add(w)
    return frozenset(words), phrases


def _compact_alnum(text: str) -> str:
    """Lowercase letters and digits only — for compact-release filenames without spaces."""
    return re.sub(r"[^a-z0-9]", "", scoring.plain(text))


def _matches_summary(row: dict, sig_words: frozenset[str], phrases: list[str]) -> bool:
    if (row.get("status") or "") != "downloaded":
        return False
    plain = _filename_plain(row)
    if not plain:
        return False
    if any(ph in plain for ph in phrases):
        return True
    hay_c = _compact_alnum(plain)
    if hay_c:
        for ph in phrases:
            ph_c = _compact_alnum(ph)
            if len(ph_c) >= 6 and ph_c in hay_c:
                return True
    if not sig_words:
        return False
    hay_words = set(scoring.words(plain))
    overlap = sig_words & hay_words
    need = len(sig_words) if len(sig_words) <= 2 else max(2, (len(sig_words) + 1) // 2)
    if len(overlap) >= need:
        return True
    # Compact token gate: all significant words appear in the filename; digits in phrases must match.
    if hay_c and len(sig_words) >= 1:
        words_ok = all(len(w) >= 3 and w in hay_c for w in sig_words)
        if words_ok:
            nums = [d for ph in phrases for d in re.findall(r"\d+", ph)]
            if not nums or any(d in hay_c for d in nums):
                return True
    return False


def _prune_plugin_state() -> None:
    now = time.time()
    for tid, (_, exp) in list(_reservations.items()):
        if exp <= now:
            h = _hash_for_tid(tid)
            _reservations.pop(tid, None)
            if h and _hash_reservations.get(h) == tid:
                _hash_reservations.pop(h, None)
    if len(_info_cache) > 512:
        for key in list(_info_cache)[: len(_info_cache) - 384]:
            _info_cache.pop(key, None)
    if len(_marker_plans) > 256:
        for key in list(_marker_plans)[: len(_marker_plans) - 192]:
            _marker_plans.pop(key, None)
    if len(_adopt_locks) > 128:
        _adopt_locks.clear()


def _hash_for_tid(tid: str) -> str:
    for info in _info_cache.values():
        if str(info.get("id")) == tid:
            h = (info.get("hash") or "").lower()
            if h:
                return h
    return ""


class _RdApi:
    """Minimal Real-Debrid API client for inventory operations only."""

    def __init__(self, key: str):
        self._http = httpx.Client(
            base_url="https://api.real-debrid.com/rest/1.0",
            timeout=60,
            headers={"Authorization": f"Bearer {key}"},
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def user_ok(self) -> bool:
        r = self._http.get("/user")
        if r.status_code == 401:
            return False
        r.raise_for_status()
        return True

    @staticmethod
    def _total_count(r: httpx.Response) -> int | None:
        total = r.headers.get("X-Total-Count")
        try:
            return int(total) if total is not None else None
        except ValueError:
            return None

    @staticmethod
    def _parse_list_body(r: httpx.Response) -> list[dict]:
        if not r.content.strip():
            raise RuntimeError("Real-Debrid Inventory: leere Antwort")
        try:
            data = r.json()
        except ValueError as exc:
            raise RuntimeError(f"Real-Debrid Inventory: ungültiges JSON ({exc})") from exc
        if not isinstance(data, list):
            raise RuntimeError("Real-Debrid Inventory: Torrent-Liste hat ein unerwartetes Format")
        return data

    def list_torrents(self, offset: int, limit: int) -> tuple[list[dict], int | None]:
        """List one page; ``offset`` is items already collected (must be a multiple of ``limit`` except 0)."""
        if limit < 1:
            limit = _page_limit()
        page = (offset // limit) + 1
        r = self._http.get("/torrents", params={"page": page, "limit": limit})
        if r.status_code == 429:
            raise RuntimeError("Real-Debrid Inventory: API-Limit erreicht")
        if r.status_code == 401:
            raise RuntimeError("Real-Debrid Inventory: API-Schlüssel ungültig")
        count = self._total_count(r)
        if r.status_code == 204 or (r.status_code == 200 and not r.content.strip()):
            return [], count
        if r.status_code != 200:
            r.raise_for_status()
            return [], count
        return self._parse_list_body(r), count

    def torrent_info(self, tid: str) -> dict | None:
        r = self._http.get(f"/torrents/info/{tid}")
        if r.status_code == 404:
            return None
        if r.status_code == 429:
            raise RuntimeError("Real-Debrid Inventory: API-Limit erreicht")
        r.raise_for_status()
        info = r.json()
        if (info.get("status") or "") != "downloaded":
            return None
        if not _has_audio(info.get("files") or []):
            return None
        return info

    def unrestrict_link(self, link: str) -> dict:
        r = self._http.post("/unrestrict/link", data={"link": link})
        r.raise_for_status()
        data = r.json()
        url = data.get("download") or ""
        if not url:
            raise RuntimeError("Real-Debrid Inventory: kein Download-Link")
        _validate_download_url(url)
        return data


def _inventory_rows(api: _RdApi) -> tuple[list[dict], bool]:
    now = time.time()
    ttl = _cache_sec()
    if ttl > 0 and _cache["rows"] and now - _cache["at"] < ttl:
        return list(_cache["rows"]), bool(_cache["truncated"])
    rows: list[dict] = []
    truncated = False
    offset = 0
    limit = _page_limit()
    cap = _max_scan()
    total_count: int | None = None
    while len(rows) < cap:
        page, total_count = api.list_torrents(offset, limit)
        if not page:
            break
        rows.extend(page)
        offset += len(page)
        if len(page) < limit:
            break
        if total_count is not None and offset >= total_count:
            break
        if len(rows) >= cap:
            truncated = True
            rows = rows[:cap]
            break
    if total_count is not None and offset < total_count and len(rows) >= cap:
        truncated = True
    _cache.update(at=now, rows=rows, truncated=truncated)
    return rows, truncated


def _download_blocks(tid: str, guid: str | None = None) -> bool:
    q = ",".join("?" * len(ADOPT_BLOCKING))
    c = db.conn()
    if guid and c.execute(f"SELECT 1 FROM download WHERE state IN ({q}) AND guid=?", (*ADOPT_BLOCKING, guid)).fetchone():
        return True
    return bool(
        c.execute(
            f"SELECT 1 FROM download WHERE state IN ({q}) AND client_id=? AND source=?",
            (*ADOPT_BLOCKING, tid, KEY),
        ).fetchone()
    )


def _reserve(tid: str, marker: str) -> None:
    now = time.time()
    _prune_plugin_state()
    if _download_blocks(tid):
        raise ValueError("Dieser Real-Debrid-Torrent wird schon von AudioBook Wizarrd verwendet")
    exp = now + _reserve_sec()
    other = _reservations.get(tid)
    if other and other[0] != marker and other[1] > now:
        if not db.conn().execute("SELECT 1 FROM download WHERE client_id=? AND source=?", (tid, KEY)).fetchone():
            raise ValueError("Dieser Real-Debrid-Torrent wird gerade von einem anderen Download reserviert")
    _reservations[tid] = (marker, exp)
    h = _hash_for_tid(tid)
    if h:
        owner = _hash_reservations.get(h)
        if owner and owner != tid:
            raise ValueError("Diese Aufnahme liegt in Real-Debrid bereits als anderer Torrent vor")


def _release_reservation(tid: str, marker: str | None = None) -> None:
    cur = _reservations.get(tid)
    if not cur or (marker and cur[0] != marker):
        return
    _reservations.pop(tid, None)
    h = _hash_for_tid(tid)
    if h and _hash_reservations.get(h) == tid:
        _hash_reservations.pop(h, None)


def _adopted(tid: str, guid: str, info: dict) -> None:
    if _download_blocks(tid, guid):
        raise ValueError("Dieser Real-Debrid-Torrent wird schon von AudioBook Wizarrd verwendet")
    c = db.conn()
    q = ",".join("?" * len(ADOPT_BLOCKING))
    h = (info.get("hash") or "").lower()
    if h:
        _hash_reservations[h] = tid
        for row in c.execute(
            f"SELECT client_id, guid FROM download WHERE state IN ({q}) AND source=? AND client_id IS NOT NULL",
            (*ADOPT_BLOCKING, KEY),
        ):
            other = str(row["client_id"])
            if other == tid:
                continue
            cached = _info_cache.get(row["guid"] or "") or next(
                (i for i in _info_cache.values() if str(i.get("id")) == other),
                None,
            )
            if cached and (cached.get("hash") or "").lower() == h:
                raise ValueError("Diese Aufnahme wurde in Real-Debrid schon über einen anderen Torrent übernommen")


def _pair_files(info: dict, api: _RdApi) -> list[tuple[str, str, int]]:
    selected = [f for f in info.get("files") or [] if f.get("selected")]
    links = info.get("links") or []
    if not selected or not links or len(selected) != len(links):
        raise RuntimeError("Real-Debrid Inventory: Dateizuordnung unklar")
    out: list[tuple[str, str, int]] = []
    seen: set[str] = set()
    for entry, link in zip(selected, links, strict=True):
        path = entry.get("path") or ""
        if Path(path).suffix.lower() not in AUDIO:
            continue
        meta = api.unrestrict_link(link)
        url = meta["download"]
        remote = meta.get("filename") or ""
        if remote and not _names_compatible(path, remote):
            raise RuntimeError("Real-Debrid Inventory: Dateiname passt nicht zum Link")
        rel = str(_safe_rel(path))
        if rel in seen:
            raise RuntimeError("Real-Debrid Inventory: doppelter Zielpfad")
        seen.add(rel)
        out.append((path, url, int(entry.get("bytes") or 0)))
    if not out:
        raise RuntimeError("Real-Debrid Inventory: keine Audio-Dateien ausgewählt")
    return out


def _plan_marker(marker: str, tid: str, pairs: list[tuple[str, str, int]]) -> None:
    expected = sum(max(1, size) for _, _, size in pairs)
    _marker_plans[marker] = {
        "tid": tid,
        "pairs": [(p, u) for p, u, _ in pairs],
        "expected": expected,
        "fails": 0,
        "next_try": 0.0,
    }


def _fetch_files(root: Path, marker: str, pairs: list[tuple[str, str]], expected: int) -> None:
    final = root / marker
    part = root / (".teil-" + marker)
    st = _fetching.setdefault(marker, {"done": 0, "total": expected, "error": None})
    st["total"] = expected
    try:
        shutil.rmtree(part, ignore_errors=True)
        with httpx.Client(timeout=httpx.Timeout(60, read=300), follow_redirects=True) as http:
            for name, url in pairs:
                dest = part / _safe_rel(name)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with http.stream("GET", url) as resp:
                    resp.raise_for_status()
                    limit = int(resp.headers.get("content-length") or 0)
                    written = 0
                    with open(dest, "wb") as handle:
                        for chunk in resp.iter_bytes(1 << 20):
                            handle.write(chunk)
                            written += len(chunk)
                            st["done"] += len(chunk)
                    if limit and abs(written - limit) > 2048:
                        raise RuntimeError("Real-Debrid Inventory: unvollständige Datei")
        (part / DONE_FILE).write_text("ok")
        if final.exists():
            shutil.rmtree(final)
        part.rename(final)
        _marker_plans.pop(marker, None)
    except Exception as exc:  # noqa: BLE001
        log.warning("RD inventory fetch %s failed: %s", marker, type(exc).__name__)
        st["error"] = _safe_error(exc)
        plan = _marker_plans.get(marker)
        if plan:
            plan["fails"] = int(plan.get("fails", 0)) + 1
            if plan["fails"] >= _fetch_tries():
                st["fatal"] = True
            else:
                plan["next_try"] = time.time() + _fetch_backoff()
        shutil.rmtree(part, ignore_errors=True)


def _local(root: Path, marker: str, pairs: list[tuple[str, str]], expected: int) -> dict:
    if (root / marker / DONE_FILE).is_file():
        return {"progress": 1.0, "state": "done"}
    plan = _marker_plans.get(marker) or {}
    if plan.get("fatal"):
        return {"progress": 0, "state": "failed", "error": "Download endgültig fehlgeschlagen"}
    now = time.time()
    if plan.get("next_try", 0) > now:
        return {"progress": 0.1, "state": "downloading", "last_activity": now}
    with _fetch_lock:
        st = _fetching.get(marker)
        if st and st.get("error"):
            err = st["error"]
            fatal = st.get("fatal")
            _fetching.pop(marker, None)
            if fatal:
                return {"progress": 0, "state": "failed", "error": err}
            return {"progress": 0.99, "state": "downloading", "error": err}
        if not st or not st["thread"].is_alive():
            st = {"done": 0, "total": expected, "error": None}
            st["thread"] = threading.Thread(
                target=_fetch_files,
                args=(root, marker, pairs, expected),
                daemon=True,
                name="abw-rd-inv",
            )
            _fetching[marker] = st
            st["thread"].start()
    pct = st["done"] / st["total"] if st["total"] else 0
    return {"progress": 0.9 + 0.09 * min(pct, 1), "state": "downloading", "last_activity": time.time()}


class RDInventory:
    key = KEY
    name = "Real-Debrid Inventory"
    order = 2

    @property
    def root(self) -> Path:
        return config.TORRENT_COMPLETE_ROOT

    def configured(self) -> bool:
        return _enabled() and dlclients.torrent_client() == "realdebrid" and bool(config.secret("DEBRID_API_KEY"))

    def can_start(self) -> bool:
        if not self.configured():
            return False
        try:
            with _RdApi(config.secret("DEBRID_API_KEY")) as api:
                return api.user_ok()
        except Exception:  # noqa: BLE001
            return False

    def diagnose(self):
        if not _enabled():
            return [(self.name, False, "ABW_RD_INVENTORY ist ausgeschaltet")]
        if dlclients.torrent_client() != "realdebrid":
            return [(self.name, False, "Torrent-Client ist nicht Real-Debrid")]
        if not config.secret("DEBRID_API_KEY"):
            return [(self.name, False, "API-Schlüssel fehlt")]
        try:
            with _RdApi(config.secret("DEBRID_API_KEY")) as api:
                ok = api.user_ok()
            return [(self.name, ok, "Persönliche Torrent-Liste" if ok else "API-Schlüssel ungültig")]
        except Exception as exc:  # noqa: BLE001
            return [(self.name, False, str(exc)[:120])]

    def search(self, queries: list[str]) -> tuple[list[dict], list[str]]:
        if not self.configured():
            return [], ["Real-Debrid Inventory ist nicht eingerichtet"]
        sig_words, phrases = _query_match_sets(queries)
        if not sig_words and not phrases:
            return [], []
        errors: list[str] = []
        results: list[dict] = []
        try:
            with _RdApi(config.secret("DEBRID_API_KEY")) as api:
                summaries, truncated = _inventory_rows(api)
                if truncated:
                    errors.append(
                        f"Real-Debrid Inventory: nur die ersten {_max_scan()} Einträge durchsucht; ältere Torrents fehlen eventuell"
                    )
                candidates = [row for row in summaries if _matches_summary(row, sig_words, phrases)]
                for row in candidates:
                    tid = str(row.get("id") or "")
                    if not tid:
                        continue
                    try:
                        info = api.torrent_info(tid)
                    except RuntimeError as exc:
                        errors.append(str(exc))
                        continue
                    if not info:
                        continue
                    selected = [f for f in info.get("files") or [] if f.get("selected")]
                    links = info.get("links") or []
                    if not selected or len(selected) != len(links):
                        continue
                    guid = f"{GUID_PREFIX}{tid}"
                    results.append(
                        {
                            "guid": guid,
                            "source": KEY,
                            "title": _title(info),
                            "indexer": "Real-Debrid",
                            "size": _selected_size(info),
                        }
                    )
                    _info_cache[guid] = info
        except httpx.HTTPError:
            errors.append("Real-Debrid Inventory: Verbindung fehlgeschlagen")
        except RuntimeError as exc:
            errors.append(str(exc))
        _prune_plugin_state()
        return results, errors

    def refresh(self, guid: str) -> None:
        tid = _parse_guid(guid)
        with _RdApi(config.secret("DEBRID_API_KEY")) as api:
            info = api.torrent_info(tid)
        if not info:
            raise LookupError("Der Torrent ist in Real-Debrid nicht mehr verfügbar")
        _info_cache[guid] = info

    def submit(self, guid: str, marker: str) -> str:
        tid = _parse_guid(guid)
        lock = _adopt_locks.setdefault(tid, threading.Lock())
        with lock:
            with ADOPT_LOCK:
                info = _info_cache.get(guid)
                if not info:
                    self.refresh(guid)
                    info = _info_cache[guid]
                _reserve(tid, marker)
                try:
                    _adopted(tid, guid, info)
                except Exception:
                    _release_reservation(tid, marker)
                    raise
            return tid

    def _row_status(self, row: dict, api: _RdApi) -> dict:
        tid = str(row.get("client_id") or "")
        marker = row["marker"]
        root = self.root
        if not tid:
            return {"state": "failed", "error": "Keine Real-Debrid-Kennung"}
        if (root / marker / DONE_FILE).is_file():
            return {"state": "arrived", "progress": 1.0}
        plan = _marker_plans.get(marker)
        if plan and plan.get("tid") == tid and plan.get("pairs"):
            pairs = plan["pairs"]
            expected = int(plan.get("expected") or 1)
        else:
            info = api.torrent_info(tid)
            if not info:
                return {"state": "failed", "error": "Torrent nicht mehr in Real-Debrid"}
            triples = _pair_files(info, api)
            pairs = [(p, u) for p, u, _ in triples]
            expected = sum(max(1, s) for _, _, s in triples)
            _plan_marker(marker, tid, triples)
        local = _local(root, marker, pairs, expected)
        if local.get("state") == "done":
            return {"state": "arrived", "progress": 1.0}
        if local.get("state") == "failed":
            return {"state": "failed", "error": local.get("error") or "Download fehlgeschlagen"}
        if local.get("error"):
            return {"state": "downloading", "progress": local.get("progress", 0), "error": local["error"]}
        return {"state": "downloading", "progress": local.get("progress", 0)}

    def status(self, rows: list[dict]) -> dict[int, dict]:
        if not self.configured():
            return {}
        out: dict[int, dict] = {}
        key = config.secret("DEBRID_API_KEY")
        with _RdApi(key) as api:
            for row in rows:
                try:
                    out[row["id"]] = self._row_status(row, api)
                except RuntimeError as exc:
                    out[row["id"]] = {"state": "failed", "error": _safe_error(exc)}
                except Exception as exc:  # noqa: BLE001
                    log.warning("RD inventory status %s: %s", row.get("id"), type(exc).__name__)
                    out[row["id"]] = {"state": "failed", "error": "Download fehlgeschlagen"}
        _prune_plugin_state()
        return out


def register(abw) -> None:
    abw.add_source(RDInventory())


def reset_state() -> None:
    """Test helper: clear caches and in-flight fetches."""
    _cache.update(at=0.0, rows=[], truncated=False)
    _info_cache.clear()
    _fetching.clear()
    _adopt_locks.clear()
    _reservations.clear()
    _hash_reservations.clear()
    _marker_plans.clear()


# Test / introspection helpers (not part of the ABW plugin contract)
def _matches_summary_for_test(row: dict, queries: list[str]) -> bool:
    sig, phrases = _query_match_sets(queries)
    return _matches_summary(row, sig, phrases)