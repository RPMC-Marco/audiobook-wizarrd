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

from abw import config, db, dlclients

log = logging.getLogger("abw.plugins.rdinventory")

KEY = "rdinventory"
GUID_PREFIX = "rd:"
DONE_FILE = ".abw-fertig"
AUDIO = {".m4b", ".m4a", ".mp3", ".flac", ".ogg", ".opus", ".aac", ".wma", ".mp4"}
ACTIVE = ("queued", "downloading", "arrived", "verified", "review", "imported")
ADOPT_LOCK = threading.Lock()

_cache: dict = {"at": 0.0, "rows": [], "truncated": False}
_fetching: dict[str, dict] = {}
_fetch_lock = threading.Lock()
_info_cache: dict[str, dict] = {}
_adopt_locks: dict[str, threading.Lock] = {}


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


def _safe_rel(name: str) -> Path:
    parts = [p for p in re.split(r"[\\/]+", name) if p not in ("", ".", "..")]
    return Path(*parts) if parts else Path("datei")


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


def _query_tokens(queries: list[str]) -> list[str]:
    out: list[str] = []
    for q in queries:
        t = (q or "").strip().lower()
        if len(t) > 2:
            out.append(t)
    return list(dict.fromkeys(out))


def _matches_summary(row: dict, tokens: list[str]) -> bool:
    if (row.get("status") or "") != "downloaded":
        return False
    hay = f"{row.get('filename') or ''} {row.get('original_filename') or ''}".lower()
    return any(tok in hay for tok in tokens)


class _RdApi:
  """Minimal Real-Debrid API client for inventory operations only."""

  def __init__(self, key: str):
    self._http = httpx.Client(
        base_url="https://api.real-debrid.com/rest/1.0",
        timeout=60,
        headers={"Authorization": f"Bearer {key}"},
    )
    self._dl = httpx.Client(timeout=httpx.Timeout(60, read=300), follow_redirects=True)

  def close(self) -> None:
      self._http.close()
      self._dl.close()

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

  def list_torrents(self, offset: int, limit: int) -> tuple[list[dict], int | None]:
      r = self._http.get("/torrents", params={"offset": offset, "limit": limit})
      if r.status_code == 429:
          raise RuntimeError("Real-Debrid Inventory: API-Limit erreicht")
      if r.status_code == 401:
          raise RuntimeError("Real-Debrid Inventory: API-Schlüssel ungültig")
      r.raise_for_status()
      total = r.headers.get("X-Total-Count")
      try:
          count = int(total) if total is not None else None
      except ValueError:
          count = None
      data = r.json()
      return (data if isinstance(data, list) else []), count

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

  def unrestrict(self, link: str) -> str:
      r = self._http.post("/unrestrict/link", data={"link": link})
      r.raise_for_status()
      url = r.json().get("download") or ""
      if not url:
          raise RuntimeError("Real-Debrid Inventory: kein Download-Link")
      host = urlparse(url).hostname or ""
      if host.endswith("real-debrid.com") or host.endswith("real-debrid.cloud"):
          pass
      return url

  def download(self, url: str, dest: Path, progress: dict) -> None:
      dest.parent.mkdir(parents=True, exist_ok=True)
      with self._dl.stream("GET", url) as resp:
          resp.raise_for_status()
          with open(dest, "wb") as handle:
              for chunk in resp.iter_bytes(1 << 20):
                  handle.write(chunk)
                  progress["done"] += len(chunk)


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


def _adopted(tid: str, guid: str) -> None:
    q = ",".join("?" * len(ACTIVE))
    if db.conn().execute(
        f"SELECT 1 FROM download WHERE state IN ({q}) AND (guid=? OR client_id=?)",
        (*ACTIVE, guid, tid),
    ).fetchone():
        raise ValueError("Dieser Real-Debrid-Torrent wird schon von AudioBook Wizarrd verwendet")


def _pair_files(info: dict, api: _RdApi) -> list[tuple[str, str]]:
    paths = [f.get("path") or "" for f in info.get("files") or [] if f.get("selected")]
    links = info.get("links") or []
    if not paths or not links or len(paths) != len(links):
        raise RuntimeError("Real-Debrid Inventory: Dateizuordnung unklar")
    out: list[tuple[str, str]] = []
    for path, link in zip(paths, links, strict=True):
        if Path(path).suffix.lower() not in AUDIO:
            continue
        out.append((path, api.unrestrict(link)))
    if not out:
        raise RuntimeError("Real-Debrid Inventory: keine Audio-Dateien ausgewählt")
    return out


def _fetch_files(root: Path, marker: str, pairs: list[tuple[str, str]]) -> None:
    final = root / marker
    part = root / (".teil-" + marker)
    st = _fetching.setdefault(marker, {"done": 0, "total": len(pairs) or 1, "error": None})
    try:
        shutil.rmtree(part, ignore_errors=True)
        with httpx.Client(timeout=httpx.Timeout(60, read=300), follow_redirects=True) as http:
            for name, url in pairs:
                dest = part / _safe_rel(name)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with http.stream("GET", url) as resp:
                    resp.raise_for_status()
                    with open(dest, "wb") as handle:
                        for chunk in resp.iter_bytes(1 << 20):
                            handle.write(chunk)
                            st["done"] += len(chunk)
        (part / DONE_FILE).write_text("ok")
        if final.exists():
            shutil.rmtree(final)
        part.rename(final)
    except Exception as exc:  # noqa: BLE001
        log.warning("RD inventory fetch %s failed: %s", marker, type(exc).__name__)
        st["error"] = str(exc)[:200]


def _local(root: Path, marker: str, pairs: list[tuple[str, str]]) -> dict:
    if (root / marker / DONE_FILE).is_file():
        return {"progress": 1.0, "state": "done"}
    with _fetch_lock:
        st = _fetching.get(marker)
        if st and st.get("error"):
            err = st["error"]
            _fetching.pop(marker, None)
            return {"progress": 0.99, "state": "downloading", "error": err}
        if not st or not st["thread"].is_alive():
            st = {"done": 0, "total": len(pairs) or 1, "error": None}
            st["thread"] = threading.Thread(target=_fetch_files, args=(root, marker, pairs), daemon=True, name="abw-rd-inv")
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
        tokens = _query_tokens(queries)
        if not tokens:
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
                candidates = [row for row in summaries if _matches_summary(row, tokens)]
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
                    paths = [f.get("path") or "" for f in info.get("files") or [] if f.get("selected")]
                    links = info.get("links") or []
                    if not paths or len(paths) != len(links):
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
                _adopted(tid, guid)
            return tid

    def status(self, rows: list[dict]) -> dict[int, dict]:
        if not self.configured():
            return {}
        out: dict[int, dict] = {}
        key = config.secret("DEBRID_API_KEY")
        with _RdApi(key) as api:
            for row in rows:
                tid = str(row.get("client_id") or "")
                marker = row["marker"]
                if not tid:
                    out[row["id"]] = {"state": "failed", "error": "Keine Real-Debrid-Kennung"}
                    continue
                info = api.torrent_info(tid)
                if not info:
                    out[row["id"]] = {"state": "failed", "error": "Torrent nicht mehr in Real-Debrid"}
                    continue

                try:
                    pairs = _pair_files(info, api)
                except RuntimeError as exc:
                    out[row["id"]] = {"state": "failed", "error": str(exc)}
                    continue
                local = _local(self.root, marker, pairs)
                if local.get("state") == "done":
                    out[row["id"]] = {"state": "arrived", "progress": 1.0}
                elif local.get("error"):
                    out[row["id"]] = {"state": "downloading", "progress": local.get("progress", 0), "error": local["error"]}
                else:
                    out[row["id"]] = {"state": "downloading", "progress": local.get("progress", 0)}
        return out


def register(abw) -> None:
    abw.add_source(RDInventory())


def reset_state() -> None:
    """Test helper: clear caches and in-flight fetches."""
    _cache.update(at=0.0, rows=[], truncated=False)
    _info_cache.clear()
    _fetching.clear()
    _adopt_locks.clear()