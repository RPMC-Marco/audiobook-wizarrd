# ABW plugin extensions

Place optional acquisition plugins here. At runtime, set `ABW_PLUGINS_DIR` to this directory (production: bind-mount `/plugins`).

Each `*.py` module must expose `register(abw)` and call `abw.add_source(...)`.

## Real-Debrid Inventory (`rdinventory.py`)

- Enable: `ABW_RD_INVENTORY=1` (default off)
- Requires: `TORRENT_CLIENT=realdebrid` and `DEBRID_API_KEY`
- Optional: `ABW_RD_INVENTORY_CACHE_SEC` (default 30), `ABW_RD_INVENTORY_MAX` (default 2000), `ABW_RD_INVENTORY_PAGE_LIMIT` (default 100)