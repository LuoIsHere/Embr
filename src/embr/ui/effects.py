"""Animations shared by several places: a picture of what a widget showed fading out over its
new content, a block fading in, a pop-up window fading in.

Durations come from module motion (fades shortened, not dropped, while animations are off).
"""

import re
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPixmap
from PySide6.QtWidgets import QGraphicsOpacityEffect, QMenu, QWidget

from embr.ui import motion

GRAB_LIMIT_S = 0.016
"""A picture that takes longer than a frame to grab is not faded: the change shows at once
rather than late."""


class _FadingPicture(QWidget):
    """A picture drawn over the area it was grabbed from, its opacity going from 1 to 0, then
    gone. A child of the window, so the rows and pages built after it stay under it."""

    def __init__(self, window: QWidget, area: QRect, picture: QPixmap, ms: int) -> None:
        super().__init__(window)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(area)
        self._picture = picture
        self._opacity = 1.0
        self._animation = QVariantAnimation(self)
        self._animation.setStartValue(1.0)
        self._animation.setEndValue(0.0)
        self._animation.setDuration(ms)
        self._animation.setEasingCurve(motion.IN)
        self._animation.valueChanged.connect(self._step)
        self._animation.finished.connect(self.deleteLater)
        self.show()
        self.raise_()
        self._animation.start()

    def _step(self, value: object) -> None:
        self._opacity = float(value)  # pyright: ignore[reportArgumentType]
        self.update()

    def finish(self) -> None:
        self._animation.stop()
        self.hide()
        self.deleteLater()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setOpacity(self._opacity)
        painter.drawPixmap(0, 0, self._picture)
        painter.end()


def fade_out(target: QWidget, ms: int) -> None:
    """Call before `target` changes: what it shows now fades out over the new content, which
    is in place at once. A fade still running over the same area ends first."""
    duration = motion.fade(ms)
    if duration <= 0 or not target.isVisible():
        return
    window = target.window()
    corner = QPoint(0, 0) if window is target else target.mapTo(window, QPoint(0, 0))
    area = QRect(corner, target.size())
    direct = Qt.FindChildOption.FindDirectChildrenOnly
    for previous in window.findChildren(_FadingPicture, options=direct):
        if previous.geometry() == area:
            previous.finish()
    start = time.perf_counter()
    picture = target.grab()
    if time.perf_counter() - start > GRAB_LIMIT_S:
        return
    _FadingPicture(window, area, picture, duration)


def fade_in(block: QWidget, ms: int) -> None:
    """`block` (just shown or filled) fades in. Not for rows of the sidebar, whose dimmed
    look is drawn without an opacity effect."""
    duration = motion.fade(ms)
    if duration <= 0 or not block.isVisible():
        return
    effect = QGraphicsOpacityEffect(block)
    effect.setOpacity(0.0)
    block.setGraphicsEffect(effect)
    animation = QVariantAnimation(effect)
    animation.setStartValue(0.0)
    animation.setEndValue(1.0)
    animation.setDuration(duration)
    animation.setEasingCurve(motion.OUT)

    def step(value: object) -> None:
        effect.setOpacity(float(value))  # pyright: ignore[reportArgumentType]

    animation.valueChanged.connect(step)
    animation.finished.connect(lambda: block.setGraphicsEffect(None))  # pyright: ignore[reportArgumentType]
    animation.start()


MENU_FADE_MS = 100


class MenuFade(QObject):
    """Installed on the application: every menu fades in when it opens (closing is
    instant)."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Show and isinstance(watched, QMenu):
            pop_in(watched, MENU_FADE_MS)
        return False


def pop_in(window: QWidget, ms: int) -> None:
    """A top-level window (a menu, a dialog) fades in from transparent."""
    duration = motion.duration(ms)
    if duration <= 0:
        return
    animation = QVariantAnimation(window)
    animation.setStartValue(0.0)
    animation.setEndValue(1.0)
    animation.setDuration(duration)
    animation.setEasingCurve(motion.OUT)

    def step(value: object) -> None:
        window.setWindowOpacity(float(value))  # pyright: ignore[reportArgumentType]

    animation.valueChanged.connect(step)
    animation.finished.connect(lambda: window.setWindowOpacity(1.0))
    window.setWindowOpacity(0.0)
    animation.start()


def css_color(text: str) -> QColor:
    """A palette colour: "#rrggbb" or "rgba(r, g, b, a)" with a from 0 to 1."""
    found = re.fullmatch(r"rgba\(\s*(\d+),\s*(\d+),\s*(\d+),\s*([0-9.]+)\s*\)", text.strip())
    if found is None:
        return QColor(text)
    red, green, blue, alpha = found.groups()
    color = QColor(int(red), int(green), int(blue))
    color.setAlphaF(float(alpha))
    return color


class Scrim(QWidget):
    """A shade over a window while a dialog of it is open: fades in, and out on leave()."""

    def __init__(self, window: QWidget, color: QColor, ms: int) -> None:
        super().__init__(window)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(window.rect())
        self._color = color
        self._opacity = 0.0
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(ms)
        self._animation.setEasingCurve(motion.OUT)
        self._animation.valueChanged.connect(self._step)
        self.show()
        self.raise_()
        self._go(1.0)

    def _go(self, end: float) -> None:
        self._animation.stop()
        self._animation.setStartValue(self._opacity)
        self._animation.setEndValue(end)
        self._animation.start()

    def _step(self, value: object) -> None:
        self._opacity = float(value)  # pyright: ignore[reportArgumentType]
        self.update()

    def leave(self) -> None:
        self._animation.finished.connect(self.deleteLater)
        self._go(0.0)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setOpacity(self._opacity)
        painter.fillRect(self.rect(), self._color)
        painter.end()


def shade(window: QWidget, color: str, ms: int) -> Scrim | None:
    """A Scrim over `window`; None while fades are off."""
    duration = motion.fade(ms)
    if duration <= 0 or not window.isVisible():
        return None
    return Scrim(window, css_color(color), duration)
