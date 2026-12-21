# Extension release candidate

Upstream **0.22.1**. Remaining extension **0.2.0**, mode **preview**.

This is a local candidate on `sync/upstream-v0.22.1`. It is not tagged, not published, and not deployed. Production remains `ext-v0.2.0` on upstream 0.17.2.

## Included

- Upstream 0.22.1 application, including native personal and administrator MCP tools.
- Remaining read-only tools: `list_series`, `catalogue_status`, and metadata/chapter previews.
- MCP `library_stats` hours stay on the signed-in linked account.
- `listening_overview` requires `scope=all`.
- Technical retry of grab failures that never reached audio verification.
- RD Inventory plugin with `unar` safety checks beside native `bsdtar`.

## Validation still required before a tag

Linux Extension CI: pytest, frontend build, Docker image with `unar`/`lsar`/`bsdtar`, gitleaks, privacy scan. Windows results are not a substitute.

## Image plan

A later approved `ext-v*` tag would run `.github/workflows/release-image.yml`. No `latest` tag and no deploy step. Record the digest before any host is pointed at it.

## Rollback shape

Keep `ext-v0.2.0` at `sha256:eaf79e2acf10ffa114d1d1e823d5ccd09028f53b12595de5e665ef94bb48984a` and the matching pre-upgrade SQLite backup. After a 0.22.1 migration, rollback is that image **and** the pre-upgrade database. Do not roll back the image alone.

`ABW_EXT=0` removes only the remaining custom tools. It is not a return to the previous image.
