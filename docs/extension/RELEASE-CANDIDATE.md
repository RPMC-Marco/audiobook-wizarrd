# Extension release candidate

Upstream **0.23.1**. Remaining extension **0.2.0**, mode **preview**. Extended release **ext-v0.3.3** (RD Inventory collection reuse). Previous live tag **ext-v0.3.2**.

Tag `ext-v0.3.3` is the current candidate. Rollback image is `ext-v0.3.2` at `sha256:35dce959858a9a08a251fc716dffb69e5e357b2a29d2e95c910d59bf146751e2`.

## Included

- Upstream 0.23.1 (UMASK, metadata.json / ABS match / omnibus-split switches, CD folder order).
- Remaining read-only tools: `list_series`, `catalogue_status`, and metadata/chapter previews.
- MCP `library_stats` hours stay on the signed-in linked account.
- `listening_overview` requires `scope=all`.
- Technical retry of grab failures that never reached audio verification.
- RD Inventory plugin with `unar` safety checks beside native `bsdtar`. Collection split no longer permanently locks skipped volumes.
- Optional VPN module and generic `contrib/vpn-host` bridge.

## Validation

Linux Extension CI on the candidate: pytest, frontend build, Docker image with `unar`/`lsar`/`bsdtar`, gitleaks, privacy scan. Windows results are not a substitute.

## Image plan

Tag `ext-v0.3.3` runs `.github/workflows/release-image.yml`. No `latest` tag and no deploy step.

## Rollback shape

Keep `ext-v0.3.2` at `sha256:35dce959858a9a08a251fc716dffb69e5e357b2a29d2e95c910d59bf146751e2` and a matching pre-upgrade SQLite backup. This release has no schema change; keep the DB copy anyway. Do not roll back the image alone if later listening progress must be kept.

`ABW_EXT=0` removes only the remaining custom tools. It is not a return to the previous image.
