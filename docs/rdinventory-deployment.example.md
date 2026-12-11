# Real-Debrid Inventory plugin — deployment example (not executed)

Production baseline image: `ghcr.io/rpmc-marco/audiobook-wizarrd:ext-v0.1.1`  
Digest: `sha256:19bd39d52696ea07ffe1de4663abe285361ad49f53e209ce3e28cad12865ebee`

## Compose fragment

```yaml
services:
  audiobook-wizarrd:
    image: ghcr.io/rpmc-marco/audiobook-wizarrd@sha256:19bd39d52696ea07ffe1de4663abe285361ad49f53e209ce3e28cad12865ebee
    environment:
      ABW_RD_INVENTORY: "1"
      ABW_PLUGINS_DIR: /plugins
      TORRENT_CLIENT: realdebrid
      # DEBRID_API_KEY via existing secret/config
      # TORRENT_COMPLETE_ROOT=/library-root/Downloaded (existing)
      # SOURCE_ORDER: place rdinventory before usenet / audiobookbay (admin settings)
    volumes:
      - /path/on/host/abw-plugins:/plugins:ro
```

Copy `plugins/rdinventory.py` (and optional `plugins/README.md`) to the host mount. No image rebuild required.

Initial acceptance: keep global automation disabled; verify Guided search and manual Start as administrator.

## Rollback

1. Set `ABW_RD_INVENTORY=0` or remove the plugins mount; recreate the container on the same `ext-v0.1.1` digest.
2. Leave in-flight `rdinventory` downloads in the database; they remain trackable if the plugin is mounted again.
3. Do **not** delete Real-Debrid account torrents on rollback or cleanup.
4. Outstanding local `abw-*` folders under `TORRENT_COMPLETE_ROOT` follow normal ABW cleanup rules.