"""Optional VPN management for AudioBook Wizarrd.

Talks to a host-side controller (Gluetun/on-demand scripts) through a narrow
authenticated socket or URL. Credentials never pass through this package.
"""

EXT_VERSION = "0.3.1"

_attached = False


def enabled() -> bool:
    from .config import enabled as _enabled
    return _enabled()


def attach(app) -> None:
    """Register /api/vpn/* on the FastAPI app. Safe to call once; no-op if the package is unused."""
    global _attached
    if _attached:
        return
    from .routes import router
    app.include_router(router)
    _attached = True
