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

## Administrator reads (extension 0.1.1)

These tools are registered with `admin: True`. Core `allowed()` hides them from `tools/list` and rejects `tools/call` for non-administrators. Handlers also refuse a non-admin caller. Personal tools are unchanged.

Each call is self-contained. Naming another user, or asking for all users, does not change later `my_progress`, `taste`, or `start_next` results. The server cannot stop a client from reusing text already in the conversation; it only guarantees that the next personal tool call still uses the authenticated account.

Do not send passwords, tokens, or mail. Unknown or ambiguous names fail. Omitting `user` / `user_id` does not mean “everyone”. Omitting `scope` does not mean `all`.

| Tool | Purpose |
|---|---|
| `list_users` | Account id, name, role, linked Audiobookshelf name. Optional `query` |
| `user_listening` | One named user. `user` or `user_id` required. Progress is paged (`total`, `truncated`). Reuses personal stats, ratings, queue, taste, and gap logic for that subject only |
| `listening_overview` | All users. `scope=all` required. Popular books and series, current listeners, missing released volumes that affect started series. Not an input to personal recommendations |

Example questions: “What has zz-bea listened to recently?”, “Which missing books should I prioritize for zz-bea?”, “Which series are most popular among all users?”, then “What should I listen to next?” still means the authenticated account.

## Upstream tools

The nine read-only upstream names stay available. Write tools stay hidden unless their existing switches are on. Those switches are unrelated to this package.
