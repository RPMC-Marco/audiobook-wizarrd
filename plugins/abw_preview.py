"""Optional plugin entry for remaining preview MCP tools.

Upstream can load this from ABW_PLUGINS_DIR. Names already registered by the
in-image package are skipped. Acquisition stays in rdinventory.py.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def register(abw) -> None:
    if os.environ.get("ABW_EXT", "1") == "0":
        return
    roots = [
        Path(__file__).resolve().parent,
        Path(__file__).resolve().parents[1] / "backend" / "extensions",
        Path("/app"),
    ]
    for root in roots:
        if (root / "abw_ext").is_dir() and str(root) not in sys.path:
            sys.path.insert(0, str(root))
    from abw_ext import attach

    attach(abw.add_mcp_tool)
