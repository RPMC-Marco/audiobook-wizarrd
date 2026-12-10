# Extension 0.1.0 release candidate

Upstream version remains **0.13.0**. Extension version is **0.1.0**, operating mode **preview**.

This candidate is for review. It is not tagged, not pushed to a registry, and not a production deployment.

## What this release is

- The nine original read-only MCP tools.
- Library, progress, session, rating, queue, and ownership tools.
- Probabilistic listening reports: taste, gaps, binge, stalled, what to start, catalogue coverage.
- Metadata and chapter previews. `apply` is always false. There is no apply tool.

## What is intentionally later

Persistent preferences, story-completion tracking, metadata application, rollback of metadata changes, unattended automation, and assisted matching are later milestones. They are not part of 0.1.0.

## Known limitations

- Collections, playlists, and Audiobookshelf author records are not exposed.
- Progress lists return at most 100 books. Series and queue tools have their own caps, documented in `MCP-TOOLS.json`.
- Taste ranks finished books. It does not use another product's score weights. Genres and tags are included only when `include_catalogue` is true.
- Listening hours are summed session seconds after the existing plausibility cap. They will not match a client that sums raw player time.
- Catalogue status describes the shop listing. It does not say the story is finished.
- A chapter or metadata preview stays a review when duration, narrator, title, or edition disagree. A different shop listing is not proposed as a replacement unless the recording is treated as equivalent, and nothing is written.
- `ABW_EXT=0` restores the original tool list. It does not disable the core fixes for missing-book counts, personal listening hours, or chapter region.
- The separate upstream fix branches do not yet include the API-key link lookup. That lookup is on the integration branch.

## Rollback

Do not point a production compose file at this candidate. The running production image stays the pinned 0.13.0 digest. Removing a test container does not change that image. A later rollout, if approved, is a compose pin change and is reversed by pinning the previous digest again.
