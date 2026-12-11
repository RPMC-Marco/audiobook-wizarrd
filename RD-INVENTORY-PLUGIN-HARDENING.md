# RD Inventory Plugin — Hardening Report

Baseline reviewed: `dev` @ `7d98b71`. **Production was not modified.**

## Changes made (and why)

| Area | Change | Rationale |
|------|--------|-----------|
| **Candidate filtering** | Summary match uses `scoring.plain()` / `significant()` tokens (phrase + word overlap), not raw substring on filenames | Improves recall for underscores, dots, reordered author/title, unicode; still pre-filters before RD detail calls |
| **Duplicate protection** | `ADOPT_BLOCKING` includes `done` and `split`; checks `guid` globally and `client_id` with `source=rdinventory` | Prevents re-adoption after ABS import completes |
| **Reservations** | Short-lived in-memory `tid → marker` reservations (`ABW_RD_INVENTORY_RESERVE_SEC`, default 120s) | Narrows submit→INSERT race; expires automatically |
| **Hash dedupe** | Compare info-hash against cached torrent metadata for other active `rdinventory` rows (no schema change) | Blocks some re-added RD IDs when metadata still in cache |
| **File mapping** | Validates unrestricted `filename` vs torrent path; rejects duplicate `_safe_rel` destinations; http/https only; Content-Length check | Position-only mapping is insufficient when names disagree |
| **Errors / privacy** | `_safe_error()` strips URL schemes from messages | Avoids leaking unrestricted URLs in errors |
| **Tracking** | Per-marker download plan caches unrestricted URLs; skips RD calls when `.abw-fertig` exists; byte-based progress; bounded fetch retries/backoff; per-row status isolation | Less API load on QNAP; fair multi-download tracking |
| **Cache bounds** | Prune `_info_cache`, `_marker_plans`, expired reservations | Prevents unbounded growth |

**Unchanged by design:** 30s inventory list cache default, scoring thresholds, scheduler, core/frontend/DB, dependencies.

## Files changed

| File | Action |
|------|--------|
| `plugins/rdinventory.py` | Modified (hardening) |
| `backend/tests/test_rdinventory_plugin.py` | Modified (unrestrict filename fixture) |
| `backend/tests/test_rdinventory_hardening.py` | **Added** (17 tests) |
| `RD-INVENTORY-PLUGIN-HARDENING.md` | **Added** (this report) |

**Upstream `backend/abw/**` modifications: 0**

## Commits

| Commit | Description |
|--------|-------------|
| `a33bcc4` | RD Inventory hardening + acceptance tests |
| `4e53cb4` | Test `PYTHONPATH` for `plugins/` (CI) |

Parent: `7d98b71` on `dev`. Branch head: `4e53cb4`.

## Test results

### Plugin + hardening suites (mocked RD API)

| Suite | Passed | Failed | Skipped |
|-------|-------:|-------:|--------:|
| `test_rdinventory_plugin.py` | 14 | 0 | 0 |
| `test_rdinventory_hardening.py` | 17 | 0 | 0 |
| **Total** | **31** | **0** | **0** |

Coverage highlights:

- Normalized filename filter matrix (spaces, underscores, periods, series/volume, unicode, negatives)
- Native `scoring.score()` on RD hits; `auto_one()` scheduled path
- Concurrent grab of same RD id (one success)
- `done` download blocks re-grab
- Hash collision when both torrents cached (session-scoped)
- Ambiguous / duplicate path mapping failures
- Status skips repeat `/unrestrict/link` when plan exists
- Search-again inventory cache behavior (documented limitation)
- API permission: search/grab 403 for `user`; autosearch/series autosearch 200
- **E2E (ffmpeg):** guided → grab → `track()` → `verify_arrived()` → `importer.execute()` with hardlink on same filesystem
- Forbidden RD mutation endpoints not called on failure paths

### Linux regression (Extension CI)

| Status | Link |
|--------|------|
| **636 passed**, 1 failed (rerun) | [run 48682944015](https://github.com/RPMC-Marco/audiobook-wizarrd/actions/runs/48682944015) — unrelated `test_readalong::test_endpunkt` (401); plugin suites green |

Prior baseline: **620 passed** @ `7d98b71` ([run 48681109939](https://github.com/RPMC-Marco/audiobook-wizarrd/actions/runs/48681109939)).

## End-to-end isolated acquisition

`test_end_to_end_pipeline` (requires `ffmpeg`):

1. Mock RD list/info/unrestrict + HTTP file payload (sine MP3 via ffmpeg).
2. `search.guided(fresh=True)` → `search.grab()` → repeated `search.track()` until `arrived`.
3. `search.verify_arrived()` with controlled probe/decode mocks → `verified`/`review`.
4. `importer.execute()` → library path with **hardlink** (`st_ino` match) on same temp filesystem.

ABS sync not required for this test; import uses native `importer.execute()`.

## Permissions findings

| Entry point | `user` role | `admin` |
|-------------|-------------|---------|
| `GET /api/books/{id}/search` | 403 | OK |
| `POST /api/books/{id}/grab` | 403 | OK |
| `POST /api/books/{id}/autosearch` | 200 | OK |
| `POST /api/series/{id}/autosearch` | 200 | OK |

**Deployment blocker (unchanged):** The plugin contract has no access to the authenticated role. Non-admin **autosearch** can still reach `auto_one()` → `guided()` → `grab()` for **sure** matches if inventory is enabled and earlier sources do not preempt.

**Operational mitigations (no core changes):** keep `ABW_RD_INVENTORY=0` until admin-only acceptance; disable per-book/series autosearch for non-admin users in policy; keep global automation off during acceptance.

## Resolved vs accepted limitations

| Item | Status |
|------|--------|
| `done` state re-adoption | **Resolved** |
| Normalized pre-filter | **Resolved** |
| Submit→INSERT race | **Mitigated** (reservation + DB checks); residual SQLite race without core transaction |
| Repeat unrestrict on every track tick | **Resolved** (per-marker plan) |
| Byte-based progress | **Resolved** |
| Hash dedupe across new RD ids without cache | **Accepted limitation** (no hash column; optional future sidecar rejected as inventory DB) |
| Search again vs list cache | **Accepted limitation** (no `fresh` in plugin API) |
| Admin-only autosearch | **Unresolved without core** (blocker) |

## Remaining deployment blockers

1. **Non-admin autosearch + sure auto-grab** — document; require operational controls for initial production.
2. **Search again freshness** — lower `ABW_RD_INVENTORY_CACHE_SEC` or restart if bulk RD adds must show immediately.

No new code blockers identified beyond V1 report.

## Recommended deployment procedure

Unchanged from `docs/rdinventory-deployment.example.md` and `RD-INVENTORY-PLUGIN-IMPLEMENTATION.md`:

- Pin `ext-v0.1.1` digest; read-only `/plugins` mount with `rdinventory.py`.
- `ABW_RD_INVENTORY=1`; existing `DEBRID_API_KEY` and `TORRENT_COMPLETE_ROOT`.
- Place `rdinventory` first in source order when desired.
- **Initial acceptance:** global automation off; manual Guided search + Start as **admin**; verify autosearch policy.

## Production confirmation

**Production host, database, settings, image, and live RD usage were not modified** during this hardening pass.