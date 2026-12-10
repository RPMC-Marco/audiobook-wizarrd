# Extension release

Upstream **0.13.0**. Extension **0.1.0**, mode **preview**.

Production is image tag `ext-v0.1.1` at digest `sha256:19bd39d52696ea07ffe1de4663abe285361ad49f53e209ce3e28cad12865ebee`. That digest is the tested `ext-v0.1.1-rc1` image, promoted without a rebuild. It is commit `e26cbca`. The changelog commit that records this release is documentation after that image was built. Rollback is `ext-v0.1.0` at `sha256:1247d92ff4a6ca77636d1fdb8ccceeeb5ba6bef6ade0e1de766283b32c0eb5ad`.

`ext-v0.1.1` adds one correction to 0.1.0: scheduled search and the quality upgrade accept any configured source with its download client. A client without a search source does not count. Automatic search, automatic import, automatic cleanup, and quality upgrade stay off until they are turned on deliberately.

## 0.1.0 candidate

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
