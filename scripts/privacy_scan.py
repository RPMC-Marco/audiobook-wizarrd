"""Fail if project files contain private infrastructure or credentials.

Patterns are built from fragments so this file does not contain the literals it searches for.
An optional security/denylist.local (never commit it) adds installation-specific strings.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", "dist", "data", "secrets"}
SCAN_PATHS = [
    "backend/extensions",
    "backend/tests/test_metrics_scope.py",
    "backend/tests/test_chapter_region.py",
    "docs",
    "scripts",
    ".github/workflows/extension.yml",
    ".github/workflows/release-image.yml",
    ".github/workflows/upstream-sync.yml",
    "CHANGELOG.md",
    "contrib/vpn-host",
    "Dockerfile",
    ".gitignore",
    ".dockerignore",
    "backend/pytest.ini",
]
# Upstream files we edit. Scanned in full; they must not gain private data.
SCAN_PATHS += ["backend/abw/mcp.py", "backend/abw/metrics.py", "backend/abw/chapters.py", "backend/abw/auth.py",
               "backend/abw/api.py", "frontend/src/vpn", "frontend/src/pages/admin/Vpn.tsx", "frontend/src/pages/admin/Overview.tsx"]


def _pat() -> list[re.Pattern[str]]:
    lan = "192" + "." + "168" + r"\.\d{1,3}\.\d{1,3}"
    ten = r"\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b"
    priv172 = r"\b172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}\b"
    users = re.escape("C:" + "\\Users\\")
    share = "/share/" + "CACHE" + "DEV"
    qpkg = ".q" + "pkg/"
    key = "BEGIN " + "OPENSSH PRIVATE KEY"
    ident = "Identity" + "File"
    bearer = r"Bearer [A-Za-z0-9_\-]{20,}"
    return [re.compile(p, re.I) for p in (lan, ten, priv172, users, share, qpkg, key, ident, bearer)]


def _example_addrs() -> set[str]:
    # Documentation and unit-test addresses already used by upstream. Not a live server.
    return {
        "192.168.1.5",
        "192.168.0.10",
        "192.168.1.20",
        "10.0.0.3",
        "172.18.0.1",
    }


def _private_hit(line: str, patterns: list[re.Pattern[str]]) -> bool:
    examples = _example_addrs()
    for pat in patterns:
        for match in pat.finditer(line):
            if match.group(0) not in examples:
                return True
    return False


def _denylist() -> list[str]:
    path = ROOT / "security" / "denylist.local"
    if not path.is_file():
        return []
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]


def _files(staged: bool) -> list[Path]:
    if staged:
        out = subprocess.check_output(["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"], cwd=ROOT, text=True)
        return [ROOT / p for p in out.splitlines() if p]
    found = []
    for rel in SCAN_PATHS:
        path = ROOT / rel
        if path.is_file():
            found.append(path)
        elif path.is_dir():
            for f in path.rglob("*"):
                if f.is_file() and not any(part in SKIP_DIRS for part in f.parts):
                    found.append(f)
    return found


def main() -> int:
    staged = "--staged" in sys.argv
    patterns = _pat()
    needles = _denylist()
    bad = []
    for path in _files(staged):
        if not path.is_file():
            continue
        if path.suffix.lower() in {".png", ".jpg", ".webp", ".woff", ".woff2"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeError:
            bad.append(f"{path}: not valid UTF-8 text")
            continue
        rel = path.relative_to(ROOT).as_posix()
        for i, line in enumerate(text.splitlines(), 1):
            if _private_hit(line, patterns) or any(n and n in line for n in needles):
                bad.append(f"{rel}:{i}")
    if bad:
        print("privacy scan failed:")
        print("\n".join(bad[:80]))
        return 1
    print(f"privacy scan ok ({len(_files(staged))} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
