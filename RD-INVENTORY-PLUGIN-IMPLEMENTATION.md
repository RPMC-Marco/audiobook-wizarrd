# RD Personal Inventory Plugin — V1 Implementation Report

## 1. Implementation summary

V1 delivers a self-contained acquisition plugin at `plugins/rdinventory.py` that registers source key `rdinventory` (`Real-Debrid Inventory`) via the native ABW plugin loader (`ABW_PLUGINS_DIR`). It searches the user’s **existing** Real-Debrid torrent list (status `downloaded` only), returns hits through Guided search and the scheduler, adopts torrent IDs on Start (no RD add/select/delete), fetches selected files locally into `TORRENT_COMPLETE_ROOT` using ABW marker conventions, and hands off to the existing verify/import pipeline.

No upstream `backend/abw` code, frontend, database schema, dependencies, or production image were changed.

## 2. Files added and modified

| Path | Action |
|------|--------|
| `plugins/rdinventory.py` | **Added** — plugin implementation |
| `plugins/README.md` | **Added** — plugin directory notes |
| `backend/tests/test_rdinventory_plugin.py` | **Added** — mocked RD API test suite (14 tests) |
| `docs/rdinventory-deployment.example.md` | **Added** — non-executed deployment/rollback example |
| `RD-INVENTORY-PLUGIN-IMPLEMENTATION.md` | **Added** — this report |

**Upstream core (`backend/abw/**`, `frontend/**`): 0 files modified.**

## 3. Source commit and branch

| Item | Value |
|------|--------|
| Production baseline tag | `ext-v0.1.1` |
| Baseline implementation commit | `e26cbca` (scheduler `can_start()` / plugin-only readiness) |
| Branch | `feature/rdinventory-plugin` (from `dev` @ `03f534f`) |
| Report / plugin commit | *(see git log after merge to `dev`)* |

## 4. Upstream core modification count

**0** production core files modified.

## 5. Dependencies added

**None.** Uses existing `httpx` and ABW modules already in the image.

## 6. Plugin configuration

| Setting | Default | Purpose |
|---------|---------|---------|
| `ABW_RD_INVENTORY` | `0` (off) | Master enable |
| `ABW_PLUGINS_DIR` | `/plugins` | Loader path (bind-mount repo `plugins/` in deployment) |
| `DEBRID_API_KEY` | *(existing secret)* | RD API bearer token |
| `TORRENT_CLIENT` | — | Must be `realdebrid` |
| `TORRENT_COMPLETE_ROOT` | — | Download root (production: `/library-root/Downloaded`) |
| `ABW_RD_INVENTORY_CACHE_SEC` | `30` | In-memory list cache TTL (seconds); `0` = refetch every search |
| `ABW_RD_INVENTORY_MAX` | `2000` | Max torrent **list** rows scanned per inventory refresh |
| `ABW_RD_INVENTORY_PAGE_LIMIT` | `100` | RD `/torrents` page size (≤ API max) |

Place `rdinventory` first in admin **source order** when desired; plugin `order = 2` only affects default ordering relative to other plugins.

## 7. API behavior and safety boundaries

**Allowed (implemented in `_RdApi` only):**

- `GET /user` — readiness / `can_start()`
- `GET /torrents` — paginated inventory
- `GET /torrents/info/{id}` — detail + file/link mapping
- `POST /unrestrict/link` — resolve selected file links before local HTTP GET

**Never called:** add magnet/torrent, `selectFiles`, delete, global cache, scraping.

- Only `status == downloaded` torrents are offered (list pre-filter + detail re-check).
- Non-audio selections filtered (`verify`-compatible suffix set).
- List/detail schema: require equal counts of selected paths and `links` before exposing a hit.
- Auth failures, 429, HTTP errors → user-visible error strings; no secrets logged.
- File download uses a **separate** `httpx` client without RD Authorization on CDN hosts.

## 8. Matching and search behavior

- Uses existing `search.guided()` → `scoring.score()` — thresholds unchanged.
- Hits: `guid = rd:{id}`, `source = rdinventory`, `indexer = Real-Debrid`, title from RD filename, `size` from selected bytes, **no** `seeders`.
- Search tokens derived from ABW slow queries (`usenet.slow_queries`); local substring match on list filenames before detail fetch.
- Unrelated media (video-only, incomplete, waiting selection) excluded.

## 9. Scheduler integration

- Unchanged scheduler interval, batch limits, backoff.
- `search.can_start()` true when plugin `configured()` and `can_start()` (RD user OK) even without Prowlarr/Usenet — preserves `ext-v0.1.1` behavior.
- Due-book auto search calls `guided(early_stop=True)`; plugin participates when active in source order and no sure hit found in earlier sources.

## 10. Cache behavior / Search again

- **Inventory list cache:** module-level, TTL `ABW_RD_INVENTORY_CACHE_SEC`. Pagination results stored until expiry or process restart.
- **Search again:** API `GET /api/books/{id}/search?fresh=1` forces a new `guided(fresh=True)` and re-runs plugin `search()`, but the plugin **does not** receive the `fresh` flag. Newly added RD torrents may be invisible until the inventory cache expires unless TTL is `0` or the process restarts.
- **Documented limitation:** no core change for forced inventory invalidation on Search again.

Per-hit `torrent_info` is always fetched for filename-matched candidates (not list-cached).

## 11. Duplicate and concurrency protection

- `submit()` checks `download` for active states (`queued` … `imported`) with matching `guid` or `client_id` (RD torrent id).
- Per-torrent `threading.Lock` + global adopt lock around check + adopt.
- **Residual race:** two concurrent `grab()` calls for different books could both pass `submit()` before either INSERT commits (SQLite autocommit). Same limitation as other sources without a core transaction — **not proven safe for concurrent double-grab**; mitigated by ABW’s per-book active-download check, not by global RD-id locking at grab level.
- Re-added RD torrents with a **new** RD id but same info-hash are **not** deduplicated (no hash column in schema).

## 12. Permissions and privacy

| Action | Non-admin `user` | Admin |
|--------|------------------|-------|
| Guided search (`/api/books/{id}/search`) | **403** (not in `USER_READ`) | Allowed |
| Manual grab (`/api/books/{id}/grab`) | **403** (not in `USER_WRITE`) | Allowed |
| Per-book autosearch (`/api/books/{id}/autosearch`) | **Allowed** (`USER_WRITE`) | Allowed |

**Deployment note:** autosearch can still invoke automatic acquisition for **sure** matches via existing `auto_one()` — same as Usenet/torrent. Initial acceptance should keep automation disabled globally; inventory does not add a separate plugin permission hook (`active_for` cannot read request role without core changes).

Personal RD inventory is exposed only to sessions that can call search/grab (admin by default API rules).

## 13. Local retrieval, validation, import

- `status()` unrestricts links, then fetches into `.teil-{marker}` → atomic rename to `abw-*` with `.abw-fertig`.
- `_safe_rel()` strips `..` and absolute segments.
- Ambiguous path/link counts → failed status / `RuntimeError` on grab path.
- `importer.source_root("rdinventory")` → `TORRENT_COMPLETE_ROOT` (hardlink-capable same as Debrid client).
- No RD `remove()` on failure, cancel, or import.

## 14. Test results

### New plugin tests (`test_rdinventory_plugin.py`)

| Result | Count |
|--------|------:|
| Passed | 14 |
| Failed | 0 |
| Skipped | 0 |

Coverage includes: disabled-by-default, registration, `can_start`/scheduler readiness, filtering, pagination cap, list/detail mismatch, 429 handling, inventory cache reuse, Guided grab/track/duplicate submit, path safety, forbidden RD mutations, admin-only API paths, missing credentials.

### Full backend regression (Linux target)

| Environment | Passed | Failed | Skipped | Notes |
|-------------|-------:|-------:|--------:|-------|
| **Docker Linux** (`python:3.13` + ffmpeg) | — | — | — | Docker CLI not available on dev host |
| **Windows** (Python 3.13, `tests/` minus `test_data_dir.py`) | 586 | 17 | 0 | Failures are existing platform-specific tests (folders/trash/restructure paths), unrelated to plugin |
| **Extension CI** (`.github/workflows/extension.yml`) | *pending push* | | | Ubuntu 24.04 + ffmpeg — authoritative for release gate |

No test invokes RD add/select/delete endpoints (mock fails the test if called).

## 15. Known limitations

- Search-again vs inventory cache (§10).
- Concurrent cross-book grab race on same RD id (§11).
- Hash-based duplicate across new RD ids.
- Inventory scan cap with explicit error when truncated.
- Scheduler may miss very new RD items until book is due again + cache TTL.

## 16. Deviations from approved design

None material. Design doc `RD-INVENTORY-PLUGIN-DESIGN.md` was not present in the repo at implementation time; behavior follows the authorized task specification in chat.

## 17. Unresolved safety / deployment blockers

| Blocker | Severity | Mitigation |
|---------|----------|------------|
| User role autosearch + sure auto-grab | Operational | Disable global automation; accept or restrict autosearch in admin policy |
| Search again + inventory cache | UX | Lower `ABW_RD_INVENTORY_CACHE_SEC` or restart container after bulk RD adds |
| Concurrent double-grab same RD id | Low | Rare; manual duplicate error in normal sequential use |

No core patch required for V1 acceptance if admin-only manual workflow is primary.

## 18. Proposed production deployment

See `docs/rdinventory-deployment.example.md`:

1. Pin existing `ext-v0.1.1` digest (`sha256:19bd39d5…`).
2. Read-only bind mount host directory containing `rdinventory.py` → `/plugins`.
3. Set `ABW_RD_INVENTORY=1`; keep existing `DEBRID_API_KEY` and `TORRENT_COMPLETE_ROOT`.
4. Set source order: `rdinventory` before Prowlarr/Usenet in admin settings.
5. Leave automation off for initial acceptance; verify Guided search + Start as admin.

## 19. Rollback

1. `ABW_RD_INVENTORY=0` or remove plugins mount; recreate container on same image digest.
2. Do not delete RD account torrents.
3. In-flight `download` rows with `source=rdinventory` remain; remount plugin to resume tracking if needed.

## 20. Production modification confirmation

**Production was not modified** during this task (no NAS deploy, no live RD calls, no production DB changes, no image rebuild).

---

## Repository diff summary (upstream footprint)

```
 plugins/rdinventory.py                      | ~430 lines (new)
 plugins/README.md                           | small (new)
 backend/tests/test_rdinventory_plugin.py    | ~360 lines (new)
 docs/rdinventory-deployment.example.md      | small (new)
 RD-INVENTORY-PLUGIN-IMPLEMENTATION.md       | this file (new)

 backend/abw/**                              | 0 changed
 frontend/**                                | 0 changed
```

Verify with: `git diff e26cbca..HEAD --stat -- backend/abw frontend`