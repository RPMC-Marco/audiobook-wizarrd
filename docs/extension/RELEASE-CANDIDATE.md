# Extension release candidate

Upstream **0.38.0**. Remaining extension **0.2.0**, mode **preview**. Extended release **ext-v0.3.7**. Previous live tag **ext-v0.3.6**.

Tag `ext-v0.3.7` is the current candidate. Image `sha256:50cbae7fcfa7cb972c37368e128dd0c31fcb865d698b30ff7d214205e5b8f223`. Rollback image is `ext-v0.3.6` at `sha256:36dbfa9afb56155c1a3682bfb6d4d3125751bc839767a3cd75b88158c894b330`.

## Included

- Upstream 0.38.0 (library-trash settings defaulting purge off, native subtitle packs from 0.37.1, Audible charts and awards, alternate narration replacement, per-series ABS refresh, wrong-volume numbering correction).
- Native subtitle-pack implementation from v0.37.1 (our #57). Do not replay that PR.
- Remaining read-only tools: `list_series`, `catalogue_status`, and metadata/chapter previews, loaded through `register_tool` / `plugins.add_mcp_tool`.
- MCP `library_stats` hours stay on the signed-in linked account.
- `listening_overview` requires `scope=all`.
- Core search uses upstream failed/rejected blocking. Manual retry is `retry=true` / **Trotzdem herunterladen**. See [TECHNICAL-RETRY.md](TECHNICAL-RETRY.md).
- RD Inventory plugin with `unar` safety checks beside native `bsdtar`. Collection split no longer permanently locks skipped volumes.
- Optional VPN module (country/city/server) and generic `contrib/vpn-host` bridge.
- Pending upstream PR #61 (split flatten order) is **not** in this candidate.

## Validation

Linux Extension CI on the candidate: pytest, frontend build, Docker image with `unar`/`lsar`/`bsdtar`, gitleaks, privacy scan. Windows results are not a substitute.

## Image plan

Tag `ext-v0.3.7` runs `.github/workflows/release-image.yml`. No `latest` tag and no deploy step.

## Rollback shape

Keep `ext-v0.3.6` at `sha256:36dbfa9afb56155c1a3682bfb6d4d3125751bc839767a3cd75b88158c894b330` and a matching pre-upgrade SQLite backup. 0.38.0 adds `book.publisher`, `download.edition`, and library-trash settings. Restore the matching database with the previous image if later listening progress must be kept. Do not roll back the image alone.

Live instance must keep `auto_search=0`, `rss_mode=off`, `auto_libsplit=0`, `auto_abs_lists=0`, and `auto_library_trash_purge=0`.

`ABW_EXT=0` removes only the remaining custom tools. It is not a return to the previous image.
