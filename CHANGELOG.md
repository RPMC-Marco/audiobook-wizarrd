# Changelog

## [0.3.8] - 2026-12-30

Extended image `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.3.8` at `sha256:1797fa0ce28de00e24fcb24beb775a5a440f059a239d65f0e1ea32c09ed942b7`. AudioBook Wizarrd **0.39.8** with remaining extension **0.2.0** and optional VPN module. Rollback is `ext-v0.3.7` at `sha256:50cbae7fcfa7cb972c37368e128dd0c31fcb865d698b30ff7d214205e5b8f223` **plus** a matching pre-upgrade database. No `latest` tag. Speech-to-text is not included.

- Upstream 0.38.0 → 0.39.8 (series removal via library trash, interrupted M4B conversion recovery, native #61 split order)
- Native #57 and #61 used as-is; no replay
- No remaining core patch was retired: native still has no equivalent for caller-scoped MCP hours, required aggregate `scope=all`, linked API-key identity, remaining preview tools, RD Inventory, optional VPN, or `unar`
- Custom image still required (`abw_ext`, `abw_vpn`, `unar`)

## [0.3.7] - 2026-12-28

Extended image `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.3.7` at `sha256:50cbae7fcfa7cb972c37368e128dd0c31fcb865d698b30ff7d214205e5b8f223`. AudioBook Wizarrd **0.38.0** with remaining extension **0.2.0** and optional VPN module. Rollback is `ext-v0.3.6` at `sha256:36dbfa9afb56155c1a3682bfb6d4d3125751bc839767a3cd75b88158c894b330` **plus** a matching pre-upgrade database. No `latest` tag. Speech-to-text is not included.

- Upstream 0.36.0 → 0.38.0 (library-trash settings, native subtitle packs from 0.37.1 / #57, Audible charts, alternate narration replacement)
- Native subtitle-pack recognition is used as-is; PR #61 (split flatten order) is not included while it remains pending upstream
- MCP privacy, linked-token identity, remaining preview tools, RD Inventory, optional VPN location selection, and `unar` remain
- Custom image still required (`abw_ext`, `abw_vpn`, `unar`)

## [0.3.6] - 2026-12-25

Extended image `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.3.6` at `sha256:36dbfa9afb56155c1a3682bfb6d4d3125751bc839767a3cd75b88158c894b330`. AudioBook Wizarrd **0.36.0** with remaining extension **0.2.0** and optional VPN module. Rollback is `ext-v0.3.5` at `sha256:db1a7c1977be039a2f11b42474d608199a82a092ce523fb8fb14154388eac182` **plus** a matching pre-upgrade database. No `latest` tag. Speech-to-text is not included.

- Optional VPN page: administrators can choose country, city, and automatic or a specific server from the provider catalog
- Preferred and connected locations stay separate; default remains Canada / Toronto / automatic
- Kill switch, on/off/reconnect, and administrator-only `/api/vpn/*` are unchanged
- MCP privacy, RD Inventory, and `unar` remain

## [0.3.5] - 2026-12-23

Extended image `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.3.5` at `sha256:db1a7c1977be039a2f11b42474d608199a82a092ce523fb8fb14154388eac182`. AudioBook Wizarrd **0.36.0** with remaining extension **0.2.0** and optional VPN module. Rollback is `ext-v0.3.4` at `sha256:91fc74fed2df30a4f1a1c6d7edeb71f69e6095b42f01ded9852872cbc787e2a3` **plus** a matching pre-upgrade database. No `latest` tag. Speech-to-text is not included.

- Shelved the fork technical-retry patch; core search uses upstream failed/rejected blocking and «Trotzdem herunterladen»
- MCP caller-scoped hours, linked-token identity, remaining preview tools, RD Inventory, optional VPN, and `unar` remain
- Custom image still required (`abw_ext`, `abw_vpn`, `unar`)

## [0.3.4] - 2026-12-23

Extended image `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.3.4` at `sha256:91fc74fed2df30a4f1a1c6d7edeb71f69e6095b42f01ded9852872cbc787e2a3`. AudioBook Wizarrd **0.36.0** with remaining extension **0.2.0** and optional VPN module. Rollback is `ext-v0.3.3` at `sha256:873a22b89b1e3ef6d7ecc152666c7d11c78a6617af3eafa0d05f330cd8d09308` **plus** the matching pre-upgrade database. No `latest` tag. Speech-to-text is not included.

- Upstream 0.23.1 → 0.36.0, using the upstream omnibus volume sort from 0.29.1
- New native playlists, narrator-per-volume, edition choice, Listen page, and ebook matching
- MCP privacy, linked-token identity, technical retry, RD Inventory, remaining preview tools, optional VPN, and `unar` remain
- Custom image still required; a stock upstream image still lacks those pieces

## [0.3.3] - 2026-12-22

Extended image `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.3.3` at `sha256:873a22b89b1e3ef6d7ecc152666c7d11c78a6617af3eafa0d05f330cd8d09308`. AudioBook Wizarrd **0.23.1** with remaining extension **0.2.0** and optional VPN module. Rollback is `ext-v0.3.2` at `sha256:35dce959858a9a08a251fc716dffb69e5e357b2a29d2e95c910d59bf146751e2`. No `latest` tag. Speech-to-text is not included.

- RD Inventory: after a collection split, a skipped missing volume may adopt the same torrent; in-flight downloads, successful single-volume imports, and content-rejected children stay blocked
- Search listing uses the same adopt rule, with a visible reason when a hit cannot be started
- Technical grab failures without audio checks stay retryable by hand
- Historical download rows and Real-Debrid records are not deleted

## [0.3.2] - 2026-12-21

Extended image `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.3.2` at `sha256:35dce959858a9a08a251fc716dffb69e5e357b2a29d2e95c910d59bf146751e2`. AudioBook Wizarrd **0.23.1** with remaining extension **0.2.0** and optional VPN module. Rollback is `ext-v0.3.1` at `sha256:515e17541f6aa11c117cb6d716f46fdf66f77f2240b7adc24ff58acec44031e7`. No `latest` tag. Speech-to-text is not included.

- Upstream 0.22.1 → 0.23.1: `UMASK`, switches for metadata.json / ABS match / omnibus splitting, CD-folder order on import
- Optional VPN module kept; generic host bridge in `contrib/vpn-host` (site credentials and NAS paths stay private)
- MCP privacy, linked-token identity, technical retry, RD Inventory, and `unar` remain

## [0.3.1] - 2026-12-21

Extended image `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.3.1` at `sha256:515e17541f6aa11c117cb6d716f46fdf66f77f2240b7adc24ff58acec44031e7`. AudioBook Wizarrd **0.22.1** with remaining extension **0.2.0** and optional VPN module **0.3.1**. Rollback is `ext-v0.3.0` at `sha256:fff97c90c15ec99bbf1a0cfae00f7f6fa28f452768526503dd6e37360f04651c`. No `latest` tag. Speech-to-text is not included. This image does not add database migrations.

- Optional administrator VPN page and overview card (`ABW_VPN=1`), hidden when the module is off
- Talks only to a host Gluetun controller over a token-authenticated socket or URL; VPN passwords never enter ABW
- On, off, reconnect, refresh, and server choice within the controller’s verified preferred location
- Members cannot call `/api/vpn/*`

## [0.3.0] - 2026-12-20

Extended image `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.3.0` at `sha256:fff97c90c15ec99bbf1a0cfae00f7f6fa28f452768526503dd6e37360f04651c`. AudioBook Wizarrd **0.22.1** with remaining extension **0.2.0**. Review commit `4f10718`. Rollback is `ext-v0.2.0` at `sha256:eaf79e2acf10ffa114d1d1e823d5ccd09028f53b12595de5e665ef94bb48984a` **plus** the pre-upgrade database. No `latest` tag. Speech-to-text is not included.

- Upstream 0.17.2 → 0.22.1, including native personal and administrator MCP tools
- Remaining custom tools: `list_series`, `catalogue_status`, and metadata/chapter previews
- MCP `library_stats` hours stay on the authenticated linked account; administrators use `listening_overview` with `scope=all`
- Linked API-key identity, technical retry, RD Inventory, and `unar` remain
- Integrity partial-replace test isolates `LIBRARY_TRASH` so Linux CI does not write to `/library-root`

## [0.2.0] - 2026-12-18

Extended image `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.2.0` at `sha256:eaf79e2acf10ffa114d1d1e823d5ccd09028f53b12595de5e665ef94bb48984a`. AudioBook Wizarrd **0.17.2** with MCP extension **0.1.1**. Review commit `d89ed65`. Rollback is `ext-v0.1.3` at `sha256:16800fc5a164bb888a560dfbbac8bd9ad21cb278cf8d7c15d3ea9de285f9c26e` **plus** the pre-upgrade database. No `latest` tag. Speech-to-text is not included.

- Upstream 0.13.0 → 0.17.2: Guided Search by source, native plugin acquisition, metrics-only API keys, native `bsdtar` unpack, admin UI restructure, and the four accepted core fixes
- MCP `library_stats` hours stay on the authenticated linked account; administrators use `listening_overview`
- Technical retry of grab failures that never reached audio verification
- RD Inventory plugin unchanged; image includes both `unar` and `bsdtar`

## [0.1.3] - 2026-12-11

Extended image `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.1.3` at `sha256:16800fc5a164bb888a560dfbbac8bd9ad21cb278cf8d7c15d3ea9de285f9c26e`. MCP extension **0.1.1**: administrator-only read tools `list_users`, `user_listening`, and `listening_overview` with per-request scope. Personal tools unchanged. Includes `unar`/`lsar` and technical-failure retry from 0.1.2. Rollback remains `ext-v0.1.2` at `sha256:594087cbf9977b3bd81f7563c2bf554cc21b4396150de84a165b4c00eda34c48`. No `latest` tag. Speech-to-text is not included.

## [0.1.2] - 2026-12-11

Extended image `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.1.2` at `sha256:594087cbf9977b3bd81f7563c2bf554cc21b4396150de84a165b4c00eda34c48`. Adds Debian `unar`/`lsar` for RAR extraction. A technically failed acquisition (`state=failed`, no audiobook checks) can be retried by hand; verification failures and explicit rejections stay blocked. Rollback remains `ext-v0.1.1` at `sha256:19bd39d52696ea07ffe1de4663abe285361ad49f53e209ce3e28cad12865ebee`. No `latest` tag. Speech-to-text is not included.

## [0.1.1] - 2026-12-10

Production image `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.1.1` at `sha256:19bd39d52696ea07ffe1de4663abe285361ad49f53e209ce3e28cad12865ebee`, promoted from `ext-v0.1.1-rc1` without a rebuild. Rollback remains `ext-v0.1.0` at `sha256:1247d92ff4a6ca77636d1fdb8ccceeeb5ba6bef6ade0e1de766283b32c0eb5ad`. Extension 0.1.0 is unchanged. No `latest` tag. Speech-to-text is not included.

- Scheduled search and the quality upgrade run when a search source and its download client are both configured. A download client on its own does not count, and Usenet is not required.

## [0.1.0] - 2026-12-10

Extension 0.1.0 on AudioBook Wizarrd 0.13.0. Tag `ext-v0.1.0`. Image `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.1.0`. No `latest` tag. Speech-to-text is not included.

## Unreleased

Week totals use the same day boundary as upstream: the session day seven days ago through today. Another client that applies a rolling cutoff can drop that oldest day.

Read-only extension on AudioBook Wizarrd 0.17.2.

- API keys now carry the linked listening account, so personal stats and sessions follow that account instead of looking unlinked

- Optional MCP loader (`ABW_EXT=0` disables it) and Docker packaging for `abw_ext`
- Library, progress, session, rating, queue, and ownership tools
- Probabilistic listening reports: taste, gaps, binge, stalled, start-next, catalogue coverage
- Metadata and chapter previews. No writes, no Quick Match, Canadian chapter region `ca`
- Metrics: a null monitor flag follows the library page; explicit off stays off
- Metrics: MCP week hours are the linked account. The aggregate endpoint is unchanged
- Chapter fetch uses the configured shop region

No production deployment is part of this change.
