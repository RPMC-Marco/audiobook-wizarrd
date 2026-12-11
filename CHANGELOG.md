# Changelog

## [0.1.2] - 2026-12-11

Extended image `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.1.2` at `sha256:594087cbf9977b3bd81f7563c2bf554cc21b4396150de84a165b4c00eda34c48`. Adds Debian `unar`/`lsar` for RAR extraction. A technically failed acquisition (`state=failed`, no audiobook checks) can be retried by hand; verification failures and explicit rejections stay blocked. Rollback remains `ext-v0.1.1` at `sha256:19bd39d52696ea07ffe1de4663abe285361ad49f53e209ce3e28cad12865ebee`. No `latest` tag. Speech-to-text is not included.

## [0.1.1] - 2026-12-10

Production image `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.1.1` at `sha256:19bd39d52696ea07ffe1de4663abe285361ad49f53e209ce3e28cad12865ebee`, promoted from `ext-v0.1.1-rc1` without a rebuild. Rollback remains `ext-v0.1.0` at `sha256:1247d92ff4a6ca77636d1fdb8ccceeeb5ba6bef6ade0e1de766283b32c0eb5ad`. Extension 0.1.0 is unchanged. No `latest` tag. Speech-to-text is not included.

- Scheduled search and the quality upgrade run when a search source and its download client are both configured. A download client on its own does not count, and Usenet is not required.

## [0.1.0] - 2026-12-10

Extension 0.1.0 on AudioBook Wizarrd 0.13.0. Tag `ext-v0.1.0`. Image `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.1.0`. No `latest` tag. Speech-to-text is not included.

## Unreleased

Extension 0.1.1: administrator-only MCP tools `list_users`, `user_listening`, and `listening_overview`. Explicit target or `scope=all` per request. Personal tools unchanged. Not deployed.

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
