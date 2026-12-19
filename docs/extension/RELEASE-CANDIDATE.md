# Extension release

Upstream **0.17.2**. Extension **0.1.1**, mode **preview**.

Production is image tag `ext-v0.2.0` at `sha256:eaf79e2acf10ffa114d1d1e823d5ccd09028f53b12595de5e665ef94bb48984a`. Reviewed commit `d89ed65`. Rollback is `ext-v0.1.3` at `sha256:16800fc5a164bb888a560dfbbac8bd9ad21cb278cf8d7c15d3ea9de285f9c26e` together with the pre-upgrade SQLite backup. Do not roll back the image alone after migrations.

## 0.2.0

Synchronizes the fork with upstream 0.17.2 while keeping the MCP extension, RD Inventory plugin, and technical retry. The four accepted core fixes now use upstream implementations. MCP `library_stats` hours remain caller-scoped.

Tag `ext-v0.2.0` is published by `.github/workflows/release-image.yml`. The image tag is not `latest`, and speech-to-text is not included.

## Included

- Upstream 0.17.2 application, including Guided Search by source, native plugin acquisition, metrics-only API keys, and native archive extraction.
- Module 1: library, progress, sessions, stats, ratings, queue, and ownership.
- Module 2: taste, gaps, binge, stalled, what to start, catalogue coverage.
- Module 4: read-only metadata and chapter previews. See `KNOWN-LIMITATIONS.md`.
- Administrator MCP tools `list_users`, `user_listening`, and `listening_overview` (explicit target or `scope=all`).
- Technical retry of grab failures that never reached audio verification.
- RD Inventory plugin (unchanged source) with `unar` safety checks beside native `bsdtar`.

## Image plan

Pushing `ext-v0.2.0` runs `.github/workflows/release-image.yml`. The image name is the repository in lowercase, the tag is `ext-v0.2.0`, and speech-to-text is left off. There is no `latest` tag and no deploy step. Record the digest from that run before any host is pointed at it.

The upstream `v*` release workflow is not used for this tag.

## Not in this release

Persistent preferences, story-completion tracking, metadata application, rollback of metadata edits, unattended automation, and assisted matching.

## Rollback shape

Keep the previous image digest pinned. After this upgrade, rollback is the previous image **and** the pre-upgrade database. `ABW_EXT=0` is an emergency switch for the extension tools, not a return to the previous image.
