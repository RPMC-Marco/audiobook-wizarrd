# Changelog

## Unreleased

Extension 0.1.0 candidate on AudioBook Wizarrd 0.13.0. Not tagged and not published.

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
