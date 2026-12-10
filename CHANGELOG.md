# Changelog

## [0.1.0] - 2026-12-10

Extension 0.1.0 on AudioBook Wizarrd 0.13.0. Tag `ext-v0.1.0`. Image `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.1.0`. No `latest` tag. Speech-to-text is not included.

## Unreleased

Week totals use the same day boundary as upstream: the session day seven days ago through today. Another client that applies a rolling cutoff can drop that oldest day.

Read-only extension on AudioBook Wizarrd 0.13.0.

- API keys now carry the linked listening account, so personal stats and sessions follow that account instead of looking unlinked

- Optional MCP loader (`ABW_EXT=0` disables it) and Docker packaging for `abw_ext`
- Library, progress, session, rating, queue, and ownership tools
- Probabilistic listening reports: taste, gaps, binge, stalled, start-next, catalogue coverage
- Metadata and chapter previews. No writes, no Quick Match, Canadian chapter region `ca`
- Metrics: a null monitor flag follows the library page; explicit off stays off
- Metrics: MCP week hours are the linked account. The aggregate endpoint is unchanged
- Chapter fetch uses the configured shop region

No production deployment is part of this change.
