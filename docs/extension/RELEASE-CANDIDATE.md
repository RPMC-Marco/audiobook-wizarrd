# Extension release candidate

Upstream **0.22.1**. Remaining extension **0.2.0**, mode **preview**. Extended release **ext-v0.3.1** (optional VPN module). Previous live tag **ext-v0.3.0**.

Tag `ext-v0.3.1` is published. Production uses digest `sha256:515e17541f6aa11c117cb6d716f46fdf66f77f2240b7adc24ff58acec44031e7`.

## Included

- Upstream 0.22.1 application, including native personal and administrator MCP tools.
- Remaining read-only tools: `list_series`, `catalogue_status`, and metadata/chapter previews.
- MCP `library_stats` hours stay on the signed-in linked account.
- `listening_overview` requires `scope=all`.
- Technical retry of grab failures that never reached audio verification.
- RD Inventory plugin with `unar` safety checks beside native `bsdtar`.

## Validation

Linux Extension CI on the candidate: pytest, frontend build, Docker image with `unar`/`lsar`/`bsdtar`, gitleaks, privacy scan. Windows results are not a substitute.

## Image plan

Tag `ext-v0.3.0` runs `.github/workflows/release-image.yml`. Published digest `sha256:fff97c90c15ec99bbf1a0cfae00f7f6fa28f452768526503dd6e37360f04651c`. No `latest` tag and no deploy step.

## Rollback shape

Keep `ext-v0.2.0` at `sha256:eaf79e2acf10ffa114d1d1e823d5ccd09028f53b12595de5e665ef94bb48984a` and the matching pre-upgrade SQLite backup. After a 0.22.1 migration, rollback is that image **and** the pre-upgrade database. Do not roll back the image alone.

`ABW_EXT=0` removes only the remaining custom tools. It is not a return to the previous image.
