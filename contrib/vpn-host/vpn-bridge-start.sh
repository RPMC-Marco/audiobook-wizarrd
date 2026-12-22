#!/bin/sh
# Start the VPN bridge in its own session and return immediately.
set -eu
VPN=${VPN_DIR:-$(CDPATH= cd -- "$(dirname "$0")" && pwd)}
export VPN_DIR="$VPN"
RUN="$VPN/run"
LOG="$RUN/vpn-bridge.log"
PIDFILE="$RUN/vpn-bridge.pid"
SOCK="$RUN/vpn.sock"

mkdir -p "$RUN"
chmod 750 "$RUN"

alive() {
  pid=$1
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null
}

if [ -f "$PIDFILE" ]; then
  old=$(cat "$PIDFILE" 2>/dev/null || true)
  if alive "$old"; then
    if [ -S "$SOCK" ]; then
      echo "vpn-bridge already running pid=$old"
      exit 0
    fi
    kill "$old" 2>/dev/null || true
    sleep 1
    kill -9 "$old" 2>/dev/null || true
  fi
  rm -f "$PIDFILE"
fi

SETSID=/bin/setsid
command -v setsid >/dev/null 2>&1 && SETSID=$(command -v setsid)
"$SETSID" /bin/sh "$VPN/vpn-bridge-run.sh" </dev/null >>"$LOG" 2>&1 &
echo $! >"$PIDFILE"
sleep 1
pid=$(cat "$PIDFILE")
if ! alive "$pid"; then
  echo "vpn-bridge failed to start; see $LOG" >&2
  exit 1
fi
echo "vpn-bridge started pid=$pid log=$LOG"
exit 0
