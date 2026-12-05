"""Frameless main window shell: top bar, three resizable columns, command bar. The panels themselves
live in their own modules."""

import contextlib
import ctypes
import sys
from collections.abc import Callable

from PySide6.QtCore import (
    QByteArray,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QRect,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QResizeEvent,
    QScreen,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSplitter,
    QSplitterHandle,
    QVBoxLayout,
    QWidget,
)

from embr.i18n import tr
from embr.ui import icons, motion
from embr.ui.theme import COPY_BUTTON_WIDTH, Palette
from embr.ui.widgets import button, label, set_prop

SIDEBAR = (160, 236, 420)
"""min, default, max width."""
RIGHT = (280, 330, 560)
CENTER_MIN = 620
"""The entries table needs about this much (its columns at their narrowest, Note included)."""
HANDLE = 6
"""Width of the column handles."""
CONTENT_MIN = QSize(CENTER_MIN + HANDLE + RIGHT[0], 400)
"""The window never gets smaller than this, even on a screen that is smaller still (the window
then sticks out of the screen): the centre and right columns at their narrowest with the sidebar
folded away; the top bar, the command bar, a few table rows and the log at its lowest."""
PREFERRED_MIN = QSize(960, 600)
"""Smallest window size on a screen with room for it; on a smaller screen the minimum shrinks
to the screen's available area, down to CONTENT_MIN."""
FIRST_SIZE = QSize(1280, 800)
"""Size on the first start, capped at FIRST_SHARE of the screen's available area."""
FIRST_SHARE = 0.9
AUTO_HIDE_WIDTH = 1180
"""Below this window width the sidebar takes no column: a pinned sidebar folds away on its
own and opens over the centre column instead. A first start opens at least this wide when the
screen has room for it."""
FLOAT_SHADOW = 16
"""Width of the shadow right of the sidebar while it floats over the centre column."""
EDGE = 6
"""Resize grip width at the window border."""
LOGO_SIZE = 20
TOPBAR_HEIGHT = 40


class LineHandle(QSplitterHandle):
    """A splitter handle drawn as a 1 px line across its middle (stronger under the mouse);
    the rest of its width, the drag zone, takes the colours of the panels on either side."""

    def __init__(self, orientation: Qt.Orientation, parent: "LineSplitter") -> None:
        super().__init__(orientation, parent)
        self._owner = parent
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def paintEvent(self, event: QPaintEvent) -> None:
        before, after, line, strong = self._owner.colors(self._owner.indexOf(self))
        painter = QPainter(self)
        horizontal = self.orientation() == Qt.Orientation.Horizontal
        length = self.width() if horizontal else self.height()
        middle = length // 2
        if horizontal:
            painter.fillRect(0, 0, middle, self.height(), QColor(before))
            painter.fillRect(middle, 0, length - middle, self.height(), QColor(after))
        else:
            painter.fillRect(0, 0, self.width(), middle, QColor(before))
            painter.fillRect(0, middle, self.width(), length - middle, QColor(after))
        pen = QPen(QColor(strong if self.underMouse() else line))
        pen.setCosmetic(True)  # one device pixel at any scaling
        pen.setWidth(0)
        painter.setPen(pen)
        if horizontal:
            painter.drawLine(QPointF(middle, 0), QPointF(middle, self.height()))
        else:
            painter.drawLine(QPointF(0, middle), QPointF(self.width(), middle))
        painter.end()

    def event(self, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.HoverEnter, QEvent.Type.HoverLeave):
            self.update()
        return super().event(event)


class LineSplitter(QSplitter):
    """A splitter whose handles are LineHandles. set_colors(): per handle index, the
    colours of the panels before and after it; the line colours for all."""

    def __init__(self, orientation: Qt.Orientation) -> None:
        super().__init__(orientation)
        self._sides: dict[int, tuple[str, str]] = {}
        self._line = ("#ECEAE6", "#DAD7D2")

    def set_colors(self, sides: dict[int, tuple[str, str]], line: str, strong: str) -> None:
        self._sides = sides
        self._line = (line, strong)
        for index in range(1, self.count()):
            self.handle(index).update()

    def colors(self, index: int) -> tuple[str, str, str, str]:
        before, after = self._sides.get(index, ("#FFFFFF", "#FFFFFF"))
        line, strong = self._line
        return before, after, line, strong

    def createHandle(self) -> QSplitterHandle:
        return LineHandle(self.orientation(), self)


class ResetHandle(LineHandle):
    """Splitter handle; double-click restores the default sizes."""

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        owner = self._owner
        if isinstance(owner, ResettableSplitter):
            owner.reset_requested.emit(owner.indexOf(self))


class ResettableSplitter(LineSplitter):
    reset_requested = Signal(int)
    """Index of the handle that was double-clicked."""

    def createHandle(self) -> QSplitterHandle:
        return ResetHandle(self.orientation(), self)


class TopBar(QWidget):
    """Menu and sidebar buttons, name and versions, window controls. Dragging an empty spot
    moves the window; double-click maximizes or restores."""

    def __init__(self, window: QMainWindow, versions: str) -> None:
        super().__init__()
        self.setObjectName("topbar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._window = window
        self.menu_button = button("", "ghost", tooltip=tr("Menu"))
        self.sidebar_button = button("", "ghost", tooltip=tr("Hide sidebar (Ctrl+B)"))
        self.brand = QLabel("Embr")
        self.brand.setObjectName("brand")
        self.versions = label(versions, tone="3")
        self.versions.setProperty("size", "small")
        self.min_button = self._wc(tr("Minimize"))
        self.max_button = self._wc(tr("Maximize"))
        self.close_button = self._wc(tr("Close"), close=True)
        self.logo = QLabel()
        self.logo.setPixmap(icons.logo_pixmap(LOGO_SIZE))
        self.logo.setFixedSize(LOGO_SIZE, LOGO_SIZE)
        self.logo.setToolTip("Embr")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.logo)
        layout.addSpacing(6)
        for widget in (self.menu_button, self.sidebar_button):
            widget.setFixedSize(28, 28)
            layout.addWidget(widget)
        layout.addSpacing(8)
        layout.addWidget(self.brand)
        layout.addSpacing(4)
        layout.addWidget(self.versions)
        layout.addStretch(1)
        for widget in (self.min_button, self.max_button, self.close_button):
            layout.addWidget(widget)
        self.setFixedHeight(TOPBAR_HEIGHT)
        self._palette: Palette | None = None
        self.min_button.clicked.connect(window.showMinimized)
        self.max_button.clicked.connect(self.toggle_maximized)
        self.close_button.clicked.connect(window.close)

    def _wc(self, tip: str, close: bool = False) -> QPushButton:
        widget = button("", "wc-close" if close else "wc", tooltip=tip)
        widget.setFixedHeight(TOPBAR_HEIGHT)
        widget.setCursor(Qt.CursorShape.ArrowCursor)
        return widget

    def apply_palette(self, p: Palette) -> None:
        self._palette = p
        self.paint_icons()

    def paint_icons(self) -> None:
        """Icons in the text colour; tertiary while the window is not the active one."""
        p = self._palette
        if p is None:
            return
        active = self._window.isActiveWindow()
        color = p.fg_2 if active else p.fg_3
        set_prop(self.brand, "inactive", "0" if active else "1")
        self.menu_button.setIcon(icons.icon("menu", color, hover_color=p.fg))
        self.sidebar_button.setIcon(icons.icon("panel-left", color, hover_color=p.fg))
        self.min_button.setIcon(icons.icon("minimize", color, 10))
        self.close_button.setIcon(icons.icon("close", color, 10, hover_color="#FFFFFF"))
        self.update_max_icon()

    def update_max_icon(self) -> None:
        p = self._palette
        if p is None:
            return
        maximized = self._window.isMaximized()
        name = "restore" if maximized else "maximize"
        color = p.fg_2 if self._window.isActiveWindow() else p.fg_3
        self.max_button.setIcon(icons.icon(name, color, 10))
        self.max_button.setToolTip(tr("Restore") if maximized else tr("Maximize"))

    def toggle_maximized(self) -> None:
        if self._window.isMaximized():
            self._window.showNormal()
        else:
            self._window.showMaximized()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._window.windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_maximized()


class CommandBar(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("cmdbar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._full = ""
        self.text = label("", mono=True)
        self.text.setObjectName("cmdtext")
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.copy_button = button(tr("Copy"), "ghost")
        self.copy_button.setFixedWidth(COPY_BUTTON_WIDTH)
        self._palette: Palette | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 3, 12, 3)
        layout.setSpacing(8)
        layout.addWidget(label(tr("Equivalent command"), tone="3"))
        layout.addWidget(self.text, 1)
        layout.addWidget(self.copy_button)
        self.copy_button.clicked.connect(self._copy)
        self._reset = QTimer(self)
        self._reset.setSingleShot(True)
        self._reset.setInterval(1500)
        self._reset.timeout.connect(self._copied_done)

    def apply_palette(self, p: Palette) -> None:
        self._palette = p
        self._paint_copy()

    def _paint_copy(self) -> None:
        p = self._palette
        if p is None:
            return
        copied = self.copy_button.property("copied") == "1"
        name, color = ("check", p.ok) if copied else ("copy", p.fg_2)
        self.copy_button.setIcon(icons.icon(name, color, 14, hover_color=p.ok if copied else p.fg))

    def set_command(self, text: str) -> None:
        self._full = text
        self.text.setToolTip(text)
        self._elide()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        metrics = self.text.fontMetrics()
        width = max(self.text.width(), 50)
        self.text.setText(metrics.elidedText(self._full, Qt.TextElideMode.ElideRight, width))

    def _copy(self) -> None:
        clipboard = QGuiApplication.clipboard()
        clipboard.setText(self._full)
        self.copy_button.setText(tr("Copied"))
        set_prop(self.copy_button, "copied", "1")
        self._paint_copy()
        self._reset.start()

    def _copied_done(self) -> None:
        self.copy_button.setText(tr("Copy"))
        set_prop(self.copy_button, "copied", "0")
        self._paint_copy()


def round_corners(window: QWidget) -> None:
    """Ask Windows 11 to draw rounded corners (with its shadow) for a frameless window.
    Earlier Windows versions do not know the attribute and keep square corners."""
    if sys.platform != "win32":
        return
    preference = ctypes.c_int(_DWMWCP_ROUND)
    with contextlib.suppress(OSError, AttributeError):
        ctypes.windll.dwmapi.DwmSetWindowAttribute(  # pyright: ignore[reportUnknownMemberType]
            ctypes.c_void_p(int(window.winId())),
            _DWMWA_WINDOW_CORNER_PREFERENCE,
            ctypes.byref(preference),
            ctypes.sizeof(preference),
        )


_DWMWA_WINDOW_CORNER_PREFERENCE = 33
_DWMWCP_ROUND = 2


def min_size(available: QSize | None) -> QSize:
    """The window's minimum size on a screen with this much free space (None: unknown yet)."""
    if available is None:
        return QSize(CONTENT_MIN)
    return PREFERRED_MIN.boundedTo(available).expandedTo(CONTENT_MIN)


def first_size(available: QSize) -> QSize:
    """The window's size on a first start: FIRST_SIZE within FIRST_SHARE of the free area,
    but AUTO_HIDE_WIDTH wide at least where the screen has room for that, so the sidebar
    starts in its column (a common laptop setting, 1920 x 1080 at 150%, would otherwise start
    below the limit). A screen narrower than the limit keeps the share."""
    size = FIRST_SIZE.boundedTo(available * FIRST_SHARE)
    if available.width() >= AUTO_HIDE_WIDTH:
        size.setWidth(max(size.width(), AUTO_HIDE_WIDTH))
    return size


def fit_inside(frame: QRect, area: QRect) -> QRect:
    """`frame` moved so that it lies inside `area` where it can (its top left wins otherwise)."""
    moved = QRect(frame)
    moved.moveLeft(max(area.left(), min(frame.left(), area.right() - frame.width() + 1)))
    moved.moveTop(max(area.top(), min(frame.top(), area.bottom() - frame.height() + 1)))
    return moved


class SlideCover(QWidget):
    """Covers the sidebar and centre columns while the sidebar opens or closes: two pictures
    taken once at the start, the sidebar at its open width and the centre column as wide as
    it is with the sidebar hidden, slide with the sidebar's edge. The columns under it are
    laid out once, at the end; doing it on every frame (the tables refit their columns)
    takes longer than a frame."""

    def __init__(self, splitter: "LineSplitter", parent: QWidget) -> None:
        # not a child of the splitter: a splitter takes every child widget for a column
        super().__init__(parent)
        self._splitter = splitter
        self.sidebar = QPixmap()
        self.center = QPixmap()
        self.edge = 0
        """Right end of the sidebar and its handle: 0 closed, sidebar width + HANDLE open."""
        # it paints all of itself: nothing under it is painted first
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.hide()

    def paintEvent(self, event: QPaintEvent) -> None:
        before, after, line, _ = self._splitter.colors(1)
        painter = QPainter(self)
        side = self.edge - HANDLE  # the sidebar's right end
        painter.fillRect(0, 0, self.edge - HANDLE // 2, self.height(), QColor(before))
        middle = self.edge - HANDLE // 2
        painter.fillRect(middle, 0, self.width() - middle, self.height(), QColor(after))
        width = round(self.sidebar.width() / self.sidebar.devicePixelRatio())
        painter.drawPixmap(side - width, 0, self.sidebar)
        painter.drawPixmap(self.edge, 0, self.center)
        if self.edge > 0:
            pen = QPen(QColor(line))
            pen.setCosmetic(True)
            pen.setWidth(0)
            painter.setPen(pen)
            painter.drawLine(QPointF(middle, 0), QPointF(middle, self.height()))
        painter.end()


class SidebarShadow(QWidget):
    """The shadow right of the floating sidebar: the column line at its left edge, then a
    fade to nothing. Clicks pass through to the centre column under it."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.line = QColor("#ECEAE6")
        self.shadow = QColor(0, 0, 0, 40)
        self.hide()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        fade = QLinearGradient(0, 0, self.width(), 0)
        fade.setColorAt(0, self.shadow)
        clear = QColor(self.shadow)
        clear.setAlpha(0)
        fade.setColorAt(1, clear)
        painter.fillRect(self.rect(), fade)
        pen = QPen(self.line)
        pen.setCosmetic(True)  # one device pixel at any scaling, as the column handles
        pen.setWidth(0)
        painter.setPen(pen)
        painter.drawLine(QPointF(0.5, 0), QPointF(0.5, self.height()))
        painter.end()


class FrameWindow(QMainWindow):
    """The window shell. Panels are set with set_panels(); the owner wires the rest."""

    sidebar_toggled = Signal(bool)
    """True when visible (in its column or floating)."""
    pin_changed = Signal(bool, bool)
    """(pinned, can pin): for the pin on the sidebar. A pinned sidebar can always be unpinned;
    an unpinned one cannot be pinned while the window is narrower than AUTO_HIDE_WIDTH."""

    def __init__(self, versions: str) -> None:
        super().__init__()
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setMinimumSize(min_size(None))
        self.setMouseTracking(True)
        root = QWidget()
        root.setObjectName("window")
        root.setMouseTracking(True)
        self.topbar = TopBar(self, versions)
        self.columns = ResettableSplitter(Qt.Orientation.Horizontal)
        self.columns.setHandleWidth(HANDLE)
        self.columns.setChildrenCollapsible(False)
        self.cmdbar = CommandBar()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.topbar)
        layout.addWidget(self.columns, 1)
        layout.addWidget(self.cmdbar)
        self.setCentralWidget(root)
        self._pinned = True
        """Pinned: the sidebar takes a column while the window is wide enough. Unpinned (or a
        narrow window): it opens over the centre column and takes none."""
        self._auto_hidden = False
        """The pinned sidebar was open when the window became too narrow for it: it opens in
        its column again when the window is wide enough."""
        self._sidebar_shown = True
        """The sidebar's column: shown, or the state it is moving to while it opens or
        closes."""
        self._float_open = False
        """The floating sidebar: open, or the state it is moving to."""
        self._sidebar_width = SIDEBAR[1]
        """Width the sidebar opens to: the one it had when it was last hidden."""
        self._sidebar_motion = QVariantAnimation(self)
        self._sidebar_motion.setEasingCurve(motion.IN_OUT)
        self._sidebar_motion.valueChanged.connect(self._sidebar_frame)
        self._sidebar_motion.finished.connect(self._sidebar_settled)
        self._cover = SlideCover(self.columns, root)
        self._float = QWidget(root)  # not in the splitter: it lies over the centre column
        self._float.setObjectName("sidebarfloat")
        self._float_layout = QVBoxLayout(self._float)
        self._float_layout.setContentsMargins(0, 0, 0, 0)
        self._float.hide()
        self._shadow = SidebarShadow(root)
        self._float_x = 0
        """Left end of the floating sidebar: 0 open, minus its width and shadow closed."""
        self._float_motion = QVariantAnimation(self)
        self._float_motion.setEasingCurve(motion.IN_OUT)
        self._float_motion.valueChanged.connect(self._float_frame)
        self._float_motion.finished.connect(self._float_settled)
        self.columns.reset_requested.connect(self._reset_column)
        self.columns.splitterMoved.connect(self._column_moved)
        self.topbar.sidebar_button.clicked.connect(self.toggle_sidebar)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)  # resize grips at the frameless border
        self.native_event_hooks: list[Callable[[bytes, int], None]] = []
        """Called with (event type, message) for every native event (port changes, system
        settings)."""

        self._watched_screen: QScreen | None = None

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        round_corners(self)
        if self._watched_screen is None:  # first show: the native window exists from now on
            handle = self.windowHandle()
            handle.screenChanged.connect(self._watch_screen)
            self._watch_screen(handle.screen())

    def _watch_screen(self, screen: QScreen | None) -> None:
        """Follow the screen the window is on: the minimum size depends on its free area. Moving
        to a larger screen only relaxes the minimum; the window keeps its size."""
        if self._watched_screen is not None:
            with contextlib.suppress(RuntimeError, TypeError):
                self._watched_screen.availableGeometryChanged.disconnect(self._fit_minimum)
        self._watched_screen = screen
        if screen is not None:
            screen.availableGeometryChanged.connect(self._fit_minimum)
        self._fit_minimum()

    def _fit_minimum(self) -> None:
        screen = self._watched_screen
        self.setMinimumSize(min_size(screen.availableGeometry().size() if screen else None))

    def place(self, geometry: QByteArray | None) -> None:
        """Restore a saved geometry, or size and centre the window for a first start. Either
        way the window ends up inside the available area of its screen when it fits there:
        restoreGeometry() moves a window back onto the screen but never shrinks it."""
        if geometry is not None and self.restoreGeometry(geometry):
            screen = self.screen()
            area = screen.availableGeometry()
            self.setMinimumSize(min_size(area.size()))
            frame = self.geometry()
            if frame.width() > area.width() or frame.height() > area.height():
                size = frame.size().boundedTo(area.size()).expandedTo(self.minimumSize())
                self.setGeometry(fit_inside(QRect(frame.topLeft(), size), area))
            return
        area = self.screen().availableGeometry()
        self.setMinimumSize(min_size(area.size()))
        size = first_size(area.size()).expandedTo(self.minimumSize())
        frame = QRect(QPoint(0, 0), size)
        frame.moveCenter(area.center())
        self.setGeometry(frame)

    def set_panels(self, sidebar: QWidget, center: QWidget, right: QWidget) -> None:
        """`sidebar` is held in the first column (self.sidebar) while it is pinned, and in
        the floating container over the centre column otherwise."""
        self.panel, self.center, self.right = sidebar, center, right
        self.sidebar = QWidget()
        self._dock_layout = QVBoxLayout(self.sidebar)
        self._dock_layout.setContentsMargins(0, 0, 0, 0)
        self._dock_layout.addWidget(sidebar)
        for widget in (self.sidebar, center, right):
            self.columns.addWidget(widget)
        self.sidebar.setMinimumWidth(SIDEBAR[0])
        self.sidebar.setMaximumWidth(SIDEBAR[2])
        right.setMinimumWidth(RIGHT[0])
        right.setMaximumWidth(RIGHT[2])
        center.setMinimumWidth(CENTER_MIN)  # the side panels cannot squeeze the table
        self.columns.setStretchFactor(1, 1)
        self.reset_columns()

    def reset_columns(self) -> None:
        total = max(self.columns.width(), PREFERRED_MIN.width())
        self.columns.setSizes([SIDEBAR[1], total - SIDEBAR[1] - RIGHT[1], RIGHT[1]])

    def _reset_column(self, handle_index: int) -> None:
        sizes = self.columns.sizes()
        if handle_index == 1:
            sizes[1] += sizes[0] - SIDEBAR[1]
            sizes[0] = SIDEBAR[1]
        else:
            sizes[1] += sizes[2] - RIGHT[1]
            sizes[2] = RIGHT[1]
        self.columns.setSizes(sizes)

    @property
    def sidebar_visible(self) -> bool:
        """Shown or to be shown, in its column or floating: the state the sidebar is in or
        moving to, not isVisible(), which is False for every widget until the window is shown
        (the layout is restored before that)."""
        return self._sidebar_shown or self._float_open

    @property
    def sidebar_pinned(self) -> bool:
        return self._pinned

    @property
    def sidebar_open_when_pinned(self) -> bool:
        """The pinned sidebar's column is open, or opens again when the window is wide
        enough: what is stored for the next start."""
        return self._sidebar_shown or self._auto_hidden

    def _narrow(self) -> bool:
        return self.width() < AUTO_HIDE_WIDTH

    def screen_fits_sidebar(self) -> bool:
        """The screen has room for a window wide enough for the sidebar's column: a first
        start pins the sidebar."""
        return self.screen().availableGeometry().width() >= AUTO_HIDE_WIDTH

    def _column_moved(self, _pos: int, index: int) -> None:
        if index == 1 and not self.sidebar.isHidden():  # the sidebar's handle, dragged
            self._sidebar_width = max(self.columns.sizes()[0], SIDEBAR[0])

    def restore_sidebar(
        self, pinned: bool, open_when_pinned: bool, width: int | None = None
    ) -> None:
        """The stored state, before the window is shown; `width` the stored width of the
        sidebar's column (the splitter's sizes are not reliable before the window is shown).
        A floating sidebar starts closed."""
        if width is not None:
            self._sidebar_width = min(max(width, SIDEBAR[0]), SIDEBAR[2])
        self._pinned = pinned
        self._float_open = False
        self._set_sidebar(pinned and open_when_pinned)

    def column_sizes(self) -> list[int]:
        """The column widths to save: the sidebar's is the width it opens to while it is
        hidden, and the one it moves to while it opens or closes."""
        self.settle_sidebar()
        sizes = self.columns.sizes()
        if not self._sidebar_shown:
            sizes[1] += sizes[0]
            sizes[0] = self._sidebar_width
            sizes[1] -= sizes[0]
        return sizes

    def toggle_sidebar(self) -> None:
        """Ctrl+B and the top bar button: the sidebar opens or closes with an animation (from
        where it is when it is moving), in its column when pinned in a window wide enough,
        else over the centre column."""
        self._auto_hidden = False
        if self._pinned and not self._narrow():
            self._set_sidebar(not self._sidebar_shown, animate=True)
        else:
            self._set_float(not self._float_open, animate=True)

    def dismiss_sidebar(self) -> bool:
        """Close the floating sidebar (Esc, a click beside it); False when it is not open."""
        if not self._float_open:
            return False
        self._set_float(False, animate=True)
        return True

    def set_pinned(self, pinned: bool) -> None:
        """The pin on the sidebar. Pinning moves the open sidebar into its column; unpinning
        leaves it open where it is, now over the centre column (which takes the room)."""
        if pinned != self._pinned and not (pinned and self._narrow()):
            self._pinned = pinned
            self._auto_hidden = False
            self.settle_sidebar()
            if pinned:
                self._set_float(False)
                self._set_sidebar(True)
            else:
                shown = self._sidebar_shown
                self._set_sidebar(False)
                self._set_float(shown)
        self._sync_sidebar_controls()

    def settle_sidebar(self) -> None:
        """End an opening or closing sidebar at its target state."""
        if self._sidebar_motion.state() == QVariantAnimation.State.Running:
            self._sidebar_motion.stop()
            self._sidebar_settled()

    def _set_sidebar(self, show: bool, *, animate: bool = False, remember: bool = True) -> None:
        """remember: take the column's width as the one it opens to (and floats at); not when
        a narrowing window folds it, which has squeezed the column first."""
        moving = self._sidebar_motion.state() == QVariantAnimation.State.Running
        shown = not show and self._sidebar_shown and not moving and not self.sidebar.isHidden()
        if shown and remember:
            self._sidebar_width = max(self.columns.sizes()[0], SIDEBAR[0])
        if show:
            self._hold_panel(floating=False)
        self._sidebar_shown = show
        self._sync_sidebar_controls()
        ms = motion.duration(motion.SLOW)
        if not animate or ms == 0 or not self.isVisible():
            self._sidebar_motion.stop()
            self._sidebar_settled()
        else:
            if not moving:
                self._cover_columns()
            opened = self._sidebar_width + HANDLE
            start, end = self._cover.edge, opened if show else 0
            self._sidebar_motion.stop()
            self._sidebar_motion.setStartValue(start)
            self._sidebar_motion.setEndValue(end)
            # turned back halfway: only the rest of the way, at the same speed
            self._sidebar_motion.setDuration(max(1, round(ms * abs(end - start) / opened)))
            self._sidebar_motion.start()
        self.sidebar_toggled.emit(self.sidebar_visible)

    def _sync_sidebar_controls(self) -> None:
        visible = self.sidebar_visible
        self.topbar.sidebar_button.setToolTip(
            tr("Hide sidebar (Ctrl+B)") if visible else tr("Show sidebar (Ctrl+B)")
        )
        self.pin_changed.emit(self._pinned, not self._narrow())

    def _hold_panel(self, *, floating: bool) -> None:
        """The sidebar panel into the floating container or back into its column."""
        layout = self._float_layout if floating else self._dock_layout
        if self.panel.parentWidget() is not layout.parentWidget():
            layout.addWidget(self.panel)
            self.panel.show()

    # ---- the floating sidebar -----------------------------------------------------------

    def _set_float(self, show: bool, *, animate: bool = False) -> None:
        if show:
            self._hold_panel(floating=True)
        closed = -(self._sidebar_width + FLOAT_SHADOW)
        if show and not self._float.isVisible():
            self._float_x = closed
            self._float.show()
            self._shadow.show()
        self._float.raise_()
        self._shadow.raise_()
        self._float_open = show
        self._sync_sidebar_controls()
        ms = motion.duration(motion.SLOW)
        end = 0 if show else closed
        self._float_motion.stop()
        if not animate or ms == 0 or not self.isVisible():
            self._float_frame(end)
            self._float_settled()
        else:
            start = self._float_x
            self._float_motion.setStartValue(start)
            self._float_motion.setEndValue(end)
            self._float_motion.setDuration(max(1, round(ms * abs(end - start) / -closed)))
            self._float_motion.start()
        self.sidebar_toggled.emit(self.sidebar_visible)

    def _float_frame(self, x: object) -> None:
        self._float_x = int(x) if isinstance(x, (int, float)) else 0
        self._place_float()

    def _place_float(self) -> None:
        """Over the columns' left end, as high as they are; moved left while it slides."""
        area = self.columns.geometry()
        width = self._sidebar_width
        left = area.left() + self._float_x
        self._float.setGeometry(left, area.top(), width, area.height())
        self._shadow.setGeometry(left + width, area.top(), FLOAT_SHADOW, area.height())

    def _float_settled(self) -> None:
        if not self._float_open:
            self._float.hide()
            self._shadow.hide()

    def set_float_colors(self, line: str, shadow: QColor) -> None:
        self._shadow.line = QColor(line)
        self._shadow.shadow = shadow
        self._shadow.update()

    def _cover_columns(self) -> None:
        """Take the pictures of SlideCover with the sidebar hidden under it (the centre at its
        widest) and lay the cover over the sidebar and centre columns."""
        cover, sidebar = self._cover, self.sidebar
        height = self.columns.height()
        cover.edge = 0 if sidebar.isHidden() else self.columns.sizes()[0] + HANDLE
        sidebar.resize(self._sidebar_width, height)
        cover.sidebar = sidebar.grab()
        sidebar.hide()
        # the centre at its new width now, not when the posted layout events come
        self.columns.refresh()
        QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest.value)
        cover.center = self.center.grab()
        origin = self.columns.geometry().topLeft()
        cover.setGeometry(origin.x(), origin.y(), self.center.geometry().right() + 1, height)
        cover.raise_()
        cover.show()

    def _sidebar_frame(self, edge: object) -> None:
        self._cover.edge = int(edge) if isinstance(edge, (int, float)) else 0
        self._cover.update()

    def _sidebar_settled(self) -> None:
        """The columns as the sidebar's state says, the cover gone."""
        cover = self._cover
        cover.hide()
        cover.sidebar = cover.center = QPixmap()
        cover.edge = 0
        if self._sidebar_shown == self.sidebar.isHidden():
            self.sidebar.setVisible(self._sidebar_shown)
            if self._sidebar_shown:
                sizes = self.columns.sizes()
                rest = sum(sizes) - self._sidebar_width - sizes[2]
                self.columns.setSizes([self._sidebar_width, rest, sizes[2]])

    def resizeEvent(self, event: QResizeEvent) -> None:
        self.settle_sidebar()  # the pictures are of the old size
        super().resizeEvent(event)
        if self._pinned:
            if self._narrow():
                if self._sidebar_shown:  # no room for its column: back when there is
                    self._auto_hidden = True
                    self._set_sidebar(False, remember=False)
            elif self._auto_hidden or self._float_open:  # room again: into its column
                self._auto_hidden = False
                self._set_float(False)
                self._set_sidebar(True)
        if self._float.isVisible():
            self._place_float()
        self._sync_sidebar_controls()

    def changeEvent(self, event: QEvent) -> None:
        if event.type() == QEvent.Type.WindowStateChange:
            self.topbar.update_max_icon()
        elif event.type() == QEvent.Type.ActivationChange:
            self.topbar.paint_icons()
        super().changeEvent(event)

    def nativeEvent(
        self, eventType: QByteArray | bytes | bytearray | memoryview, message: int, /
    ) -> tuple[bool, int]:
        if self.native_event_hooks:
            kind = bytes(eventType.data() if isinstance(eventType, QByteArray) else eventType)
            for hook in self.native_event_hooks:
                hook(kind, int(message))
        return False, 0

    # ---- resizing a frameless window from its border ----------------------------------

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        # every event of the application passes here: the type first, it is the cheapest
        if event.type() not in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress):
            return False
        if (
            event.type() == QEvent.Type.MouseButtonPress
            and self._float_open
            and isinstance(watched, QWidget)
            and watched.window() is self
            and isinstance(event, QMouseEvent)
        ):
            self._press_beside_float(event.globalPosition().toPoint())
        if not isinstance(watched, QWidget) or watched.window() is not self or self.isMaximized():
            return False
        if event.type() == QEvent.Type.MouseMove and isinstance(event, QMouseEvent):
            if event.buttons() == Qt.MouseButton.NoButton:
                edges = self._edges(self.mapFromGlobal(event.globalPosition().toPoint()))
                self._set_cursor(edges)
        elif event.type() == QEvent.Type.MouseButtonPress and isinstance(event, QMouseEvent):
            edges = self._edges(self.mapFromGlobal(event.globalPosition().toPoint()))
            if edges and event.button() == Qt.MouseButton.LeftButton:
                self.windowHandle().startSystemResize(edges)
                return True
        return False

    def _press_beside_float(self, where: QPoint) -> None:
        """A press anywhere in the window but on the floating sidebar closes it; the press
        still goes where it was aimed. The top bar's sidebar button toggles it itself."""
        for widget in (self._float, self.topbar.sidebar_button):
            if widget.rect().contains(widget.mapFromGlobal(where)):
                return
        self._set_float(False, animate=True)

    def _edges(self, pos: QPoint) -> Qt.Edge:
        edges = Qt.Edge(0)
        if pos.x() <= EDGE:
            edges |= Qt.Edge.LeftEdge
        elif pos.x() >= self.width() - EDGE:
            edges |= Qt.Edge.RightEdge
        if pos.y() <= EDGE:
            edges |= Qt.Edge.TopEdge
        elif pos.y() >= self.height() - EDGE:
            edges |= Qt.Edge.BottomEdge
        return edges

    def _set_cursor(self, edges: Qt.Edge) -> None:
        horizontal = bool(edges & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge))
        vertical = bool(edges & (Qt.Edge.TopEdge | Qt.Edge.BottomEdge))
        if horizontal and vertical:
            main = bool(edges & Qt.Edge.LeftEdge) == bool(edges & Qt.Edge.TopEdge)
            shape = Qt.CursorShape.SizeFDiagCursor if main else Qt.CursorShape.SizeBDiagCursor
        elif horizontal:
            shape = Qt.CursorShape.SizeHorCursor
        elif vertical:
            shape = Qt.CursorShape.SizeVerCursor
        else:
            self.unsetCursor()
            return
        self.setCursor(shape)
