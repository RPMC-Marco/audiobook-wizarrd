#!/bin/sh
# Foreground supervisor. Start via vpn-bridge-start.sh so it is not tied to SSH.
set -eu
VPN=${VPN_DIR:-$(CDPATH= cd -- "$(dirname "$0")" && pwd)}
export VPN_DIR="$VPN"
export VPN_CTL="${VPN_CTL:-$VPN/vpn-ctl.sh}"
export VPN_SOCK="${VPN_SOCK:-$VPN/run/vpn.sock}"
export VPN_TOKEN_FILE="${VPN_TOKEN_FILE:-$VPN/run/control.token}"
export PATH="$VPN/runtime/python/bin:/bin:/usr/bin:/sbin:/usr/sbin:/usr/local/bin:/opt/bin:${PATH:-}"

PY=""
for c in \
  "$VPN/runtime/python/bin/python3" \
  "$VPN/runtime/python/bin/python" \
  /usr/bin/python3 \
  /usr/local/bin/python3
do
  if [ -x "$c" ]; then
    PY=$c
    break
  fi
done
if [ -z "$PY" ]; then
  echo "python3 not found; vpn-bridge cannot start" >&2
  exit 1
fi
ver=$("$PY" -c "import sys; print(sys.version.split()[0])" 2>/dev/null || true)
case "$ver" in
  3.*) ;;
  *)
    echo "vpn-bridge requires Python 3 (got ${ver:-unknown} from $PY)" >&2
    exit 1
    ;;
esac

mkdir -p "$VPN/run"
chmod 750 "$VPN/run"
echo "vpn-bridge supervisor python=$PY ($ver) pid=$$" >&2
while true; do
  "$PY" "$VPN/vpn-bridge.py" || true
  sleep 3
done
