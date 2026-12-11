# Extension architecture

AudioBook Wizarrd remains one process and one MCP endpoint. Custom behaviour is the package `backend/extensions/abw_ext`, loaded from `backend/abw/mcp.py`. The official program keeps catalogue sync, acquisition, and its own tools.

`ABW_EXT=0`, or a missing package, leaves the upstream tools in place. The loader catches `ImportError` and continues.

Modules 1 and 2 only read. They do not change the database schema. Module 3 (stored preferences and story-completion verdicts) is not imported. Module 4 in this phase is preview only: it ranks metadata and chapters and does not call Audiobookshelf Quick Match, batch Quick Match, or any write route.

Personal listening queries use the linked account on the caller. They do not call `metrics.collect()` for a person's hours, and they do not call `foryou.suggestions`, which records wanted catalogue ids. Personal tools never read another account. Administrator-only tools (`list_users`, `user_listening`, `listening_overview`) can read another user or all users when that request names the target or sets `scope=all`. That scope is per request. There is no switched session and no write path.

The image copies the package to `/app/abw_ext`. No extra Python dependencies are required.

Upstream bug fixes for monitoring counts, personal week-hours, and chapter region live in their own commits so they can be offered upstream without the extension.
