"""Durations and curves of every animation, and whether animations play at all.

Animations follow the system setting: on Windows the "Animation effects" switch
(SPI_GETCLIENTAREAANIMATION), read again when Windows broadcasts WM_SETTINGCHANGE. There is
no setting of Embr's own. Elsewhere, or when the setting cannot be read, animations play.

Every animation takes its duration from duration(), which answers 0 while animations are
off, so callers never check the setting themselves: a zero duration means "jump to the end
now". Tests switch animations off with set_override(False).
"""

import ctypes
import sys

from PySide6.QtCore import QEasingCurve

FAST = 120
"""Fades, menus, a hover going away."""
BASE = 180
"""Selection and tab slides, the switch, the hint box, rows re-sorting."""
SLOW = 260
"""Panels opening and closing, the theme change, folding a tall block."""
DRAG = 150
"""Rows making room while a row is dragged in the sidebar."""
FADE_OFF = 100
"""Longest fade kept while animations are off: an instant swap of a whole page flashes."""

OUT = QEasingCurve.Type.OutCubic
IN = QEasingCurve.Type.InCubic
IN_OUT = QEasingCurve.Type.InOutCubic

WM_SETTINGCHANGE = 0x001A
_SPI_GETCLIENTAREAANIMATION = 0x1042

_override: bool | None = None
_system: bool | None = None
"""The system setting as last read; None until the first read."""


def enabled() -> bool:
    """Whether animations play now."""
    if _override is not None:
        return _override
    global _system
    if _system is None:
        _system = _read_system()
    return _system


def duration(ms: int) -> int:
    """`ms` while animations play, else 0."""
    return ms if enabled() else 0


def fade(ms: int) -> int:
    """A fade's duration: `ms`, or at most FADE_OFF while the system turns animations off;
    0 while set_override(False) (tests read colours off the window at once)."""
    if _override is False:
        return 0
    return ms if enabled() else min(ms, FADE_OFF)


def set_override(on: bool | None) -> None:
    """Force animations on or off (tests; off drops fades too); None follows the system
    again."""
    global _override
    _override = on


def system_changed() -> None:
    """A setting changed in the system: read it again on the next enabled()."""
    global _system
    _system = None


def handle_native_event(kind: bytes, message: int) -> None:
    """For FrameWindow's native event hooks: WM_SETTINGCHANGE re-reads the setting."""
    if sys.platform == "win32" and kind == b"windows_generic_MSG" and message:
        import ctypes.wintypes

        if ctypes.wintypes.MSG.from_address(message).message == WM_SETTINGCHANGE:
            system_changed()


def _read_system() -> bool:
    if sys.platform != "win32":
        return True
    value = ctypes.c_int(1)
    try:
        ok = ctypes.windll.user32.SystemParametersInfoW(  # pyright: ignore[reportUnknownMemberType]
            _SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(value), 0
        )
    except (OSError, AttributeError):
        return True
    return bool(value.value) if ok else True
