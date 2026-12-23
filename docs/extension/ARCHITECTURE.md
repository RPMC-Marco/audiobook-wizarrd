# Extension architecture

AudioBook Wizarrd remains one process and one MCP endpoint. Upstream 0.36.0 provides the personal listening tools and the administrator reads. The remaining custom package is `backend/extensions/abw_ext`: paged `list_series`, `catalogue_status`, and metadata/chapter previews. The same tools can also register through `plugins.add_mcp_tool` from `plugins/abw_preview.py`.

`ABW_EXT=0`, or a missing package, leaves the upstream tools in place. The loader catches `ImportError` and continues.

The remaining tools only read. They do not change the database schema. Module 3 (stored preferences and story-completion verdicts) is not imported. Module 4 is preview only: it ranks metadata and chapters and does not call Audiobookshelf Quick Match, batch Quick Match, or any write route.

MCP `library_stats` hours stay on the authenticated linked account. Administrators use `listening_overview` with `scope=all`. Personal tools never read another account. `user_listening` requires an explicit user. There is no switched session and no write path.

The image still copies the remaining package to `/app/abw_ext` and still installs `unar` for RD Inventory archive member checks and selective extract. Native `bsdtar` unpacks whole arrived archives and is not a substitute for those plugin safeguards. A stock upstream image is not yet sufficient.

The optional VPN UI lives in `backend/extensions/abw_vpn` (copied to `/app/abw_vpn`). `ABW_VPN=1` plus a host controller socket or URL registers `/api/vpn/*` for administrators. Core changes are the loader in `api.py`, the Docker copy, and small navigation hooks. Generic host bridge source is `contrib/vpn-host`. See [VPN.md](VPN.md).
