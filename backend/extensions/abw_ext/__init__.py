"""Read-only extension for AudioBook Wizarrd. GPL-3.0, same terms as the program it is loaded into."""

EXT_VERSION = "0.1.0"
# Phase 4 ships preview only. Confirmed writes and unattended changes are not implemented.
OPERATING_MODE = "preview"


def attach(register_tool) -> None:
    from . import access, intelligence, maintain
    access.register(register_tool)
    intelligence.register(register_tool)
    maintain.register(register_tool)
