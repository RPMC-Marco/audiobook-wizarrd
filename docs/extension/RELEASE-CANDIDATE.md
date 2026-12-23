# Extension release candidate

Upstream **0.36.0**. Remaining extension **0.2.0**, mode **preview**. Extended release **ext-v0.3.4**. Previous live tag **ext-v0.3.3**.

Tag `ext-v0.3.4` is the current candidate. Image `sha256:91fc74fed2df30a4f1a1c6d7edeb71f69e6095b42f01ded9852872cbc787e2a3`. Rollback image is `ext-v0.3.3` at `sha256:873a22b89b1e3ef6d7ecc152666c7d11c78a6617af3eafa0d05f330cd8d09308`.

## Included

- Upstream 0.36.0 (playlists, narrator per volume, edition choice, Listen page, ebook matching, Discover follows own listening). Omnibus volume sort uses the upstream 0.29.1 implementation.
- Remaining read-only tools: `list_series`, `catalogue_status`, and metadata/chapter previews.
- MCP `library_stats` hours stay on the signed-in linked account.
- `listening_overview` requires `scope=all`.
- Technical retry of grab failures that never reached audio verification.
- RD Inventory plugin with `unar` safety checks beside native `bsdtar`. Collection split no longer permanently locks skipped volumes.
- Optional VPN module and generic `contrib/vpn-host` bridge.

## Validation

Linux Extension CI on the candidate: pytest, frontend build, Docker image with `unar`/`lsar`/`bsdtar`, gitleaks, privacy scan. Windows results are not a substitute.

## Image plan

Tag `ext-v0.3.4` runs `.github/workflows/release-image.yml`. No `latest` tag and no deploy step.

## Rollback shape

Keep `ext-v0.3.3` at `sha256:873a22b89b1e3ef6d7ecc152666c7d11c78a6617af3eafa0d05f330cd8d09308` and a matching pre-upgrade SQLite backup. 0.36.0 adds playlist, narrator-rating, and related tables. Restore the matching pre-migration database with the previous image. Do not roll back the image alone if later listening progress must be kept.

Live instance must keep `auto_search=0`, `rss_mode=off`, `auto_libsplit=0`, and set `auto_abs_lists=0` so new playlist mirroring does not rewrite Audiobookshelf playlists.

`ABW_EXT=0` removes only the remaining custom tools. It is not a return to the previous image.
