# Known limitations for the remaining extension

Upstream version is 0.36.0. The remaining extension version is 0.2.0 and its mode is preview.

## Listening hours

Week, month, and year totals sum stored session seconds for the linked account. The week uses the upstream boundary: session days from seven days ago through today. That is eight dates, not a rolling 168 hours.

MCP `library_stats` stays on the signed-in linked account. Administrators use `listening_overview` with `scope=all`.

## Module 4 is a preview

Metadata and chapter tools never write. `apply` is false. A shop listing is not proposed as a replacement unless it is treated as the same recording, and even then nothing is changed. Duration, narrator, title, or edition disagreements stay review or reject. A stored duration that disagrees with the shop runtime can reject chapters for an identifier that is already correct.

## Other limits

- Native playlists can be mirrored into Audiobookshelf when `auto_abs_lists` is on (default on a missing key). This instance keeps that switch off so existing ABS playlists are not rewritten.
- MCP still has no tools for media-server collections or author records.
- Native `my_progress` pages results. Native `user_listening` pages progress.
- MCP `initialize` instructions stay the upstream string. Conversation history can still influence a model even when the next personal tool call is correctly scoped.
- Taste omits genres and tags unless `include_catalogue` is set.
- Catalogue status is shop coverage, not a statement that a story is finished.
- `ABW_EXT=0` removes only the remaining extension tools. Native listening tools stay.
- Optional VPN UI (`ABW_VPN=1`) lists only endpoints the host controller reports for the preferred location. A reconnect does not promise a new public IP. Gluetun’s built-in server list for some providers can be stale; the controller may pin a resolved endpoint instead of offering every city.
- RD Inventory may reuse a previously split collection torrent for a volume that was skipped. A volume that already imported or was content-rejected from that torrent stays blocked. Native scoring still applies.
- Core search no longer treats a technical transfer failure as a special retryable hit. Use upstream **Trotzdem herunterladen** (`retry=true`). The old patch is in Git at `ext-v0.3.4`; see [TECHNICAL-RETRY.md](TECHNICAL-RETRY.md).
- RD Inventory still lists RAR members with `lsar` and extracts selected audio with `unar`. Native `bsdtar` unpacks whole archives after a client download arrives; it does not inspect members, skip unsafe types, or extract only matched files. Dropping `unar` would lose those plugin checks.

Persistent preferences, verified story completion, metadata application, unattended maintenance, and assisted matching are later milestones.
