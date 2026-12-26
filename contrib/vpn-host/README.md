# Host VPN controller (generic)

AudioBook Wizarrd’s optional VPN page talks to a **narrow host process**, not to Docker, SSH, or VPN passwords.

This folder is the generic source. Site-specific compose files, credentials, NAS paths, and tokens stay **outside** this repository.

## Contract

`vpn-bridge.py` (Python 3) listens on a Unix socket (or can be pointed at with `ABW_VPN_URL` in tests). It accepts only:

| Method | Path | Calls |
|---|---|---|
| GET | `/status` | `vpn-ctl.sh status` |
| GET | `/servers` | `vpn-ctl.sh servers [country] [city]` |
| POST | `/on` | `vpn-ctl.sh on` |
| POST | `/off` | `vpn-ctl.sh off` |
| POST | `/reconnect` | `vpn-ctl.sh reconnect` |
| POST | `/location` | `vpn-ctl.sh location <country> <city> <server>` |

Authorization: `Authorization: Bearer <token>` from `control.token`.

The controller script (your private `vpn-ctl.sh`) should:

- **on:** start the Gluetun container, attach configured apps, keep the kill-switch
- **off:** return those apps to ordinary internet routing and stop Gluetun when unused
- **reconnect:** only while VPN mode is on; keep the kill-switch
- persist desired mode so a host reboot can restore it
- report `location=Country|City` lines and current `server=` endpoints for the requested location
- never print credentials

ABW environment: `ABW_VPN=1`, `ABW_VPN_SOCKET`, `ABW_VPN_TOKEN_FILE` (or `ABW_VPN_TOKEN`).

## Run

Use a current Python 3 (not a NAS system Python 2). Do not leave the supervisor attached to an SSH terminal.

```sh
export VPN_DIR=/path/to/this/folder   # or a private copy
export VPN_CTL=$VPN_DIR/vpn-ctl.sh    # your private controller
# put a random token in $VPN_DIR/run/control.token
sh vpn-bridge-start.sh
```

`runtime/` (an isolated CPython tree) and `run/` (socket, token, pid, logs) are local and gitignored here.
