# AudioBook Wizarrd — Upstream synchronization assessment

## ext-v0.3.8 candidate — 30 December 2026

Prepared extended release `ext-v0.3.8` from branch `sync/upstream-v0.39.8`. Cherry-pick of peeled tags `v0.39.1` `121054f`, `v0.39.4` `981c62c`, `v0.39.6` `d8ccc69`, `v0.39.8` `b92f2ac` onto `origin/dev` `658b988`. Upstream `main` matched `b92f2ac`. Native #61 blobs match contribution `e1e155f` (`bundle.py` `0f7632eb`, `test_issue_58_split_order.py` `315b0c68`). Native #57 remains identical. Not replayed.

### Fork footprint (existing upstream application files)

Before (dev `658b988` vs v0.38.0): **15** files, **+363/−21** core application lines (plus additive modules/docs/tests). After (this branch vs v0.39.8): the same **15** files, still **+363/−21** of the same kind (VPN flags, MCP privacy, linked identity, `plugins.load()`, `mark_hit`, `unar` + COPY). No new core file was patched. Additive VPN pages and locale keys sit beside upstream, not instead of it.

| Patch | Verdict | Why |
|---|---|---|
| MCP `library_stats` caller-scoped hours | **Retain** | Native admin path still returns aggregate hours. `register_tool` cannot replace an existing name. |
| `listening_overview` requires `scope=all` | **Retain** | Native still has no required scope. Permission boundary. |
| `auth.linked_account` + token `abs_*` columns | **Retain** | API keys otherwise lack linked identity. |
| `plugins.load()` in MCP list/call | **Retain** | Native startup does not load plugins; first `tools/list` would miss plugin tools. |
| `search.mark_hit` plugin hook | **Retain** | RD Inventory listing/adopt. Four lines on the native plugin object. |
| Remaining `abw_ext` tools | **Retain** | Still no native `list_series` / `catalogue_status` / maintain and chapter previews. Host `/plugins` bind-mount would hide an image copy, so the package stays `COPY`'d to `/app`. |
| Optional `abw_vpn` | **Retain** | Not an upstream feature. Isolated package + small `api.py`/`App.tsx` attach. |
| `unar`/`lsar` in Dockerfile | **Retain** | RD Inventory member/symlink/encrypted-archive checks. Native `bsdtar` unpacks whole client downloads only. |
| Technical-retry core patch | **Stay shelved** | Native conversion recovery is M4B restart cleanup, not acquisition retry. |
| PR #61 / #57 | **Adopted native** | Identical blobs; no fork copy. |

**Not retired:** none of the remaining core patches have native functional and security parity in 0.39.8. Shrinking them would weaken privacy, identity, archive checks, or inventory.

**Future upstream contributions (not filed):** caller-scoped MCP hours; required `scope=all` on aggregate listening; `plugins.load()` before `tools/list`; optional `unar` in the official image. No new issues or PRs in this cycle.

The ext-v0.3.7 candidate below is preserved as history.

---

## ext-v0.3.7 candidate — 28 December 2026

Prepared extended release `ext-v0.3.7` from branch `sync/upstream-v0.38.0`. Cherry-pick of peeled tags `v0.36.2` `16c7c5e`, `v0.37.0` `a44c237`, `v0.37.1` `1cccd95`, `v0.38.0` `df2c511` onto `origin/dev` `6994c85` because upstream still rewrites history. Cherry-pick is not used to skip tagged improvements. Upstream `main` matched `df2c511`. The 79-file tagged delta is on this branch.

**Upstream-first overlap:** overlapping files (`Dockerfile`, `api.py`, `search.py`, `mcp.py`, `mcp_read.py`, `auth.py`, locales, `App.tsx`, settings registry, `whatsnew.ts`) take the v0.38.0 implementation. Fork edits are the smallest additions still required (VPN UI flag and routes, MCP caller-scoped hours, `listening_overview` `scope=all`, `plugins.load()`, RD Inventory `mark_hit`, `unar` plus extension COPY). Native #57 files (`bundle.py`, `scoring.py`, `test_shared_prefix_bundles.py`) match v0.38.0 with no extra fork copy. Restored upstream French `"aus": "désactivé"` (the fork had `"éteint"`; VPN uses its own `"VPN aus"` key).

**Intentionally not in this candidate (justified):**

| Change | Why excluded |
|---|---|
| Open PR [#61](https://github.com/moritzfrey95-beep/audiobook-wizarrd/pull/61) split flatten order | Not in any stable server tag. No maintainer comment or port yet. Including it would mix a pending patch into a routine tagged sync. Adopt native once it lands in a verified tag. |
| Fork technical-retry core patch | Already shelved at ext-v0.3.5; upstream `retry=true` / Trotzdem herunterladen is the live behaviour. |

**Kept (not an upstream tagged feature to drop):** caller-scoped MCP `library_stats` (native admin path is still aggregate hours), linked API-key identity, remaining preview tools, RD Inventory archive/member/symlink/size checks, optional VPN location selection, `unar`/`lsar` beside `bsdtar`. Custom image still required.

The W03 candidate below is preserved as history.

---

## W03 candidate — 20 December 2026

Prepared extended release `ext-v0.3.0` from branch `sync/upstream-v0.22.1`. Production remains `ext-v0.2.0` until a later approved deploy. The `release` branch is unchanged.

Pinned upstream: annotated tag `v0.22.1` → `a97b8dd6c540883dc3095ed5b4999684fcc06e6a`. Latest server tag at verification. `upstream/main` is one CI-only commit ahead (`6a838b0`, trash-folder test). GitHub Releases currently publish Android `app-v*` tags, not server Release objects.

Adopted native personal and administrator MCP tools. Remaining custom tools: `list_series`, `catalogue_status`, `maintain_queue`, `maintain_report`, `series_audit`, `maintain_preview`, `chapter_preview`. Kept caller-scoped MCP `library_stats`, explicit `listening_overview` `scope=all`, linked API-key identity, technical retry, RD Inventory, and `unar`. Official image still lacks `unar`, remaining preview tools, and MCP `plugins.load()`. Custom Docker image is still required.

The 18 December 2026 assessment below is preserved as history.

---

# Previous assessment — 18 December 2026

Integration candidate only. Not merged to `dev`, not tagged, not deployed.

## 1. Verified repository baselines

Refreshed 18 December 2026 in `D:\Cursor\projects\audiobook-wizarrd`.

| Item | Value |
| --- | --- |
| Fork | https://github.com/RPMC-Marco/audiobook-wizarrd |
| Upstream | https://github.com/moritzfrey95-beep/audiobook-wizarrd |
| Common ancestor | `1b2def62681e3db21070afd064785189b10c37a3` |
| Fork `dev` / previous baseline | `812a26f48a8105eeb4c834ddd5c4e45cbec5d3e3` (tag `ext-v0.1.3`) |
| Our advertised base before this work | 0.13.0 |
| Production image | ext-v0.1.3 |
| MCP extension | 0.1.1 |
| Pinned upstream | `dda1a3ff9659b71a2109ef51271c8aa879b0b7f1` (v0.17.2) |
| Unique commits before merge | upstream 31, fork 27 |

Recoverable baseline: `origin/dev` and tag `ext-v0.1.3` still point at `812a26f`. First parent of the merge is that commit. Uncommitted pre-sync work remains in `stash@{0}` (`pre-upstream-sync uncommitted (preserve)`). `_imported/` is still untracked.

No published branch history was rewritten.

## 2. Selected upstream target

**v0.17.2** at `dda1a3ff9659b71a2109ef51271c8aa879b0b7f1` (`upstream/main` as of this work).

This is the current upstream release, not an in-between tag. Native plugin acquisition, Guided Search by source, metrics-only API keys, archive unpack, and the four accepted core fixes are all in this tree.

## 3. Integration branch and commit

- Branch: `sync/upstream-v0.17.2` (created from `812a26f`, not from `dev` after the merge).
- Merge commit: `1a9302af5a39244429f819b742479c40ff8cdc9e` (parents `812a26f` + `dda1a3f`).
- Follow-up: `fab7a8f` (regression-test alignment, isolated migration check, this report).
- Not merged to `dev` or `release`. No tags. No production deploy.

## 4. Upstream changes adopted

Taken as-is from v0.17.2 unless noted in section 7.

**Search and acquisition:** multiple torrent indexers, per-indexer throttling and lockout, source-by-source Guided Search, configurable stop score, native plugin `can_start()`, Real-Debrid background link processing, search caching, sub-series matching, bundle scoring/splitting.

**Verification and import:** duration checks, wrong-volume and duplicate-format detection, alternative edition detection, native `bsdtar` unpack, persistent ffprobe cache, conversion scheduling, manual import, Windows-safe folder naming, placement rules.

**Authentication and MCP:** linked Audiobookshelf login, password change that can write through to Audiobookshelf (not exercised here), API key `scope=metrics`, listening statistics via `metrics.collect(only=)`, server timezone, existing MCP `admin` / write gates.

**Infrastructure:** additive SQLite migrations, Dockerfile 0.17.2 + libarchive-tools, dependency and CI updates, restructured admin UI and Guided Search, “what's new” notifications, Android app updates.

Fork `can_start()` and `missing_monitored` now match upstream. Chapter lookup uses upstream `region()` / `AUDIBLE_REGION_*`. Metrics collection uses upstream `collect(only=)`.

## 5. Conflict resolution summary

Nine conflicted files. Resolutions:

| File | Resolution |
| --- | --- |
| `Dockerfile` | Upstream image 0.17.2, `libarchive-tools`, plus fork `unar` and `COPY …/abw_ext`. |
| `backend/abw/search.py` `can_start` | Upstream (plugins already included). |
| `backend/abw/search.py` `grab` | Upstream `AlreadyRejected` + `retry=`, plus fork auto-block on technical failures. |
| `backend/abw/mcp.py` `library_stats` | Caller-scoped `metrics.collect(only=linked account)`. Keep `register_tool`. |
| `backend/abw/metrics.py` | Upstream `collect(only=)`. Drop fork `personal` / `listening_hours_scope`. |
| `backend/abw/chapters.py` | Upstream `region()`. Drop `chapter_region`. |
| `backend/abw/auth.py` | Upstream `token_scope` plus fork `abs_*` columns for MCP identity. |
| `frontend/src/SearchDialog.tsx` | Upstream icon button; keep `technical_retry` tooltip. |
| `backend/abw/locales/{en,fr}.json` | `{**upstream, **fork-only keys}`. |

## 6. Accepted upstream fixes and retired custom patches

Moritz confirmation: https://github.com/RPMC-Marco/audiobook-wizarrd/issues/5#issuecomment-7728623392 (15 December 2026). No duplicate upstream PRs.

| Fix | Status |
| --- | --- |
| 1. Scheduled search / quality upgrades with any ready source | **Fully superseded.** Upstream `can_start()` includes plugins. `upgrade.py` no longer forked. |
| 2. Missing monitored counts treat unset flags as monitored, explicit 0 as excluded | **Fully superseded.** Same SQL in upstream `metrics.collect()`. |
| 3. MCP `library_stats` hours scoped to the caller | **Partially superseded.** Upstream Prometheus/admin aggregate is correct (`collect()` / `collect(only=)`). MCP for admins still returns **all** hours upstream. Fork keeps MCP hours on the authenticated linked account; admins use `listening_overview`. |
| 4. Chapter lookup uses the configured Audible marketplace | **Fully superseded.** Upstream `chapters.region()` reads `AUDIBLE_REGION_*`. |

Retired from core: `chapter_region()`, `metrics.collect(..., personal=)`, `listening_hours_scope`, the fork-only `can_start()` docstring/body, the fork `upgrade.py` usenet gate.

Regression coverage kept and retargeted: `test_metrics_scope.py`, `test_chapter_region.py`, `test_ohne_usenet.py`, `test_technical_retry.py`.

## 7. Remaining core differences

Versus pinned upstream, core files that still differ:

| File | Why it remains |
| --- | --- |
| `backend/abw/mcp.py` | `register_tool` / `abw_ext` load; caller-scoped `library_stats`. |
| `backend/abw/auth.py` | `linked_account()`; API tokens carry `abs_user_id` for MCP isolation. |
| `backend/abw/search.py` | Technical retry (failed download with no audio checks is not `AlreadyRejected`). |
| `frontend/src/SearchDialog.tsx` | `technical_retry` tooltip on the upstream icon button. |
| `Dockerfile` | Install `unar`; copy `abw_ext`. |
| `backend/abw/locales/{en,fr}.json` | RD Inventory, technical retry, and extension strings (86 extra English keys). |
| `frontend/src/locales/{en,fr}.json` | `Erneut herunterladen`. |
| `.github/workflows/extension.yml` | Fork CI, `unar` + `libarchive-tools`, `sync/**` trigger. |

Fork-only trees (not core patches): `backend/extensions/`, `plugins/rdinventory.py`.

## 8. MCP compatibility findings

- Extension 0.1.1 still loads through `mcp.register_tool` (`ABW_EXT` default on).
- `tools/list` and `tools/call` go through `allowed()`: write switches, `admin: True` for administrative tools.
- Personal tools stay on the authenticated account. `user_listening` requires an explicit user. `listening_overview` requires `scope=all`. No session switch.
- Existing API keys remain valid. Token rows gain nullable `scope`; existing keys stay full-privilege (`NULL`).
- Metrics-only keys (`scope=metrics`) cannot call `/api/mcp` (`api.py` `METRICS_PATHS` allow-list). Covered in `test_kennzahlen_schluessel_liest_nur_kennzahlen`.
- Linked-account password changes can still call `abs.set_password`. That path was not exercised. No Audiobookshelf writes were made.

## 9. RD Inventory compatibility findings

Plugin architecture unchanged: discovery from `ABW_PLUGINS_DIR`, `configured()` + `can_start()`, Guided Search source order, searches without Usenet/ABB.

Native unpack (`abw/unpack.py`, `bsdtar`) runs on arrived non-Usenet downloads. The plugin still extracts with `unar` during fetch, then **deletes** the archive. Native unpack therefore sees audio files, not a second archive. Do not route plugin archives through `bsdtar` without the plugin safety checks (symlinks, path traversal, member types, size ratio, free space).

Plugin still must not add, select, or delete Real-Debrid torrent records (no such API calls in `plugins/rdinventory.py`). No live acquisitions were started.

## 10. Database migration findings

Migrations remain additive `ALTER TABLE … ADD COLUMN` plus:

- `news.migrate`: sets `news:base` / `mig:news` (existing libraries start “what's new” at 0.15.35).
- `migrate_folder_safe`: existing libraries with `rel_path` keep `FOLDER_SAFE=0` unless overridden.
- `user_token.scope` added; existing tokens stay `NULL` (full rights).

Isolated test `test_upstream_migration.py` rebuilds a 0.13-era subset (series 11, book 31, user 7, API token 3, listen session, RD download 9) and applies current `db.init()`. Identifiers, ABS link, token hash, listening seconds, download history, `rel_path`, and `auto_search=0` survive.

Rollback after a real migration: extra columns are ignored by 0.13 code, but `news` / `FOLDER_SAFE` settings persist. Restore the pre-upgrade database backup to roll back cleanly. Do not migrate production until a separate deploy is authorized.

## 11. Test results

**Fork-specific and retargeted suite (this machine):** 144 passed, 2 skipped (`backend` + `extensions/tests`, including RD Inventory, technical retry, MCP isolation, metrics-key MCP deny, migration).

**Full `pytest` on Windows:** 836 passed, 6 skipped, 25 failed, 1 collection error.

Collection error: upstream `test_data_dir.py` calls `os.getuid()` at import (Linux-only).

Windows failures that are **not** merge regressions (path punctuation, `\` vs `/`, missing `ffmpeg`): bundle/libsplit/restructure/folders/trash/convert/ebook_upcoming. Linux CI is the authority.

Tests updated because behaviour is **intentionally** different from upstream:

- `test_ohne_usenet.py::test_hoerzeit_im_mcp_nur_eigenes_konto` — MCP hours stay personal even for admins.
- `test_gone_release.py::test_verworfener_treffer_von_hand_nochmals` — 24h client timeout is a technical failure; manual grab does not need `retry=True`.

`test_pause.py` failed here because earlier tests leave users in the shared SQLite file, so `/api/admin/overview` is unauthenticated. Isolation issue; Linux CI starts a clean job.

**Frontend:** `npm ci` ok. `oxlint` warnings only (upstream style). `tsc -b && vite build` **fails on Windows** because upstream ships both `WhatsNew.tsx` and `whatsnew.ts`. Linux Extension CI built successfully. Not patched, to avoid extra fork drift.

**Privacy scan:** `python scripts/privacy_scan.py` — ok (100 files). Also green in CI.

**Docker image:** Docker is not installed on this Windows host. Linux Extension CI built `audiobook-wizarrd:ci` with `WHISPER=0` and found `unar`, `lsar`, and `bsdtar`.

**Credential scan:** gitleaks green in Extension CI (`secrets` job).

**Linux Extension CI** on `sync/upstream-v0.17.2` (`fab7a8f`): [run 50403620548](https://github.com/RPMC-Marco/audiobook-wizarrd/actions/runs/50403620548) — frontend, backend, baseline, image, and secrets all passed.

## 12. Security and privacy findings

- Metrics-only keys cannot reach MCP or settings.
- Administrative MCP tools remain `admin: True` and request-scoped.
- RD Inventory still read-only against Real-Debrid account torrents.
- Plugin archive safety checks retained; native `bsdtar` is not a replacement for them.
- `auth.set_password` on a linked account still updates Audiobookshelf. Out of scope; do not use during this candidate.
- No secrets added. Privacy scan clean.

## 13. Known limitations

- Production, `dev`, and tags are untouched. Candidate is for review only.
- Windows cannot complete the frontend build or several filesystem tests because of upstream naming (`WhatsNew` / `whatsnew`, `:` and `?` in fixture paths, `os.getuid`).
- Stale German locale keys that upstream reworded remain as unused extras (harmless; i18n only requires missing keys).
- Native unpack and plugin extract coexist; double extraction is avoided only because the plugin deletes the archive after a successful extract.
- `news.migrate` will show upstream “what's new” from 0.15.35 on first login after deploy.

## 14. Before-and-after maintenance footprint

**Core files modified by the fork before sync** (vs ancestor `1b2def6`): Dockerfile, `auth.py`, `chapters.py`, `mcp.py`, `metrics.py`, `search.py`, `upgrade.py`, `SearchDialog.tsx`, locales, extension workflows.

**Core files still modified after sync** (vs upstream `dda1a3f`): Dockerfile, `auth.py`, `mcp.py`, `search.py`, `SearchDialog.tsx`, locales, extension workflows.

**Retired:** `chapters.py`, `metrics.py`, `upgrade.py` as fork patches.

**Retained custom implementations:** MCP extension, RD Inventory plugin, technical retry, `unar` beside `bsdtar`, caller-scoped MCP hours, `linked_account` on API tokens.

**New compatibility:** Dockerfile installs both extractors; CI installs `libarchive-tools`; `sync/**` workflow trigger; locale merge; tests retargeted to upstream APIs.

**Future small upstream contributions (do not open without approval):**

1. MCP `library_stats` hours always caller-scoped (admin aggregate already exists as metrics / our `listening_overview`).
2. Distinguish technical grab failures from verification rejects (upstream `retry=` covers only the latter).
3. `WhatsNew.tsx` vs `whatsnew.ts` case collision on Windows.
4. `test_data_dir.py` should skip when `os.getuid` is missing.

## 15. Proposed next extended release version

**ext-v0.2.0**, based on upstream **0.17.2**, MCP extension still **0.1.1**, RD Inventory plugin unchanged until a separate plugin deploy is authorized.

0.2.0 rather than 0.1.4: the application version jumps four minor upstream series (0.13 → 0.17) and the admin/search UI is new. Do not tag until this branch is reviewed.

## 16. Deployment and rollback recommendations

When a later deploy is authorized (not now):

1. Backup the production SQLite file (same class of backup as `pre-ext-v0.1.3-20261211T153334Z`).
2. Build/push the ext-v0.2.0 image from this branch after CI is green.
3. Migrate only by starting the new image against a copy first if possible; `db.init()` is additive.
4. Confirm API keys, ABS links, library paths, `AUDIBLE_REGION_EN=ca`, automation off, RD plugin env, and MCP tools.
5. Rollback: previous image `ext-v0.1.3@sha256:16800fc5a164bb888a560dfbbac8bd9ad21cb278cf8d7c15d3ea9de285f9c26e` **plus** restore the pre-migration database. Do not assume extra columns are enough to go back.

Do not migrate production, change Audiobookshelf, Prowlarr, or the live RD plugin as part of this candidate.

## 17. Genuine issues worth reporting upstream

Separate approval required before any upstream issue or PR.

1. `WhatsNew.tsx` and `whatsnew.ts` cannot coexist on a case-insensitive filesystem; Windows `tsc` fails.
2. `tests/test_data_dir.py` crashes collection on Windows (`os.getuid`).
3. Optional: MCP `library_stats` still returns all-user hours for administrators, which conflicts with the caller-scoped hours described in issue #5.

---

Integration branch is intended for GitHub Extension CI (`sync/**`) and independent review. `dev` stays at `812a26f` / ext-v0.1.3.
