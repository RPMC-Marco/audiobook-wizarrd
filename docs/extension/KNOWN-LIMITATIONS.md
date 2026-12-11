# Known limitations for extension 0.1.1

Upstream version remains 0.13.0. The extension version is 0.1.1 and its mode is preview.

## Listening hours

Week, month, and year totals sum stored session seconds for the linked account. The week uses the upstream boundary: session days from seven days ago through today. That is eight dates, not a rolling 168 hours.

A client that keeps a day only when its UTC midnight falls inside the last 168 hours can omit the oldest of those dates. The daily seconds themselves can still match. All-time totals can also differ when another client sums raw player time and this application stores the capped session length.

## Module 4 is a preview

Metadata and chapter tools never write. `apply` is false. A shop listing is not proposed as a replacement unless it is treated as the same recording, and even then nothing is changed. Duration, narrator, title, or edition disagreements stay review or reject. A stored duration that disagrees with the shop runtime can reject chapters for an identifier that is already correct.

## Other limits

- Collections, playlists, and author records from the media server are not tools.
- Personal progress lists still return at most 100 books. `user_listening` pages progress (default 200, max 500) and sets `truncated` when more remain.
- MCP `initialize` instructions stay the upstream string. Admin isolation is in tool descriptions, response `isolation` fields, and this documentation. Conversation history can still influence a model even when the next personal tool call is correctly scoped.
- Taste omits genres and tags unless `include_catalogue` is set.
- Catalogue status is shop coverage, not a statement that a story is finished.
- `ABW_EXT=0` removes the extension tools. The core fixes for missing counts, personal hours, chapter region, and the API-key link stay.
- The separate upstream branches do not yet all contain the API-key link lookup.

Persistent preferences, verified story completion, metadata application, unattended maintenance, and assisted matching are later milestones.
