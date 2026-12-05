"""The quick start guide: what Embr does, a page at a time, each page a moving picture
above a short text. It opens by itself on the first start of a version whose guide is
newer than the one seen (guide_due), and from the window menu at any time.

The pictures are animated WebP files in embr/resources/guide, recorded from
scripts/guide/scenes.html by scripts/guide/record.py: transparent, twice the size of
HERO, one per theme and, for pages whose picture shows interface text, per language
(picture_name). Each plays once and keeps its last frame; while animations are off the
last frame shows at once. What lies under them (the dot grid, the slowly drifting accent
glow, the accent line at the bottom) is painted here, in the colours of the theme.
"""

import math
import sys
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QElapsedTimer,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QGuiApplication,
    QHideEvent,
    QKeySequence,
    QLinearGradient,
    QMouseEvent,
    QMovie,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QRadialGradient,
    QShortcut,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from embr.core.storage.settings import Settings
from embr.i18n import N_, Language, current, tr
from embr.ui import effects, icons, motion
from embr.ui.adapters import settings as ui_settings
from embr.ui.theme import DARK, SMALL_PX, Palette, ui_font
from embr.ui.widgets import ElidedLabel, button, label, set_prop

GUIDE_REVISION = "0.2.0"
"""The version whose guide this is. Raised when the pages change enough to show them
again to people who have seen an earlier guide."""
SEEN_KEY = "guide_seen"
"""settings.ini [ui]: the GUIDE_REVISION last shown."""

HERO = QSize(760, 360)
"""The picture area; also the width of the dialog."""
PICTURE_RATIO = 2
"""The pictures are recorded at twice HERO."""
SLIDE_MS = 420
SLIDE_PX = 36
"""A new page's picture slides in by this much while the previous one slides out."""
COPIED_MS = 1800
"""How long the copy button says Copied."""
TEXT_MARGIN = 28

RING_CENTER = QPointF(380, 136.3)
"""The middle of the logo in the picture of page 1 (HERO coordinates; scenes.html lays the
logo out at the same place in every language)."""
RING_DIAMETER = 120.0
RING_LINE = 1.5
RING_MS = 2400
RING_DELAYS = (0, 800, 1600)
"""Each ring starts after its delay; until then it waits at its smallest."""
RING_SCALE = (0.6, 1.9)
RING_OPACITY = 0.45
"""At the start; it fades out to nothing as it grows."""
LOGO_RADIUS = 43.0
"""The round part of the logo around RING_CENTER (84 px wide in the picture), with a pixel
to spare: the rings are hidden inside it."""
TICK_MS = 16
"""Repaints while the picture, the rings or a slide move (about 60 per second)."""
GLOW_TICK_MS = 33
"""Repaints while only the glow drifts."""


def _css_ease_out() -> QEasingCurve:
    """CSS `ease-out`: cubic-bezier(0, 0, 0.58, 1)."""
    curve = QEasingCurve(QEasingCurve.Type.BezierSpline)
    curve.addCubicBezierSegment(QPointF(0, 0), QPointF(0.58, 1), QPointF(1, 1))
    return curve


@dataclass(frozen=True)
class Page:
    title: str
    body: str
    prompt: str = ""
    """"install" or "migrate": a line for an AI assistant under the text, with a copy
    button (prompt_text)."""
    neutral: bool = False
    """The picture shows no interface text: one picture per theme, not per language."""
    rings: bool = False
    """Rings spread from RING_CENTER under the picture while it plays (painted here: a
    moving soft edge makes a transparent WebP many times larger)."""


PAGES = (
    Page(
        N_("Welcome to Embr"),
        N_(
            "Embr manages and flashes firmware for Espressif chips. Organize builds, check "
            "devices and keep versions, all in one window."
        ),
        rings=True,
    ),
    Page(
        N_("Add firmware"),
        N_(
            "Drop an ESP-IDF build folder or a PlatformIO environment into the window. A "
            "tracking firmware picks up every new build by itself."
        ),
    ),
    Page(
        N_("Projects and groups"),
        N_(
            "Organize firmware by project and group in the sidebar. A row ends with its "
            "source and chip; the icon at the far right shows its state: needs confirmation, "
            "file missing or build incomplete."
        ),
    ),
    Page(
        N_("Flash a device"),
        N_(
            "Pick a port to identify the device. Before writing, Embr checks the chip, its "
            "revision, the security settings and the flash size, and refuses on a mismatch."
        ),
    ),
    Page(
        N_("Keep versions"),
        N_(
            "Save the current build as a numbered version, by hand or automatically, with "
            "its git commit. Pin versions, add notes, and flash any of them again."
        ),
    ),
    Page(
        N_("Records and device history"),
        N_("Every flash, erase and read leaves a record. See the history by port or by device."),
    ),
    Page(
        N_("Command line and AI assistants"),
        N_(
            "embr-cli offers the window's operations. Send this to an AI assistant to install "
            "the bundled skill."
        ),
        prompt="install",
        neutral=True,
    ),
    Page(
        N_("Move from an earlier version"),
        N_(
            "Embr keeps its data in its own folder. Close every Embr window, copy data, logs "
            "and settings.ini from the earlier folder into this one, then open this version "
            "once to upgrade them."
        ),
        prompt="migrate",
    ),
)


# ---- when the guide opens by itself -------------------------------------------------------


def _revision(text: str | None) -> tuple[int, ...] | None:
    """ "0.2.0" -> (0, 2, 0); None when absent or not a version."""
    if not text:
        return None
    try:
        return tuple(int(part) for part in text.strip().split("."))
    except ValueError:
        return None


def guide_due(settings: Settings) -> bool:
    """The guide has not been shown in this or a later revision: never seen, seen in an
    earlier one, or the stored value is not a version."""
    seen = _revision(settings.get(ui_settings.UI_SECTION, SEEN_KEY))
    revision = _revision(GUIDE_REVISION)
    assert revision is not None
    return seen is None or seen < revision


def mark_seen(settings: Settings) -> None:
    """Shown (finished or closed): it does not open by itself again for this revision."""
    ui_settings.save_choice(settings, SEEN_KEY, GUIDE_REVISION)
    settings.save()


# ---- pictures and prompts -----------------------------------------------------------------


def picture_name(index: int, dark: bool, language: Language) -> str:
    """The picture of page `index` (0-based) for the theme and language, as
    scripts/guide/record.py names it."""
    theme = "dark" if dark else "light"
    if PAGES[index].neutral:
        return f"{index + 1}-{theme}.webp"
    lang = "zh" if language == Language.ZH_CN else "en"
    return f"{index + 1}-{theme}-{lang}.webp"


def picture_path(index: int, dark: bool, language: Language) -> Path:
    return Path(str(files("embr.resources").joinpath("guide", picture_name(index, dark, language))))


def install_guide() -> str:
    """INSTALL.md of the agent skill of this Embr (absolute, forward slashes): in
    skills/embr/ of the program folder when frozen, else the package resource."""
    if getattr(sys, "frozen", False):
        path = Path(sys.executable).resolve().parent / "skills" / "embr" / "INSTALL.md"
    else:
        path = Path(str(files("embr.resources").joinpath("skills", "embr", "INSTALL.md")))
    return path.resolve().as_posix()


def prompt_text(kind: str) -> str:
    """What to send to an AI assistant: install the skill, or install it and move the data
    of an earlier Embr folder into this one."""
    path = install_guide()
    if kind == "migrate":
        return tr(
            f"Install the Embr skill by following {path}, and move the data of my earlier "
            "Embr folder here."
        )
    return tr(f"Install the Embr skill by following {path}.")


# ---- the picture area ---------------------------------------------------------------------


@dataclass(frozen=True)
class _Glow:
    color: QColor
    rect: QRectF
    """At rest, in HERO coordinates (before the blur)."""
    move: QPointF
    scale: float
    period_ms: int
    """There and back once in twice this."""


BLUR = 48.0
"""How far each glow fades out beyond its shape."""


def _rgba(red: int, green: int, blue: int, alpha: float) -> QColor:
    color = QColor(red, green, blue)
    color.setAlphaF(alpha)
    return color


def _glows(dark: bool) -> tuple[_Glow, ...]:
    if dark:
        colors = (_rgba(232, 112, 58, 0.30), _rgba(255, 150, 80, 0.14), _rgba(232, 112, 58, 0.12))
    else:
        colors = (_rgba(200, 88, 47, 0.20), _rgba(232, 140, 80, 0.16), _rgba(200, 88, 47, 0.10))
    width, height = HERO.width(), HERO.height()
    return (
        _Glow(colors[0], QRectF(-80, -120, 420, 300), QPointF(120, 60), 1.15, 14000),
        _Glow(
            colors[1],
            QRectF(width + 90 - 360, height + 130 - 260, 360, 260),
            QPointF(-140, -40),
            1.1,
            17000,
        ),
        _Glow(
            colors[2], QRectF(width * 0.42, height * 0.30, 260, 200), QPointF(-90, 30), 0.85, 11000
        ),
    )


def _dot_grid(dark: bool, ratio: float) -> QPixmap:
    """Dots every 18 px, faded out towards the edges (an ellipse around the middle)."""
    width, height = HERO.width(), HERO.height()
    picture = QPixmap(round(width * ratio), round(height * ratio))
    picture.setDevicePixelRatio(ratio)
    picture.fill(Qt.GlobalColor.transparent)
    base = _rgba(255, 255, 255, 0.05) if dark else _rgba(31, 30, 28, 0.06)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    step = 18
    for x in range(step // 2, width, step):
        for y in range(step // 2, height, step):
            distance = math.hypot(
                (x - width * 0.5) / (width * 0.7), (y - height * 0.45) / (height * 0.7)
            )
            strength = min(1.0, max(0.0, (0.85 - distance) / 0.55))
            if strength <= 0:
                continue
            color = QColor(base)
            color.setAlphaF(base.alphaF() * strength)
            painter.setBrush(color)
            painter.drawEllipse(QPointF(x, y), 1.1, 1.1)
    painter.end()
    return picture


def _last_frame(movie: QMovie) -> QPixmap | None:
    """The frame a picture ends on. QMovie cannot jump to a frame of a WebP file, so every
    frame is read in turn; at most frameCount() of them, as a damaged file may never
    report its end."""
    frame: QPixmap | None = None
    for _ in range(max(movie.frameCount(), 0)):
        if not movie.jumpToNextFrame():
            break
        frame = movie.currentPixmap()
    return frame


class _Hero(QWidget):
    def __init__(self, tokens: Palette) -> None:
        super().__init__()
        self.setFixedSize(HERO)
        self._dark = tokens is DARK
        self._tokens = tokens
        self._glows = _glows(self._dark)
        self._grid: QPixmap | None = None
        self._movie: QMovie | None = None
        self._frame: QPixmap | None = None
        self._previous: QPixmap | None = None
        self._direction = 1
        self._slide = 1.0
        self._slider = QVariantAnimation(self)
        self._slider.setStartValue(0.0)
        self._slider.setEndValue(1.0)
        self._slider.setEasingCurve(motion.OUT)
        self._slider.valueChanged.connect(self._slid)
        self._clock = QElapsedTimer()
        self._clock.start()
        self._rings = False
        self._ring_clock = QElapsedTimer()
        self._ring_ease = _css_ease_out()
        self._play_clock = QElapsedTimer()
        self._due = 0
        """When the next frame of the picture is due, in ms of _play_clock."""
        # one precise timer drives the frames, the rings and the glow: QMovie's own timer is
        # coarse on Windows (frames due every 42 ms came 31 or 47 ms apart)
        self._ticker = QTimer(self)
        self._ticker.setTimerType(Qt.TimerType.PreciseTimer)
        self._ticker.timeout.connect(self._tick)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._play_clock.restart()  # the first page starts when it is seen
        self._ring_clock.restart()
        self._due = self._movie.nextFrameDelay() if self._movie is not None else 0
        self._run()

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        self._ticker.stop()

    def _run(self) -> None:
        """Tick fast while the picture, the rings or a slide move, slower for the glow
        alone, not at all while animations are off or the dialog is hidden."""
        if not motion.enabled() or not self.isVisible():
            self._ticker.stop()
            return
        busy = (
            self._movie is not None
            or self._rings
            or self._slider.state() == (QVariantAnimation.State.Running)
        )
        interval = TICK_MS if busy else GLOW_TICK_MS
        if self._ticker.interval() != interval or not self._ticker.isActive():
            self._ticker.start(interval)

    def _tick(self) -> None:
        movie = self._movie
        if movie is not None:
            elapsed = self._play_clock.elapsed()
            while elapsed >= self._due:
                if not movie.jumpToNextFrame():  # played once: the last frame stays
                    movie.deleteLater()
                    self._movie = None
                    break
                self._frame = movie.currentPixmap()
                self._due += max(movie.nextFrameDelay(), 1)
        self.update()
        self._run()

    def show_picture(self, path: Path, direction: int, *, rings: bool = False) -> None:
        """Play the picture at `path` (none when it is missing), the previous one sliding
        out towards -direction; `rings`: with the rings of Page.rings (not while
        animations are off, as they end invisible)."""
        self._previous = self._frame
        self._direction = direction
        self._rings = rings and motion.enabled()
        self._ring_clock.restart()
        if self._movie is not None:
            self._movie.deleteLater()
            self._movie = None
        self._frame = None
        if path.is_file():
            movie = QMovie(str(path), parent=self)
            if not motion.enabled():
                self._frame = _last_frame(movie)
                movie.deleteLater()
            elif movie.jumpToNextFrame():
                self._frame = movie.currentPixmap()
                self._movie = movie
                self._play_clock.restart()
                self._due = movie.nextFrameDelay()
            else:
                movie.deleteLater()
        duration = motion.duration(SLIDE_MS) if self._previous is not None else 0
        self._slider.stop()
        if duration > 0:
            self._slide = 0.0
            self._slider.setDuration(duration)
            self._slider.start()
        else:
            self._slide = 1.0
            self._previous = None
        self.update()
        self._run()

    def playing(self) -> bool:
        """The picture has frames still to show."""
        return self._movie is not None

    def frame(self) -> QPixmap | None:
        """The frame shown now (None before the first one)."""
        return self._frame

    def _slid(self, value: object) -> None:
        self._slide = float(value)  # pyright: ignore[reportArgumentType]
        if self._slide >= 1.0:
            self._previous = None
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        area = QRectF(self.rect())
        painter.fillRect(area, QColor("#141414" if self._dark else "#fbfaf8"))
        self._paint_glows(painter)
        ratio = self.devicePixelRatioF()
        if self._grid is None or self._grid.devicePixelRatio() != ratio:
            self._grid = _dot_grid(self._dark, ratio)
        painter.drawPixmap(0, 0, self._grid)
        shift = SLIDE_PX * self._direction
        if self._rings:
            painter.setOpacity(self._slide)
            self._paint_rings(painter, shift * (1.0 - self._slide))
        if self._previous is not None:
            painter.setOpacity(1.0 - self._slide)
            painter.drawPixmap(
                area.translated(-shift * self._slide, 0),
                self._previous,
                QRectF(self._previous.rect()),
            )
        if self._frame is not None:
            painter.setOpacity(self._slide)
            painter.drawPixmap(
                area.translated(shift * (1.0 - self._slide), 0),
                self._frame,
                QRectF(self._frame.rect()),
            )
        painter.setOpacity(1.0)
        painter.fillRect(QRectF(0, area.height() - 1, area.width(), 1), QColor(self._tokens.line))
        edge = QLinearGradient(0, 0, area.width(), 0)
        accent = QColor(self._tokens.accent)
        accent.setAlphaF(0.45)
        clear = QColor(accent)
        clear.setAlphaF(0.0)
        edge.setColorAt(0.0, clear)
        edge.setColorAt(0.5, accent)
        edge.setColorAt(1.0, clear)
        painter.fillRect(QRectF(0, area.height() - 1, area.width(), 1), QBrush(edge))
        painter.end()

    def _paint_rings(self, painter: QPainter, offset: float) -> None:
        elapsed = self._ring_clock.elapsed()
        if elapsed > max(RING_DELAYS) + RING_MS:
            self._rings = False
            return
        pen = QPen(QColor(self._tokens.accent), RING_LINE)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        opacity = painter.opacity()
        # the rings spread from behind the logo: not inside its disc, where they would show
        # through the gaps between its bars
        center = RING_CENTER + QPointF(offset, 0)
        outside = QPainterPath()
        outside.addRect(QRectF(self.rect()))
        disc = QPainterPath()
        disc.addEllipse(center, LOGO_RADIUS, LOGO_RADIUS)
        painter.save()
        painter.setClipPath(outside.subtracted(disc))
        for delay in RING_DELAYS:
            done = min(1.0, max(0.0, (elapsed - delay) / RING_MS))
            if done >= 1.0:
                continue
            eased = self._ring_ease.valueForProgress(done)
            low, high = RING_SCALE
            radius = RING_DIAMETER * (low + (high - low) * eased) / 2.0
            painter.setOpacity(opacity * RING_OPACITY * (1.0 - eased))
            painter.setPen(pen)
            # the line inside the circle, as a CSS border is
            inner = radius - RING_LINE / 2.0
            painter.drawEllipse(center, inner, inner)
        painter.restore()

    def _paint_glows(self, painter: QPainter) -> None:
        elapsed = self._clock.elapsed() if motion.enabled() else 0
        painter.setPen(Qt.PenStyle.NoPen)
        for glow in self._glows:
            # there and back, easing in and out at both ends
            phase = (1.0 - math.cos(math.pi * elapsed / glow.period_ms)) / 2.0
            scale = 1.0 + (glow.scale - 1.0) * phase
            rect = glow.rect
            center = rect.center() + glow.move * phase
            radius_x = rect.width() * scale / 2.0 + BLUR
            radius_y = rect.height() * scale / 2.0 + BLUR
            gradient = QRadialGradient(QPointF(0, 0), 1.0)
            clear = QColor(glow.color)
            clear.setAlphaF(0.0)
            inner = 1.0 - 2.0 * BLUR / (min(radius_x, radius_y) * 2.0)
            gradient.setColorAt(0.0, glow.color)
            gradient.setColorAt(max(0.0, inner * 0.6), glow.color)
            gradient.setColorAt(1.0, clear)
            painter.save()
            painter.translate(center)
            painter.scale(radius_x, radius_y)
            painter.setBrush(QBrush(gradient))
            painter.drawEllipse(QPointF(0, 0), 1.0, 1.0)
            painter.restore()


# ---- the page dots ------------------------------------------------------------------------


class _Dots(QWidget):
    """One dot per page, the current one a wide pill; a click opens that page."""

    picked = Signal(int)
    DOT = 7
    GAP = 7
    WIDE = 22

    def __init__(self, count: int, tokens: Palette) -> None:
        super().__init__()
        self._count = count
        self._tokens = tokens
        self._at = 0.0
        self._moving = QVariantAnimation(self)
        self._moving.setEasingCurve(motion.OUT)
        self._moving.valueChanged.connect(self._moved)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(
            count * self.DOT + (count - 1) * self.GAP + (self.WIDE - self.DOT), self.WIDE
        )

    def set_current(self, index: int) -> None:
        self._moving.stop()
        duration = motion.duration(350)
        if duration <= 0:
            self._at = float(index)
            self.update()
            return
        self._moving.setStartValue(self._at)
        self._moving.setEndValue(float(index))
        self._moving.setDuration(duration)
        self._moving.start()

    def _moved(self, value: object) -> None:
        self._at = float(value)  # pyright: ignore[reportArgumentType]
        self.update()

    def _spans(self) -> list[QRectF]:
        spans: list[QRectF] = []
        x = 0.0
        top = (self.height() - self.DOT) / 2.0
        for index in range(self._count):
            wide = max(0.0, 1.0 - abs(index - self._at))
            width = self.DOT + (self.WIDE - self.DOT) * wide
            spans.append(QRectF(x, top, width, self.DOT))
            x += width + self.GAP
        return spans

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(Qt.PenStyle.NoPen))
        rest, accent = QColor(self._tokens.line_strong), QColor(self._tokens.accent)
        for index, span in enumerate(self._spans()):
            wide = max(0.0, 1.0 - abs(index - self._at))
            color = QColor(
                round(rest.red() + (accent.red() - rest.red()) * wide),
                round(rest.green() + (accent.green() - rest.green()) * wide),
                round(rest.blue() + (accent.blue() - rest.blue()) * wide),
            )
            painter.setBrush(color)
            painter.drawRoundedRect(span, self.DOT / 2.0, self.DOT / 2.0)
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        x = event.position().x()
        for index, span in enumerate(self._spans()):
            if span.left() - self.GAP / 2.0 <= x <= span.right() + self.GAP / 2.0:
                self.picked.emit(index)
                return
        super().mousePressEvent(event)


# ---- the dialog ---------------------------------------------------------------------------


class GuideDialog(QDialog):
    def __init__(self, parent: QWidget | None, tokens: Palette) -> None:
        """`tokens`: the window's theme (the pictures and the glow are made for it)."""
        super().__init__(parent)
        self.setWindowTitle(tr("Quick start guide"))
        self.setModal(True)
        self._tokens = tokens
        self._dark = self._tokens is DARK
        self._language = current()
        self._scrim: effects.Scrim | None = None
        self.index = -1

        self.hero = _Hero(self._tokens)
        self.step = label("")
        self.step.setFont(ui_font(SMALL_PX, 600))
        self.step.setStyleSheet(f"color: {self._tokens.accent};")
        self.title = label("")
        self.title.setProperty("heading", "1")
        self.body = label("", tone="2", wrap=True)
        self.prompt = ElidedLabel()
        self.prompt.setProperty("tone", "2")
        self.copy = button(tr("Copy"), "ghost")
        self.copy.clicked.connect(self._copy)
        self._copied = QTimer(self)
        self._copied.setSingleShot(True)
        self._copied.setInterval(COPIED_MS)
        self._copied.timeout.connect(self._copy_reset)
        self._paint_copy()  # with its icon before the text is measured
        self.prompt_row = QFrame()
        self.prompt_row.setObjectName("guideprompt")
        self.prompt_row.setStyleSheet(
            f"QFrame#guideprompt {{ background: {self._tokens.sunken}; "
            f"border: 1px solid {self._tokens.line}; border-radius: 6px; }}"
        )
        row = QHBoxLayout(self.prompt_row)
        row.setContentsMargins(12, 4, 4, 4)
        row.setSpacing(8)
        row.addWidget(self.prompt, 1)
        row.addWidget(self.copy)

        self.text = QWidget()
        text = QVBoxLayout(self.text)
        text.setContentsMargins(TEXT_MARGIN, 22, TEXT_MARGIN, 0)
        text.setSpacing(0)
        text.addWidget(self.step)
        text.addSpacing(4)
        text.addWidget(self.title)
        text.addSpacing(6)
        text.addWidget(self.body)
        text.addSpacing(12)
        text.addWidget(self.prompt_row)
        text.addStretch(1)

        self.skip = button(tr("Skip"), "ghost")
        self.back = button(tr("Back"))
        self.next = button(tr("Next"), "accent-small")
        self.next.setDefault(True)
        self.dots = _Dots(len(PAGES), self._tokens)
        for widget in (self.skip, self.back):
            policy = widget.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            widget.setSizePolicy(policy)
        self.skip.clicked.connect(self.reject)
        self.back.clicked.connect(lambda: self.go(self.index - 1))
        self.next.clicked.connect(self._forward)
        self.dots.picked.connect(self.go)
        right = QHBoxLayout()
        right.setSpacing(8)
        right.addWidget(self.back)
        right.addWidget(self.next)
        foot = QGridLayout()
        foot.setContentsMargins(20, 14, 20, 18)
        foot.addWidget(self.skip, 0, 0, Qt.AlignmentFlag.AlignLeft)
        foot.addWidget(self.dots, 0, 1, Qt.AlignmentFlag.AlignCenter)
        foot.addLayout(right, 0, 2, Qt.AlignmentFlag.AlignRight)
        foot.setColumnStretch(0, 1)
        foot.setColumnStretch(2, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.hero)
        layout.addWidget(self.text)
        layout.addLayout(foot)
        self.setFixedWidth(HERO.width())
        self.text.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.text.setFixedHeight(self._text_height())

        for key, step in ((Qt.Key.Key_Left, -1), (Qt.Key.Key_Right, 1)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(lambda s=step: self.go(self.index + s))
        self.go(0)

    def _text_height(self) -> int:
        """The tallest page's text: the dialog keeps one height on every page. Measured
        polished, as the style sheet sets the title's size."""
        layout = self.text.layout()
        assert layout is not None
        self.ensurePolished()
        tallest = 0
        for index in range(len(PAGES)):
            self._fill(index)
            layout.activate()
            tallest = max(tallest, layout.totalHeightForWidth(HERO.width()))
        return tallest

    def _fill(self, index: int) -> None:
        page = PAGES[index]
        self.step.setText(f"{index + 1} / {len(PAGES)}")
        self.title.setText(tr(page.title))
        self.body.setText(tr(page.body))
        self.prompt_row.setVisible(bool(page.prompt))
        if page.prompt:
            self.prompt.set_full_text(prompt_text(page.prompt))

    def go(self, index: int) -> None:
        """Show page `index` (0-based); outside the pages nothing happens."""
        if not 0 <= index < len(PAGES) or index == self.index:
            return
        direction = 1 if index > self.index else -1
        self.index = index
        self._copied.stop()
        self._copy_reset()
        self._fill(index)
        last = index == len(PAGES) - 1
        self.back.setVisible(index > 0)
        self.skip.setVisible(not last)
        self.next.setText(tr("Get started") if last else tr("Next"))
        self.dots.set_current(index)
        self.hero.show_picture(
            picture_path(index, self._dark, self._language), direction, rings=PAGES[index].rings
        )
        effects.fade_in(self.text, motion.BASE)

    def _forward(self) -> None:
        if self.index == len(PAGES) - 1:
            self.accept()
        else:
            self.go(self.index + 1)

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.prompt.full_text())
        self.copy.setText(tr("Copied"))
        set_prop(self.copy, "copied", "1")
        self._paint_copy()
        self._copied.start()

    def _copy_reset(self) -> None:
        self.copy.setText(tr("Copy"))
        set_prop(self.copy, "copied", "0")
        self._paint_copy()

    def _paint_copy(self) -> None:
        p = self._tokens
        copied = self.copy.property("copied") == "1"
        name, color = ("check", p.ok) if copied else ("copy", p.fg_2)
        self.copy.setIcon(icons.icon(name, color, 14, hover_color=p.ok if copied else p.fg))

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        owner = self.parentWidget()
        if owner is not None and self._scrim is None:
            self._scrim = effects.shade(owner.window(), self._tokens.scrim, motion.FAST)
            effects.pop_in(self, motion.FAST)

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        if self._scrim is not None:
            self._scrim.leave()
            self._scrim = None


def quick_start(parent: QWidget, tokens: Palette) -> None:
    """Open the guide at its first page; returns when it is closed."""
    GuideDialog(parent, tokens).exec()
