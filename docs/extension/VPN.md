# Optional VPN module

AudioBook Wizarrd can show an administrator page for an existing Gluetun-based VPN controller. The application does not start Docker itself and never handles VPN passwords.

## Enable

Set `ABW_VPN=1` and point ABW at the host controller:

| Variable | Purpose |
|---|---|
| `ABW_VPN` | `1` shows the VPN item and API. Anything else hides them. |
| `ABW_VPN_SOCKET` | Unix socket of the controller (preferred). |
| `ABW_VPN_URL` | HTTP URL instead of a socket (tests and lab). |
| `ABW_VPN_TOKEN` or `ABW_VPN_TOKEN_FILE` | Shared secret for the controller. |

With the module off, ABW behaves as before. Gluetun may be stopped or missing.

## Permissions

`/api/vpn/*` uses the normal administrator session. Members receive 403. The controller must stay off the public network and require the token.

## What ABW does not do

- It does not expose Docker, SSH, or host administration.
- It does not print VPN credentials.
- It does not rotate IP addresses on a timer.
- It does not change indexer access policy.
- Reconnect does not promise a new public IP. The provider assigns addresses.

## Server selection

The UI lists countries and cities the controller reports from the provider catalog, plus automatic or specific servers for the chosen location. Addresses are resolved from provider hostnames rather than trusted from a stored IP list. A location the controller cannot verify is omitted rather than guessed.

Configured preference and the currently connected city/server are separate fields. The default preference remains Canada / Toronto / automatic. Changing a dropdown does not reconnect until the administrator applies the location.

## Host controller

Generic source lives in [`contrib/vpn-host`](../../contrib/vpn-host). It accepts only `status`, `on`, `off`, `reconnect`, `servers`, and `location`. Site compose files, credentials, and host paths stay private. VPN on attaches configured apps to Gluetun (kill switch); VPN off returns them to the normal network and stops Gluetun when unused. Persist the selected mode so a host reboot can restore it. Run the bridge with Python 3 in its own session (not attached to an SSH terminal).
