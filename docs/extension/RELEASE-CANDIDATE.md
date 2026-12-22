# Extension release candidate

Upstream **0.23.1**. Remaining extension **0.2.0**, mode **preview**. Extended release **ext-v0.3.2** (optional VPN module). Previous live tag **ext-v0.3.1**.

Tag `ext-v0.3.2` is published. Production uses digest `sha256:35dce959858a9a08a251fc716dffb69e5e357b2a29d2e95c910d59bf146751e2`.

## Included

- Upstream 0.23.1 (UMASK, metadata.json / ABS match / omnibus-split switches, CD folder order).
- Remaining read-only tools: `list_series`, `catalogue_status`, and metadata/chapter previews.
- MCP `library_stats` hours stay on the signed-in linked account.
- `listening_overview` requires `scope=all`.
- Technical retry of grab failures that never reached audio verification.
- RD Inventory plugin with `unar` safety checks beside native `bsdtar`.
- Optional VPN module and generic `contrib/vpn-host` bridge.

## Validation

Linux Extension CI on the candidate: pytest, frontend build, Docker image with `unar`/`lsar`/`bsdtar`, gitleaks, privacy scan. Windows results are not a substitute.

## Image plan

Tag `ext-v0.3.2` runs `.github/workflows/release-image.yml`. No `latest` tag and no deploy step.

## Rollback shape

Keep `ext-v0.3.1` at `sha256:515e17541f6aa11c117cb6d716f46fdf66f77f2240b7adc24ff58acec44031e7` and the matching pre-upgrade SQLite backup. If this release adds schema, rollback is that image **and** the pre-upgrade database. Do not roll back the image alone.

`ABW_EXT=0` removes only the remaining custom tools. It is not a return to the previous image.
