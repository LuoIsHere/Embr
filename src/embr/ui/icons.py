"""Icons drawn from SVG text in a given colour, and the application logo.

The shapes in SHAPES are Lucide icons (ISC licence, see THIRD_PARTY_NOTICES), except the
window-control glyphs, which are drawn here.

Every picture is rendered for the screen's pixel ratio, not scaled from a fixed size: an
icon carries pixmaps for the ratios in use (RATIOS, plus that of every screen), and QIcon
picks the one for the screen it is painted on, also after the window moves to a screen with
another scaling.
"""

import math
from importlib.resources import files

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_LUCIDE = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
)
_WINDOW = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" fill="none" '
    'stroke="{color}" stroke-width="1">{body}</svg>'
)

SHAPES: dict[str, tuple[str, str]] = {
    "menu": (
        _LUCIDE,
        '<line x1="4" x2="20" y1="6" y2="6"/><line x1="4" x2="20" y1="12" y2="12"/>'
        '<line x1="4" x2="20" y1="18" y2="18"/>',
    ),
    "panel-left": (_LUCIDE, '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M9 3v18"/>'),
    "pin": (
        _LUCIDE,
        '<path d="M12 17v5"/><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 '
        "15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 "
        '15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/>',
    ),
    "search": (_LUCIDE, '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>'),
    "circle-help": (
        _LUCIDE,
        '<circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/>'
        '<path d="M12 17h.01"/>',
    ),
    "chevron-right": (_LUCIDE, '<path d="m9 18 6-6-6-6"/>'),
    "chevron-down": (_LUCIDE, '<path d="m6 9 6 6 6-6"/>'),
    "plus": (_LUCIDE, '<path d="M5 12h14"/><path d="M12 5v14"/>'),
    "ellipsis": (
        _LUCIDE,
        '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>'
        '<circle cx="5" cy="12" r="1"/>',
    ),
    "check": (_LUCIDE, '<path d="M20 6 9 17l-5-5"/>'),
    "x": (_LUCIDE, '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>'),
    "circle-check": (_LUCIDE, '<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>'),
    "circle-x": (
        _LUCIDE,
        '<circle cx="12" cy="12" r="10"/><path d="m15 9-6 6"/><path d="m9 9 6 6"/>',
    ),
    "triangle-alert": (
        _LUCIDE,
        '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/>'
        '<path d="M12 9v4"/><path d="M12 17h.01"/>',
    ),
    "clock": (_LUCIDE, '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>'),
    "ban": (_LUCIDE, '<circle cx="12" cy="12" r="10"/><path d="m4.9 4.9 14.2 14.2"/>'),
    "circle-minus": (_LUCIDE, '<circle cx="12" cy="12" r="10"/><path d="M8 12h8"/>'),
    "copy": (
        _LUCIDE,
        '<rect width="14" height="14" x="8" y="8" rx="2" ry="2"/>'
        '<path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
    ),
    "folder-open": (
        _LUCIDE,
        '<path d="m6 14 1.5-2.9A2 2 0 0 1 9.24 10H20a2 2 0 0 1 1.94 2.5l-1.54 6a2 2 0 0 1-1.95 '
        "1.5H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3.9a2 2 0 0 1 1.69.9l.81 1.2a2 2 0 0 0 1.67.9H18a2 "
        '2 0 0 1 2 2v2"/>',
    ),
    "maximize-2": (
        _LUCIDE,
        '<polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/>'
        '<line x1="21" x2="14" y1="3" y2="10"/><line x1="3" x2="10" y1="21" y2="14"/>',
    ),
    "minimize-2": (
        _LUCIDE,
        '<polyline points="4 14 10 14 10 20"/><polyline points="20 10 14 10 14 4"/>'
        '<line x1="14" x2="21" y1="10" y2="3"/><line x1="3" x2="10" y1="21" y2="14"/>',
    ),
    "corner-down-left": (
        _LUCIDE,
        '<polyline points="9 10 4 15 9 20"/><path d="M20 4v7a4 4 0 0 1-4 4H4"/>',
    ),
    "arrow-up-down": (
        _LUCIDE,
        '<path d="m21 16-4 4-4-4"/><path d="M17 20V4"/><path d="m3 8 4-4 4 4"/><path d="M7 4v16"/>',
    ),
    "cpu": (
        _LUCIDE,
        '<rect width="16" height="16" x="4" y="4" rx="2"/><rect width="6" height="6" x="9" y="9" '
        'rx="1"/><path d="M15 2v2"/><path d="M15 20v2"/><path d="M2 15h2"/><path d="M2 9h2"/>'
        '<path d="M20 15h2"/><path d="M20 9h2"/><path d="M9 2v2"/><path d="M9 20v2"/>',
    ),
    "minimize": (_WINDOW, '<path d="M1 5h8"/>'),
    "maximize": (_WINDOW, '<rect x="1.5" y="1.5" width="7" height="7"/>'),
    "restore": (
        _WINDOW,
        '<rect x="1.5" y="3" width="5.5" height="5.5"/><path d="M3 3V1.5h5.5V7H7"/>',
    ),
    "close": (_WINDOW, '<path d="M1.5 1.5l7 7M8.5 1.5l-7 7"/>'),
}


RATIOS = (1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0)
"""Pixel ratios every icon is rendered for (Windows scaling 100 % to 300 %)."""


def ratios() -> list[float]:
    """RATIOS and the ratio of every screen now attached, without repeats."""
    found = set(RATIOS)
    if QGuiApplication.instance() is not None:
        found.update(screen.devicePixelRatio() for screen in QGuiApplication.screens())
    return sorted(found)


def top_ratio() -> int:
    """The whole ratio pictures drawn once (logo, keys) are rendered at: at least 3, more for
    a screen scaled higher."""
    return max(3, math.ceil(max(ratios())))


def icon(
    name: str,
    color: str,
    size: int = 16,
    hover_color: str | None = None,
    disabled_color: str | None = None,
) -> QIcon:
    """A named shape drawn in `color`, `hover_color` for the active state (hover) and
    `disabled_color` for the disabled one, at every pixel ratio in ratios()."""
    result = QIcon()
    for ratio in ratios():
        result.addPixmap(_pixmap(name, color, size, ratio), QIcon.Mode.Normal)
        if hover_color is not None:
            result.addPixmap(_pixmap(name, hover_color, size, ratio), QIcon.Mode.Active)
        if disabled_color is not None:
            result.addPixmap(_pixmap(name, disabled_color, size, ratio), QIcon.Mode.Disabled)
    return result


def app_icon() -> QIcon:
    """The Embr logo for the window and taskbar: the small variant (fewer cuts) at 16 and
    24 px, the full one above."""
    result = QIcon()
    logo = files("embr.resources").joinpath("logo")
    for name, sizes in (("embr-icon-small.svg", (16, 24)), ("embr-icon.svg", (32, 48, 64, 256))):
        renderer = QSvgRenderer(QByteArray(logo.joinpath(name).read_bytes()))
        for size in sizes:
            pixmap = QPixmap(size, size)
            pixmap.fill(Qt.GlobalColor.transparent)
            with _painter(pixmap) as painter:
                renderer.render(painter, QRectF(0, 0, size, size))
            result.addPixmap(pixmap)
    return result


def logo_pixmap(size: int) -> QPixmap:
    """The Embr icon at `size` logical pixels, sharp on high-DPI screens."""
    name = "embr-icon-small.svg" if size <= 24 else "embr-icon.svg"
    data = files("embr.resources").joinpath("logo").joinpath(name).read_bytes()
    renderer = QSvgRenderer(QByteArray(data))
    scale = top_ratio()
    pixmap = QPixmap(QSize(size * scale, size * scale))
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    with _painter(pixmap) as painter:
        renderer.render(painter, QRectF(0, 0, size, size))
    return pixmap


KEY_HEIGHT = 14
_KEY_PLUS = 9.0
"""Width of the "+" drawn between two keys."""
_KEY_TEXT = (
    '<text x="{x}" y="9.6" text-anchor="middle" font-family="Segoe UI" font-size="7.5" '
    'font-weight="600" fill="{color}" stroke="none">{label}</text>'
)


def keys_pixmap(keys: tuple[str, ...], color: str) -> QPixmap:
    """A key combination in `color`, keys joined by "+": "Ctrl" and "Esc" as small square
    keys with their name, "Enter" as the reverse-L key (narrow at the top right, full width
    at the bottom) with a return arrow in its wide part."""
    parts: list[str] = []
    x = 0.0
    for index, key in enumerate(keys):
        if index:
            mid = x + _KEY_PLUS / 2
            parts.append(f'<path d="M{mid - 2.5} 7H{mid + 2.5}M{mid} 4.5V9.5"/>')
            x += _KEY_PLUS
        if key == "Enter":
            width = 20.0
            parts.append(
                f'<path d="M{x + 7.5} 0.5H{x + width - 0.5}V13.5H{x + 0.5}V6.5H{x + 7.5}Z"/>'
                f'<path d="M{x + 15} 3.5V10H{x + 5}M{x + 7} 8L{x + 5} 10L{x + 7} 12"/>'
            )
        else:
            width = 6.0 + 4.6 * len(key)
            parts.append(
                f'<rect x="{x + 0.5}" y="0.5" width="{width - 1}" height="13" rx="2.5"/>'
                + _KEY_TEXT.format(x=x + width / 2, color=color, label=key)
            )
        x += width
    width = round(x)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {KEY_HEIGHT}" '
        f'fill="none" stroke="{color}" stroke-width="1" stroke-linejoin="round" '
        f'stroke-linecap="round">{"".join(parts)}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    scale = top_ratio()
    pixmap = QPixmap(QSize(width * scale, KEY_HEIGHT * scale))
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    with _painter(pixmap) as painter:
        renderer.render(painter, QRectF(0, 0, width, KEY_HEIGHT))
    return pixmap


def _pixmap(name: str, color: str, size: int, ratio: float) -> QPixmap:
    template, body = SHAPES[name]
    renderer = QSvgRenderer(QByteArray(template.format(color=color, body=body).encode()))
    side = round(size * ratio)
    pixmap = QPixmap(QSize(side, side))
    pixmap.setDevicePixelRatio(side / size)
    pixmap.fill(Qt.GlobalColor.transparent)
    with _painter(pixmap) as painter:
        renderer.render(painter, QRectF(0, 0, size, size))
    return pixmap


class _painter:
    """QPainter as a context manager, so end() always runs."""

    def __init__(self, pixmap: QPixmap) -> None:
        self._painter = QPainter(pixmap)
        self._painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    def __enter__(self) -> QPainter:
        return self._painter

    def __exit__(self, *exc: object) -> None:
        self._painter.end()
