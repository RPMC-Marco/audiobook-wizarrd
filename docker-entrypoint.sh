#!/bin/sh
# Optional PUID/PGID wie bei Unraid und linuxserver.io (z. B. 99/100): als root gestartet, /data diesem Benutzer
# übergeben und die Rechte abgeben. Ohne PUID oder mit `user:` in Compose startet ABW unverändert.
set -e
# Optional UMASK wie bei Unraid und linuxserver.io (z. B. 000 oder 002): Rechte neuer Ordner und Dateien in der Bibliothek.
# Ohne UMASK bleibt die Vorgabe des Images (022, nur der Besitzer darf schreiben).
if [ -n "${UMASK:-}" ]; then
  umask "$UMASK" 2>/dev/null || echo "UMASK '$UMASK' is not valid (e.g. 000 or 002), keeping $(umask)" >&2
fi
if [ "$(id -u)" = "0" ] && [ -n "${PUID:-}" ]; then
  PGID="${PGID:-$PUID}"
  mkdir -p /data
  if [ "$(stat -c %u:%g /data)" != "$PUID:$PGID" ]; then
    chown -R "$PUID:$PGID" /data
  fi
  exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups "$@"
fi
exec "$@"
