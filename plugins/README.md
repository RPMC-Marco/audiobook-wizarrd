# ABW plugin extensions

Place optional acquisition plugins here. At runtime, set `ABW_PLUGINS_DIR` to this directory (production: bind-mount `/plugins`).

Each `*.py` module must expose `register(abw)`. Acquisition plugins call `abw.add_source(...)`. Read-only MCP plugins call `abw.add_mcp_tool(...)`.

## Remaining preview tools (`abw_preview.py`)

Optional. Registers `list_series`, `catalogue_status`, and the metadata/chapter preview tools when they are not already loaded from the image package `abw_ext`. `ABW_EXT=0` disables this plugin.

## Real-Debrid Inventory (`rdinventory.py`)

- Enable: `ABW_RD_INVENTORY=1` (default off)
- Requires: `TORRENT_CLIENT=realdebrid` and `DEBRID_API_KEY`
- Optional: `ABW_RD_INVENTORY_CACHE_SEC` (default 30), `ABW_RD_INVENTORY_MAX` (default 2000), `ABW_RD_INVENTORY_PAGE_LIMIT` (default 100)
- Duplicate adopt: an in-flight download locks the torrent for every book. A finished single-volume import stays locked. After a collection `split`, a volume with no child row (skipped) may adopt the same torrent; a child that was imported or content-rejected may not. Technical grab failures without audio checks stay retryable by hand. Search listing uses the same rule (`mark_hit`).