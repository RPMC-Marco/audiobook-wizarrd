# Extension release candidate

Upstream **0.39.8**. Remaining extension **0.2.0**, mode **preview**. Extended release **ext-v0.3.8**. Previous live tag **ext-v0.3.7**.

Tag `ext-v0.3.8` is live. Image digest is `sha256:1797fa0ce28de00e24fcb24beb775a5a440f059a239d65f0e1ea32c09ed942b7`. Rollback image is `ext-v0.3.7` at `sha256:50cbae7fcfa7cb972c37368e128dd0c31fcb865d698b30ff7d214205e5b8f223`.

## Included

- Upstream 0.39.8 (series removal through library trash, interrupted conversion cleanup/retry, native #61 split flatten order, omnibus To Read, Discover other-edition ownership, setup-wizard trash questions).
- Native #57 (v0.37.1) and #61 (v0.39.4) as-is.
- Remaining read-only tools via `register_tool` / `plugins.add_mcp_tool`.
- MCP `library_stats` hours stay on the signed-in linked account.
- `listening_overview` requires `scope=all`.
- Core search uses upstream failed/rejected blocking. Manual retry is `retry=true`. Native conversion recovery is unrelated to the shelved acquisition technical-retry patch.
- RD Inventory plugin with `unar` safety checks beside native `bsdtar`.
- Optional VPN module (country/city/server) and generic `contrib/vpn-host` bridge.

## Validation

Linux Extension CI: pytest, frontend build, Docker image with `unar`/`lsar`/`bsdtar`, gitleaks, privacy scan. Windows results are not a substitute.

## Image plan

Tag `ext-v0.3.8` runs `.github/workflows/release-image.yml`. No `latest` tag and no deploy step.

## Rollback shape

Keep `ext-v0.3.7` at `sha256:50cbae7fcfa7cb972c37368e128dd0c31fcb865d698b30ff7d214205e5b8f223` and a matching pre-upgrade SQLite backup. Restore the matching database with the previous image if later listening progress must be kept.

Live instance must keep `auto_search=0`, `rss_mode=off`, `auto_libsplit=0`, `auto_abs_lists=0`, and `auto_library_trash_purge=0`.

`ABW_EXT=0` removes only the remaining custom tools. It is not a return to the previous image.
