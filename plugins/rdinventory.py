"""Real-Debrid personal inventory as an ABW acquisition source.

Searches torrents already on the user's Real-Debrid account. Never adds magnets,
selects files, or deletes account records.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import stat
import subprocess
import threading
import time
import zipfile
from pathlib import Path
from urllib.parse import urlparse

import httpx

from abw import config, db, dlclients, scoring

log = logging.getLogger("abw.plugins.rdinventory")

KEY = "rdinventory"
GUID_PREFIX = "rd:"
DONE_FILE = ".abw-fertig"
AUDIO = {".m4b", ".m4a", ".mp3", ".flac", ".ogg", ".opus", ".aac", ".wma", ".mp4"}
SUPPLEMENTARY = {
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".txt",
    ".nfo",
    ".cue",
    ".pdf",
    ".opf",
    ".url",
    ".sfv",
    ".md5",
}
ARCHIVE = {".rar", ".zip", ".cbr"}
# In-flight rows lock the torrent for every book. Terminal split/done is decided per book.
ACTIVE_ADOPT = ("queued", "downloading", "arrived", "verified", "review", "imported")
FILED_ADOPT = ("imported", "done")
ADOPT_BLOCKING = ACTIVE_ADOPT + ("done", "split")  # tests / older callers
EXTRACT_OVERHEAD = 1.15
SIZE_TOLERANCE = 2048
MAX_ARCHIVE_RATIO = 50
UNAR_BIN = os.environ.get("ABW_UNAR", "unar")
LSAR_BIN = os.environ.get("ABW_LSAR", "lsar")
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


def _is_archive_name(name: str) -> bool:
    return Path(name).suffix.lower() in ARCHIVE


def _fmt_bytes(n: int) -> str:
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.2f} GB"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f} MB"
    return f"{n} B"


def _unrestrict_size(meta: dict) -> int:
    try:
        return int(meta.get("filesize") or meta.get("file_size") or meta.get("bytes") or 0)
    except (TypeError, ValueError):
        return 0


def _archive_matches_selection(info: dict, remote: str, remote_size: int) -> bool:
    """True when RD likely packed selected files into one archive (size ≈ selected total)."""
    if not _is_archive_name(remote):
        return False
    selected = _selected_files(info)
    if len(selected) < 2:
        return False
    expected = sum(int(f.get("bytes") or 0) for f in selected)
    if expected <= 0 or remote_size <= 0:
        return False
    return abs(remote_size - expected) <= max(SIZE_TOLERANCE * 4, int(expected * 0.02))


def _pair_kind(info: dict, path: str, remote: str, remote_size: int) -> str:
    if _is_archive_name(remote) and _archive_matches_selection(info, remote, remote_size):
        return "archive"
    if remote and not _names_compatible(path, remote):
        t_ext = Path(path).suffix.lower() or "(ohne)"
        r_ext = Path(remote).suffix.lower() or "(ohne)"
        raise RuntimeError(
            "Real-Debrid Inventory: Dateiname passt nicht zum Link "
            f"(erwartet «{Path(path).name}» {t_ext}, erhalten «{Path(remote).name}» {r_ext})"
        )
    return "direct"


def _parse_guid(guid: str) -> str:
    if not guid.startswith(GUID_PREFIX):
        raise ValueError("Ungültiger Treffer für Real-Debrid Inventory")
    tid = guid[len(GUID_PREFIX) :].strip()
    if not tid:
        raise ValueError("Ungültiger Treffer für Real-Debrid Inventory")
    return tid


def _file_path(entry: dict) -> str:
    return entry.get("path") or ""


def _is_audio_path(path: str) -> bool:
    return Path(path).suffix.lower() in AUDIO


def _is_supplementary_path(path: str) -> bool:
    return Path(path).suffix.lower() in SUPPLEMENTARY


def _selected_files(info: dict) -> list[dict]:
    return [f for f in info.get("files") or [] if f.get("selected")]


def _selected_audio_files(info: dict) -> list[dict]:
    return [f for f in _selected_files(info) if _is_audio_path(_file_path(f))]


def _has_audio(files: list[dict]) -> bool:
    return any(_is_audio_path(_file_path(item)) for item in files if item.get("selected"))


def _map_audio_links(info: dict) -> tuple[list[tuple[dict, str]], str | None]:
    """Pair each selected audio file with its Real-Debrid link.

    Supplementary files (cover art, nfo, …) may stay selected but do not consume links when
    RD returns fewer links than selected rows. Positional 1:1 applies only when counts match.
    """
    selected = _selected_files(info)
    links = list(info.get("links") or [])
    if not selected:
        return [], "keine Dateien ausgewählt"
    audio = _selected_audio_files(info)
    if not audio:
        return [], "keine Audio-Dateien"
    if not links:
        return [], "keine Download-Links"

    if len(links) == len(selected):
        pairs: list[tuple[dict, str]] = []
        for entry, link in zip(selected, links, strict=True):
            if _is_audio_path(_file_path(entry)):
                pairs.append((entry, link))
        return pairs, None

    # One hoster link can be a packed archive of every selected file (several audio files, or audio plus artwork).
    if len(links) == 1 and audio:
        return [(audio[0], links[0])], None

    pairs = []
    link_i = 0
    for entry in selected:
        path = _file_path(entry)
        if not _is_audio_path(path):
            continue
        if link_i >= len(links):
            return [], f"fehlender Link für {Path(path).name}"
        pairs.append((entry, links[link_i]))
        link_i += 1
    if link_i < len(links):
        return [], "zusätzliche Links ohne passende Audio-Datei"
    return pairs, None


def _selected_size(info: dict, pairs: list[tuple[dict, str]] | None = None) -> int:
    if pairs is not None:
        total = sum(int(entry.get("bytes") or 0) for entry, _ in pairs)
        if total:
            return total
    total = 0
    for item in _selected_audio_files(info):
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


def _matches_audio_paths(info: dict, sig_words: frozenset[str], phrases: list[str]) -> bool:
    for entry in _selected_audio_files(info):
        pseudo = {
            "status": "downloaded",
            "filename": Path(_file_path(entry)).name,
            "original_filename": Path(_file_path(entry)).name,
        }
        if _matches_summary(pseudo, sig_words, phrases):
            return True
    return False


def _matches_candidate(row: dict, info: dict, sig_words: frozenset[str], phrases: list[str]) -> bool:
    if _matches_summary(row, sig_words, phrases):
        return True
    return _matches_audio_paths(info, sig_words, phrases)


_GENERIC_LIST_NAMES = frozenset(
    {"misc", "torrent", "download", "archive", "unknown", "xyz", "audio", "audiobook", "book", "data"}
)


def _worth_detail_lookup(row: dict, sig_words: frozenset[str], phrases: list[str]) -> bool:
    """Cheap pre-filter before torrent_info — bias toward discovery, not premature skips."""
    if _matches_summary(row, sig_words, phrases):
        return True
    if not sig_words and not phrases:
        return False
    plain = _filename_plain(row)
    hay_c = _compact_alnum(plain) if plain else ""
    for ph in phrases:
        if ph in plain:
            return True
        ph_c = _compact_alnum(ph)
        if len(ph_c) >= 6 and hay_c and ph_c in hay_c:
            return True
    if plain and (len(plain) < 10 or plain in _GENERIC_LIST_NAMES):
        return True
    for w in sig_words:
        if len(w) < 3:
            continue
        if w in plain or (hay_c and w in hay_c):
            return True
    return False


def _relevance_blob(info: dict) -> tuple[str, str]:
    audio_names = " ".join(Path(p).name for p in _audio_paths_from_info(info))
    parent = _title(info)
    plain = scoring.plain(f"{parent} {audio_names}")
    return plain, _compact_alnum(plain)


def _potentially_relevant(row: dict, info: dict, sig_words: frozenset[str], phrases: list[str]) -> bool:
    """True when the torrent might match the search — native scoring decides eligibility."""
    if _matches_candidate(row, info, sig_words, phrases):
        return True
    plain, hay_c = _relevance_blob(info)
    if not plain:
        return False
    tokens = [w for w in sig_words if len(w) >= 3 and (w in plain or (hay_c and w in hay_c))]
    if not tokens:
        return False
    nums = [d for ph in phrases for d in re.findall(r"\d+", ph)]
    if nums and hay_c and not any(d in hay_c for d in nums):
        return False
    need = 1 if len(sig_words) <= 2 else 2
    return len(tokens) >= need


def _mapping_diagnostic(tid: str, info: dict, map_err: str) -> str:
    label = _title(info)[:80] or tid
    return f"Real-Debrid Inventory: «{label}» ({tid}): Abruf unsicher — {map_err}"


def _build_search_hit(info: dict, pairs: list[tuple[dict, str]]) -> dict:
    tid = str(info.get("id") or "")
    title = _hit_title(info, pairs) if pairs else _title(info)
    size = _selected_size(info, pairs if pairs else None)
    return {
        "guid": f"{GUID_PREFIX}{tid}",
        "source": KEY,
        "title": title,
        "indexer": "Real-Debrid",
        "size": size,
    }


def _audio_paths_from_info(info: dict) -> list[str]:
    return [_file_path(f) for f in _selected_audio_files(info)]


def _looks_like_collection(info: dict, audio_paths: list[str]) -> bool:
    if len(audio_paths) <= 1:
        return False
    parent = _title(info)
    plain = scoring.plain(parent)
    if scoring.span(parent, "") or scoring.is_multi(plain):
        return True
    stems = [scoring.plain(Path(p).stem) for p in audio_paths]
    nums: set[str] = set()
    for stem in stems:
        nums |= set(re.findall(r"\d+", stem))
    if len(audio_paths) >= 2 and len(nums) >= 2:
        return True
    uniq = {s for s in stems if len(s) >= 4}
    return len(uniq) >= 2 and len(audio_paths) >= 2


def _hit_title(info: dict, pairs: list[tuple[dict, str]]) -> str:
    parent = _title(info)
    audio_paths = [_file_path(e) for e, _ in pairs]
    if _looks_like_collection(info, audio_paths):
        return parent
    if len(pairs) == 1:
        inner = Path(_file_path(pairs[0][0])).stem
        parent_plain = scoring.plain(parent)
        inner_plain = scoring.plain(inner)
        if len(inner_plain) >= 8 and (inner_plain not in parent_plain or len(inner_plain) > len(parent_plain) + 4):
            return inner
    return parent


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


def _book_id_from_marker(marker: str) -> int | None:
    m = re.fullmatch(r"abw-(\d+)-[0-9a-fA-F]+", marker or "")
    return int(m.group(1)) if m else None


def _parse_json(raw):
    if not raw:
        return None
    if not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _technical_failure(row: dict) -> bool:
    """Inventory-only: a fetch that failed before audio checks may be adopted again by hand.

    Core search treats every ``failed`` GUID as blocked unless the operator uses
    upstream «Trotzdem herunterladen» (``retry=True``). This helper is not that patch.
    """
    if (row.get("state") or "") != "failed":
        return False
    parsed = _parse_json(row.get("checks"))
    if parsed:
        return False
    err = row.get("error") or ""
    if "nicht mehr" in err and "HTTP" in err:
        return False
    return True


def _torrent_rows(tid: str, guid: str | None = None) -> list:
    guid = guid or (GUID_PREFIX + tid)
    c = db.conn()
    seen = set()
    out = []
    for r in c.execute(
        "SELECT id, book_id, source, guid, client_id, state, bundle, parent_id, error, checks FROM download "
        "WHERE guid=? OR (source=? AND client_id=?)",
        (guid, KEY, tid),
    ):
        if r["id"] in seen:
            continue
        seen.add(r["id"])
        out.append(dict(r))
    return out


def _is_collection(row: dict) -> bool:
    return bool(row.get("bundle")) or row.get("state") == "split" or row.get("parent_id") is not None


def _adopt_block_reason(tid: str, guid: str | None = None, book_id: int | None = None) -> str | None:
    """None = this book may adopt the torrent. A string is shown in search and raised from submit."""
    guid = guid or (GUID_PREFIX + tid)
    rows = _torrent_rows(tid, guid)
    if any(r["state"] in ACTIVE_ADOPT for r in rows):
        return "Dieser Real-Debrid-Torrent wird schon von AudioBook Wizarrd verwendet"
    mine = [r for r in rows if book_id is not None and r["book_id"] == book_id]
    if mine:
        if any(r["state"] in FILED_ADOPT for r in mine):
            return "Dieser Real-Debrid-Torrent ist für diesen Band schon abgelegt"
        rejected = next((r for r in mine if r["state"] == "rejected"), None)
        if rejected:
            err = (rejected.get("error") or "bei der Prüfung verworfen")[:240]
            return f"Dieser Treffer wurde für diesen Band schon geladen und verworfen: {err}"
        failed = next((r for r in mine if r["state"] == "failed" and not _technical_failure(r)), None)
        if failed:
            err = (failed.get("error") or "Download ist gescheitert")[:240]
            return f"Dieser Treffer wurde für diesen Band schon geladen und verworfen: {err}"
        # Technical failure on this book: native allows a manual retry.
    singles = [r for r in rows if r["state"] in FILED_ADOPT and not _is_collection(r)]
    if singles and (book_id is None or all(r["book_id"] != book_id for r in mine if r["state"] in FILED_ADOPT)):
        if book_id is None or any(r["book_id"] != book_id for r in singles):
            return "Dieser Real-Debrid-Torrent wird schon von AudioBook Wizarrd verwendet"
    if book_id is None and any(r["state"] in ("done", "split") for r in rows):
        return "Dieser Real-Debrid-Torrent wird schon von AudioBook Wizarrd verwendet"
    return None


def _download_blocks(tid: str, guid: str | None = None, book_id: int | None = None) -> bool:
    return _adopt_block_reason(tid, guid, book_id) is not None


def _reserve(tid: str, marker: str) -> None:
    now = time.time()
    _prune_plugin_state()
    book_id = _book_id_from_marker(marker)
    guid = GUID_PREFIX + tid
    why = _adopt_block_reason(tid, guid, book_id)
    if why:
        raise ValueError(why)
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


def _adopted(tid: str, guid: str, info: dict, book_id: int | None = None) -> None:
    why = _adopt_block_reason(tid, guid, book_id)
    if why:
        raise ValueError(why)
    c = db.conn()
    q = ",".join("?" * len(ACTIVE_ADOPT + ("done",)))
    h = (info.get("hash") or "").lower()
    if h:
        _hash_reservations[h] = tid
        for row in c.execute(
            f"SELECT client_id, guid, state, bundle, parent_id FROM download WHERE state IN ({q}) AND source=? AND client_id IS NOT NULL",
            (*ACTIVE_ADOPT, "done", KEY),
        ):
            other = str(row["client_id"])
            if other == tid:
                continue
            if row["state"] == "done" and (row["bundle"] or row["parent_id"] is not None):
                continue
            cached = _info_cache.get(row["guid"] or "") or next(
                (i for i in _info_cache.values() if str(i.get("id")) == other),
                None,
            )
            if cached and (cached.get("hash") or "").lower() == h:
                raise ValueError("Diese Aufnahme wurde in Real-Debrid schon über einen anderen Torrent übernommen")


def _pair_files(info: dict, api: _RdApi) -> list[tuple[str, str, int, str]]:
    links = list(info.get("links") or [])
    audio = _selected_audio_files(info)
    selected = _selected_files(info)
    if not selected:
        raise RuntimeError("Real-Debrid Inventory: Dateizuordnung unklar (keine Dateien ausgewählt)")
    if not audio:
        raise RuntimeError("Real-Debrid Inventory: Dateizuordnung unklar (keine Audio-Dateien)")
    if not links:
        raise RuntimeError("Real-Debrid Inventory: Dateizuordnung unklar (keine Download-Links)")

    if len(links) == 1:
        meta = api.unrestrict_link(links[0])
        url = meta["download"]
        remote = meta.get("filename") or ""
        remote_size = _unrestrict_size(meta)
        if _archive_matches_selection(info, remote, remote_size):
            expected = sum(int(f.get("bytes") or 0) for f in selected)
            return [(remote, url, expected, "archive")]
        if len(audio) > 1:
            raise RuntimeError(
                "Real-Debrid Inventory: ein Download-Link für mehrere Audio-Dateien, aber keine passende Archivdatei "
                f"(erhalten «{Path(remote).name}»)"
            )
        path = _file_path(audio[0])
        _pair_kind(info, path, remote, remote_size)
        return [(path, url, int(audio[0].get("bytes") or 0), "direct")]

    mapped, err = _map_audio_links(info)
    if err:
        raise RuntimeError(f"Real-Debrid Inventory: Dateizuordnung unklar ({err})")
    out: list[tuple[str, str, int, str]] = []
    seen: set[str] = set()
    for entry, link in mapped:
        path = _file_path(entry)
        meta = api.unrestrict_link(link)
        url = meta["download"]
        remote = meta.get("filename") or ""
        kind = _pair_kind(info, path, remote, _unrestrict_size(meta))
        if kind == "archive":
            raise RuntimeError(
                "Real-Debrid Inventory: Archiv erkannt, aber mehrere Audio-Links; "
                "Entpacken eines Sammel-Archivs ist nur bei einem Download-Link vorgesehen"
            )
        rel = str(_safe_rel(path)).replace("\\", "/").lower()
        if rel in seen:
            raise RuntimeError("Real-Debrid Inventory: doppelter Zielpfad")
        seen.add(rel)
        out.append((path, url, int(entry.get("bytes") or 0), "direct"))
    return out


def _disk_free(path: Path) -> int:
    path.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(path).free


def _member_rel(name: str) -> Path:
    rel = _safe_rel(name.replace("\\", "/"))
    if str(rel) in ("", ".", "datei") and (".." in name or name.startswith("/") or name.startswith("\\")):
        raise RuntimeError("Real-Debrid Inventory: unsicherer Pfad im Archiv")
    text = name.replace("\\", "/")
    if text.startswith("/") or text.startswith("\\") or ".." in Path(text).parts:
        raise RuntimeError(f"Real-Debrid Inventory: unsicherer Pfad im Archiv («{Path(name).name}»)")
    return rel


def _norm_rel(name: str) -> str:
    return str(_member_rel(name)).replace("\\", "/").lower()


def _expected_audio_rel(info: dict) -> dict[str, tuple[str, int]]:
    """Normalized relative path → (torrent path, uncompressed size). Duplicate paths are rejected."""
    out: dict[str, tuple[str, int]] = {}
    for f in _selected_audio_files(info):
        raw = _file_path(f)
        rel = str(_safe_rel(raw)).replace("\\", "/").lower()
        if rel in out:
            raise RuntimeError(f"Real-Debrid Inventory: doppelter Zielpfad («{Path(raw).name}»)")
        out[rel] = (raw, int(f.get("bytes") or 0))
    return out


def _zip_member_kind(info: zipfile.ZipInfo) -> str | None:
    """None = ordinary file, 'dir', 'link', or 'unsafe'."""
    if info.is_dir() or info.filename.endswith("/"):
        return "dir"
    mode = (info.external_attr >> 16) & 0xFFFF
    if mode:
        if stat.S_ISLNK(mode):
            return "link"
        if stat.S_ISFIFO(mode) or stat.S_ISCHR(mode) or stat.S_ISBLK(mode) or stat.S_ISSOCK(mode):
            return "unsafe"
    return None


def _list_zip_members(archive: Path) -> list[tuple[str, int, str | None]]:
    try:
        with zipfile.ZipFile(archive) as zf:
            if zf.pwd is not None:
                raise RuntimeError("Real-Debrid Inventory: Archiv ist passwortgeschützt")
            out = []
            for info in zf.infolist():
                if info.flag_bits & 0x1:
                    raise RuntimeError("Real-Debrid Inventory: Archiv ist passwortgeschützt")
                kind = _zip_member_kind(info)
                if kind == "dir":
                    continue
                out.append((info.filename, int(info.file_size), kind))
            return out
    except zipfile.BadZipFile as exc:
        raise RuntimeError("Real-Debrid Inventory: Archiv konnte nicht geöffnet werden") from exc


def _unar_available() -> bool:
    return shutil.which(UNAR_BIN) is not None and shutil.which(LSAR_BIN) is not None


def _rar_member_kind(item: dict) -> str | None:
    name = str(item.get("XADFileName") or item.get("name") or "")
    if item.get("XADIsDirectory") or name.endswith("/"):
        return "dir"
    if item.get("XADIsLink") or item.get("XADLinkDestination"):
        return "link"
    ftype = str(item.get("XADFileType") or item.get("type") or "").lower()
    if ftype in ("link", "symlink", "hardlink"):
        return "link"
    if ftype in ("fifo", "socket", "character", "block", "device"):
        return "unsafe"
    return None


def _list_rar_members(archive: Path) -> list[tuple[str, int, str | None]]:
    if not _unar_available():
        raise RuntimeError(
            "Real-Debrid Inventory: Archiv erkannt (.rar); Entpacken nicht möglich, unar fehlt im Container"
        )
    try:
        proc = subprocess.run(
            [LSAR_BIN, "-j", str(archive)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except FileNotFoundError as extra:
        raise RuntimeError(
            "Real-Debrid Inventory: Archiv erkannt (.rar); Entpacken nicht möglich, unar fehlt im Container"
        ) from extra
    err = (proc.stderr or "").lower()
    if "password" in err:
        raise RuntimeError("Real-Debrid Inventory: Archiv ist passwortgeschützt")
    if proc.returncode != 0:
        raise RuntimeError("Real-Debrid Inventory: Archiv konnte nicht geöffnet werden")
    try:
        data = json.loads(proc.stdout)
    except ValueError as extra:
        raise RuntimeError("Real-Debrid Inventory: Archiv konnte nicht geöffnet werden") from extra
    rows = data if isinstance(data, list) else (data.get("lsarContents") if isinstance(data, dict) else None)
    members: list[tuple[str, int, str | None]] = []
    for item in rows or []:
        if not isinstance(item, dict):
            continue
        n = item.get("XADFileName") or item.get("name")
        if not n:
            continue
        if item.get("Encrypted") in (1, True, "1") or item.get("XADIsEncrypted"):
            raise RuntimeError("Real-Debrid Inventory: Archiv ist passwortgeschützt")
        kind = _rar_member_kind(item)
        if kind == "dir":
            continue
        sz = item.get("XADFileSize") or item.get("size") or 0
        try:
            members.append((str(n), int(sz), kind))
        except (TypeError, ValueError):
            members.append((str(n), 0, kind))
    if not members:
        raise RuntimeError("Real-Debrid Inventory: Archiv konnte nicht geöffnet werden")
    return members


def _reject_unsafe_members(members: list[tuple[str, int, str | None]]) -> list[tuple[str, int]]:
    """Path, symlink, type and duplicate-destination checks before any bytes are written."""
    files: list[tuple[str, int]] = []
    dests: set[str] = set()
    for name, sz, kind in members:
        if kind == "link":
            raise RuntimeError("Real-Debrid Inventory: Archiv enthält eine symbolische Verknüpfung")
        if kind == "unsafe":
            raise RuntimeError(
                f"Real-Debrid Inventory: Archiv enthält einen unsicheren Dateityp («{Path(name).name}»)"
            )
        rel = _norm_rel(name)
        if rel in dests:
            raise RuntimeError(
                f"Real-Debrid Inventory: doppelter Dateiname im Archiv («{Path(name).name}»)"
            )
        dests.add(rel)
        files.append((name, sz))
    return files


def _match_audio_members(info: dict, members: list[tuple[str, int]]) -> dict[str, tuple[str, int, str]]:
    """Map expected torrent relative path → (archive member name, listed size, original torrent path).

    Exact relative paths win. A basename is used only when that name is unique among expected
    audio files and unique among archive members.
    """
    expected = _expected_audio_rel(info)
    member_by_rel: dict[str, tuple[str, int]] = {}
    by_base: dict[str, list[str]] = {}
    for name, sz in members:
        rel = _norm_rel(name)
        member_by_rel[rel] = (name, sz)
        by_base.setdefault(Path(rel).name, []).append(rel)
    exp_base: dict[str, list[str]] = {}
    for rel in expected:
        exp_base.setdefault(Path(rel).name, []).append(rel)
    matched: dict[str, tuple[str, int, str]] = {}
    for rel, (raw, want) in expected.items():
        hit = member_by_rel.get(rel)
        if hit is None:
            bn = Path(rel).name
            cands = by_base.get(bn, [])
            if len(exp_base.get(bn, [])) == 1 and len(cands) == 1:
                hit = member_by_rel[cands[0]]
            elif len(cands) > 1 or len(exp_base.get(bn, [])) > 1:
                raise RuntimeError(
                    f"Real-Debrid Inventory: mehrdeutiger Pfad im Archiv («{Path(raw).name}»)"
                )
            else:
                raise RuntimeError(
                    "Real-Debrid Inventory: erwartete Audio-Datei fehlt im Archiv "
                    f"(«{Path(raw).name}»)"
                )
        _member_name, listed = hit
        if want and listed and abs(listed - want) > SIZE_TOLERANCE:
            raise RuntimeError(
                "Real-Debrid Inventory: extrahierte Dateigrösse weicht von den Torrent-Angaben ab "
                f"(«{Path(raw).name}»: erwartet {_fmt_bytes(want)}, erhalten {_fmt_bytes(listed)})"
            )
        matched[rel] = (hit[0], listed, raw)
    return matched


def _extract_zip(archive: Path, dest: Path, members: list[tuple[str, int, str | None]]) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    allowed = {name for name, _sz, kind in members if kind not in ("dir", "link", "unsafe")}
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            if info.filename not in allowed:
                continue
            rel = _member_rel(info.filename)
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)


def _extract_rar(archive: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [UNAR_BIN, "-force-overwrite", "-no-directory", "-output-directory", str(dest), str(archive)],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    err = (proc.stderr or "").lower()
    if "password" in err:
        raise RuntimeError("Real-Debrid Inventory: Archiv ist passwortgeschützt")
    if proc.returncode != 0:
        raise RuntimeError("Real-Debrid Inventory: Archiv konnte nicht geöffnet werden")


def _assert_no_links(root: Path) -> None:
    for f in root.rglob("*"):
        if f.is_symlink():
            raise RuntimeError("Real-Debrid Inventory: Archiv enthält eine symbolische Verknüpfung")


def _extracted_file(root: Path, member_name: str) -> Path | None:
    rel = _member_rel(member_name)
    direct = root / rel
    if direct.is_file() and not direct.is_symlink():
        return direct
    want = rel.name.lower()
    hits = [p for p in root.rglob("*") if p.is_file() and not p.is_symlink() and p.name.lower() == want]
    return hits[0] if len(hits) == 1 else None


def _finalize_extracted(extract_root: Path, part: Path, matched: dict[str, tuple[str, int, str]]) -> None:
    """Place each expected audio file at the torrent relative path (original names and folders)."""
    for rel, (member_name, _listed, raw) in matched.items():
        src = _extracted_file(extract_root, member_name)
        if src is None:
            raise RuntimeError(
                "Real-Debrid Inventory: erwartete Audio-Datei fehlt im Archiv "
                f"(«{Path(raw).name}»)"
            )
        dest = part / _safe_rel(raw)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.resolve() != src.resolve():
            shutil.move(str(src), str(dest))


def _validate_extracted(dest: Path, info: dict, matched: dict[str, tuple[str, int, str]]) -> None:
    _assert_no_links(dest)
    expected = _expected_audio_rel(info)
    for rel, (member_name, _listed, raw) in matched.items():
        src = _extracted_file(dest, member_name)
        if src is None:
            raise RuntimeError(
                "Real-Debrid Inventory: erwartete Audio-Datei fehlt im Archiv "
                f"(«{Path(raw).name}»)"
            )
        want = expected[rel][1]
        got = src.stat().st_size
        if want and abs(got - want) > SIZE_TOLERANCE:
            raise RuntimeError(
                "Real-Debrid Inventory: extrahierte Dateigrösse weicht von den Torrent-Angaben ab "
                f"(«{Path(raw).name}»: erwartet {_fmt_bytes(want)}, erhalten {_fmt_bytes(got)})"
            )


def _extract_downloaded_archive(archive: Path, part: Path, info: dict, packed_size: int) -> None:
    ext = archive.suffix.lower()
    raw_members = _list_zip_members(archive) if ext == ".zip" else _list_rar_members(archive)
    members = _reject_unsafe_members(raw_members)
    matched = _match_audio_members(info, members)
    uncompressed = sum(sz for _, sz in members) or packed_size
    if packed_size and uncompressed > packed_size * MAX_ARCHIVE_RATIO:
        raise RuntimeError("Real-Debrid Inventory: Archiv-Angaben sind unplausibel (zu stark komprimiert)")
    need = int(uncompressed * EXTRACT_OVERHEAD) + packed_size
    free = _disk_free(part)
    if free < need:
        raise RuntimeError(
            "Real-Debrid Inventory: zu wenig Speicherplatz zum Entpacken "
            f"(benötigt etwa {_fmt_bytes(need)}, frei {_fmt_bytes(free)})"
        )
    work = part / ".extract"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    try:
        if ext == ".zip":
            _extract_zip(archive, work, raw_members)
        else:
            _extract_rar(archive, work)
        _validate_extracted(work, info, matched)
        _finalize_extracted(work, part, matched)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        try:
            archive.unlink()
        except OSError:
            pass


def _plan_marker(marker: str, tid: str, pairs: list[tuple], info: dict | None = None) -> None:
    expected = sum(max(1, t[2] if len(t) > 2 else 1) for t in pairs)
    _marker_plans[marker] = {
        "tid": tid,
        "pairs": [(t[0], t[1], t[3] if len(t) > 3 else "direct") for t in pairs],
        "expected": expected,
        "fails": 0,
        "next_try": 0.0,
        "info": info,
    }


def _fetch_files(root: Path, marker: str, pairs: list, expected: int, info: dict | None = None) -> None:
    final = root / marker
    part = root / (".teil-" + marker)
    st = _fetching.setdefault(marker, {"done": 0, "total": expected, "error": None})
    st["total"] = expected
    try:
        shutil.rmtree(part, ignore_errors=True)
        with httpx.Client(timeout=httpx.Timeout(60, read=300), follow_redirects=True) as http:
            for item in pairs:
                name, url = item[0], item[1]
                kind = item[2] if len(item) > 2 else "direct"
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
                    if limit and abs(written - limit) > SIZE_TOLERANCE:
                        raise RuntimeError("Real-Debrid Inventory: unvollständige Datei")
                if kind == "archive":
                    if not info:
                        raise RuntimeError("Real-Debrid Inventory: Archiv erkannt; Entpacken ohne Torrent-Metadaten nicht möglich")
                    _extract_downloaded_archive(dest, part, info, written)
        if not any(p.is_file() and p.name != DONE_FILE for p in part.rglob("*")):
            raise RuntimeError("Real-Debrid Inventory: nach dem Abruf keine Audio-Datei vorhanden")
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


def _local(root: Path, marker: str, pairs: list, expected: int, info: dict | None = None) -> dict:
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
                args=(root, marker, pairs, expected, info or plan.get("info")),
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
                for row in summaries:
                    tid = str(row.get("id") or "")
                    if not tid or not _worth_detail_lookup(row, sig_words, phrases):
                        continue
                    try:
                        info = api.torrent_info(tid)
                    except RuntimeError as exc:
                        errors.append(str(exc))
                        continue
                    if not info:
                        if (row.get("status") or "") == "downloaded" and _matches_summary(row, sig_words, phrases):
                            label = (_filename_plain(row) or tid)[:80]
                            errors.append(
                                f"Real-Debrid Inventory: «{label}» ({tid}): in Real-Debrid nicht als fertiges Hörbuch verfügbar"
                            )
                        continue
                    if not _potentially_relevant(row, info, sig_words, phrases):
                        continue
                    pairs, map_err = _map_audio_links(info)
                    if map_err:
                        errors.append(_mapping_diagnostic(tid, info, map_err))
                        pairs = []
                    hit = _build_search_hit(info, pairs)
                    results.append(hit)
                    _info_cache[hit["guid"]] = info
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

    def mark_hit(self, book_id: int, hit: dict) -> None:
        """Align listed verdict with submit() for this book. Native scoring runs first."""
        guid = hit.get("guid") or ""
        try:
            tid = _parse_guid(guid)
        except Exception:
            return
        why = _adopt_block_reason(tid, guid, book_id)
        if not why:
            return
        hit["adopt_blocked"] = True
        reasons = list(hit.get("reasons") or [])
        text = why[:300]
        if not any(isinstance(x, dict) and text[:40] in str(x.get("text") or "") for x in reasons):
            reasons.insert(0, {"points": -100, "text": text})
        hit["reasons"] = reasons
        if hit.get("verdict") != "verworfen":
            hit["verdict"] = "verworfen"
            hit["score"] = 0

    def submit(self, guid: str, marker: str) -> str:
        tid = _parse_guid(guid)
        book_id = _book_id_from_marker(marker)
        lock = _adopt_locks.setdefault(tid, threading.Lock())
        with lock:
            with ADOPT_LOCK:
                info = _info_cache.get(guid)
                if not info:
                    self.refresh(guid)
                    info = _info_cache[guid]
                _reserve(tid, marker)
                try:
                    _adopted(tid, guid, info, book_id)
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
        info = None
        if plan and plan.get("tid") == tid and plan.get("pairs"):
            pairs = plan["pairs"]
            expected = int(plan.get("expected") or 1)
            info = plan.get("info")
        else:
            info = api.torrent_info(tid)
            if not info:
                return {"state": "failed", "error": "Torrent nicht mehr in Real-Debrid"}
            triples = _pair_files(info, api)
            pairs = [(t[0], t[1], t[3] if len(t) > 3 else "direct") for t in triples]
            expected = sum(max(1, t[2]) for t in triples)
            _plan_marker(marker, tid, triples, info)
        local = _local(root, marker, pairs, expected, info)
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


def _map_audio_links_for_test(info: dict) -> tuple[list[tuple[dict, str]], str | None]:
    return _map_audio_links(info)