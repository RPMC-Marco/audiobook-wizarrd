# MCP tools

All extension tools are read-only. Descriptions below match the registered schemas. Limits are enforced in the handlers.

## Module 1

| Tool | Purpose |
|---|---|
| `server_info` | Extension version, role, whether an account is linked, configured library ids |
| `search_library` | Title, author, series, or narrator. At most 30 |
| `get_item` | One visible book and this user's progress |
| `series_detail` | Editions, states, missing and upcoming counts |
| `list_series` | Paged series list, optional query |
| `my_progress` | `finished`, `in_progress`, or `all` for this user |
| `my_sessions` | Sessions for the linked account. `linked: false` when there is no link |
| `my_stats` | Hours over 7, 30, and 365 days, and all time, for that account |
| `reading_queue` | Queue entries and the next book. Does not delete finished rows |
| `my_ratings` | Stars and finished books still unrated |
| `check_owned` | Up to 20 titles. Exact book title, or a likely series-name match |

Collections and playlists are not registered.

## Module 2

Labels are probabilistic. Nothing is written back to progress.

| Tool | Default | Purpose |
|---|---|---|
| `taste` | `top_n` 15 | Authors, narrators, and series from finished books. `include_catalogue` adds shop genres and tags |
| `series_gaps` | | Started series with a released gap. An empty shelf ranks first |
| `binge_ready` | `binge_unheard` 4 | Started series with that many owned unfinished books. Notes a book already at 90 percent |
| `stalled_report` | 60 days, 5 percent | Barely started, paused (including 90–99 percent), or waiting on a release |
| `start_next` | | Unstarted owned series by an author already in taste |
| `catalogue_status` | | `unmatched`, `caught_up`, `gap`, or `upcoming`. Never a story-finished flag |

## Module 4

`mode` is `preview` and `apply` is false. Future modes `confirm` and `auto` are named and not implemented.

| Tool | Purpose |
|---|---|
| `maintain_queue` | Missing identifier, runtime disagreement, missing chapters, recent add |
| `maintain_report` | Those rows grouped, without a shop search |
| `series_audit` | Numbering holes, fractional and omnibus sequences, narrator disagreement |
| `maintain_preview` | Ranked candidates. Canada is preferred. A different Canadian recording is not proposed. The original identifier is kept on the proposal |
| `chapter_preview` | Region `ca` only. Rejects a duration mismatch. Keeps timestamps when they already align and only titles would change |

Duration within a few percent is not, by itself, treated as the same recording. Title, author, narrator, language, abridgement, series, and sequence are compared. Publisher is reported when it differs.

## Upstream tools

The nine read-only upstream names stay available. Write tools stay hidden unless their existing switches are on. Those switches are unrelated to this package.
