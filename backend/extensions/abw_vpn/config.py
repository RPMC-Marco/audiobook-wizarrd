"""Environment for the optional VPN module. No host paths or secrets in defaults."""
from __future__ import annotations

import os
from pathlib import Path


def enabled() -> bool:
    return os.environ.get("ABW_VPN", "0").strip() == "1"


def control_url() -> str:
    return os.environ.get("ABW_VPN_URL", "").strip()


def control_socket() -> str:
    return os.environ.get("ABW_VPN_SOCKET", "").strip()


def token() -> str:
    raw = os.environ.get("ABW_VPN_TOKEN", "").strip()
    if raw:
        return raw
    path = os.environ.get("ABW_VPN_TOKEN_FILE", "").strip()
    if not path:
        return ""
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def configured() -> bool:
    return enabled() and bool(control_url() or control_socket())
