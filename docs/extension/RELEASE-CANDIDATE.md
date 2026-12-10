# Extension 0.1.0 release candidate

Upstream **0.13.0**. Extension **0.1.0**, mode **preview**.

Tag `ext-v0.1.0` is published. The image tag is not `latest`, and speech-to-text is not included. A production host change is a separate decision from this document.

## Included

- Module 1: library, progress, sessions, stats, ratings, queue, and ownership.
- Module 2: taste, gaps, binge, stalled, what to start, catalogue coverage.
- Module 4: read-only metadata and chapter previews. See `KNOWN-LIMITATIONS.md`.
- Core fixes: null monitoring follows the library page, MCP listening hours follow the linked account, chapter fetch uses the configured shop region, and API keys resolve that linked account.
- Existing upstream AudioBook Wizarrd behaviour, including the original nine read-only MCP tools.

## Image plan

Pushing `ext-v0.1.0` runs `.github/workflows/release-image.yml`. The image name is the repository in lowercase, the tag is `ext-v0.1.0`, and speech-to-text is left off. There is no `latest` tag and no deploy step. Record the digest from that run before any host is pointed at it.

The upstream `v*` release workflow is not used for this tag.

## Not in this release

Persistent preferences, story-completion tracking, metadata application, rollback of metadata edits, unattended automation, and assisted matching.

## Rollback shape

Keep the previous image digest pinned. A host change is one image line and a recreate of that container. Do not delete the data directory. `ABW_EXT=0` is an emergency switch for the extension tools, not a return to the previous image. The previous image is the rollback.
