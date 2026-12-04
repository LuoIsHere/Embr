"""What Embr says about itself, shared by the About dialog and the command line's banner.
Imports nothing else of Embr's (the command line does not load PySide6)."""

SUMMARY = "Firmware manager and flasher for Espressif chips"
"""As the package description in pyproject.toml."""
LICENSE = "GPL-3.0-or-later"
COPYRIGHT_YEAR = "2026"
COPYRIGHT_HOLDER = "@LuoIsHere"
COPYRIGHT = f"Copyright \N{COPYRIGHT SIGN} {COPYRIGHT_YEAR} {COPYRIGHT_HOLDER}"
"""As the About dialog shows it; never translated."""
COPYRIGHT_ASCII = f"Copyright (C) {COPYRIGHT_YEAR} {COPYRIGHT_HOLDER}"
"""For a console, whose code page may lack the copyright sign."""
REPOSITORY = "https://github.com/LuoIsHere/Embr"
RELEASES = f"{REPOSITORY}/releases"
