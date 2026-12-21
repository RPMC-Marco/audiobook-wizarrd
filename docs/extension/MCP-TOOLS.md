# MCP tools

Upstream 0.22.1 provides the original catalogue tools plus personal listening tools and administrator reads. Remaining extension tools are read-only.

## Native personal and administrator tools

Personal tools always use the authenticated account: `server_info`, `search_library`, `get_item`, `series_detail`, `my_progress`, `my_sessions`, `my_stats`, `reading_queue`, `my_ratings`, `check_owned`, `taste`, `series_gaps`, `binge_ready`, `stalled_report`, `start_next`.

Administrator tools stay hidden from members: `list_users`, `user_listening` (explicit `user` or `user_id`), `listening_overview` (`scope=all` required), `open_reports`.

MCP `library_stats` hours stay on the signed-in linked account, including for administrators.

## Remaining extension tools

| Tool | Purpose |
|---|---|
| `list_series` | Paged series list, optional query |
| `catalogue_status` | `unmatched`, `caught_up`, `gap`, or `upcoming`. Never a story-finished flag |
| `maintain_queue` | Missing identifier, runtime disagreement, missing chapters, recent add |
| `maintain_report` | Those rows grouped, without a shop search |
| `series_audit` | Numbering holes, fractional and omnibus sequences, narrator disagreement |
| `maintain_preview` | Ranked candidates. Canada is preferred. A different Canadian recording is not proposed |
| `chapter_preview` | Region `ca` only. Rejects a duration mismatch. Preview only |

`ABW_EXT=0` removes only these remaining tools.
