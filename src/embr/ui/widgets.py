"""Small building blocks styled by theme.style_sheet() through dynamic properties."""

import html
import math
from collections.abc import Callable

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QEvent,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QPoint,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QEnterEvent,
    QHelpEvent,
    QIcon,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QResizeEvent,
    QValidator,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionButton,
    QStyleOptionComboBox,
    QStyleOptionViewItem,
    QStylePainter,
    QTableWidget,
    QToolTip,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from embr.core.storage.names import FORBIDDEN, clean_name, invalid_characters
from embr.i18n import tr
from embr.ui import motion


class NameValidator(QValidator):
    """Drops every character a project, group or firmware name cannot contain
    (storage.names) as it is typed or pasted; the rest of a pasted text stays."""

    def validate(self, text: str, pos: int) -> tuple[QValidator.State, str, int]:
        if not invalid_characters(text):
            return QValidator.State.Acceptable, text, pos
        kept = "".join(c for c in text if not invalid_characters(c))
        pos -= len(_bad_in(text[:pos]))
        return QValidator.State.Acceptable, kept, max(pos, 0)


def _bad_in(text: str) -> str:
    """Every character of `text` a name cannot contain, repeats included."""
    return "".join(c for c in text if invalid_characters(c))


def name_rule() -> str:
    """The hover text of a name field: which characters a name cannot contain."""
    shown = " ".join(FORBIDDEN)
    return tr(f"A name cannot contain {shown}")


def limit_name(edit: QLineEdit, *, clean: bool = False) -> QLineEdit:
    """`edit` takes a project, group or firmware name: characters a name cannot contain
    are dropped as they are typed or pasted, and its hover text (after any it has) says
    which. clean=True also replaces them in the text already there with "_" (a dialog's
    proposed name, which may come from an older name); a field showing a stored name
    leaves it as it is until it is edited."""
    edit.setValidator(NameValidator(edit))
    tip = edit.toolTip()
    edit.setToolTip(f"{tip}\n{name_rule()}" if tip else name_rule())
    if clean:
        edit.setText(clean_name(edit.text()))
    return edit


def restyle(widget: QWidget) -> None:
    """Re-apply the style sheet after a dynamic property changed."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)


def set_prop(widget: QWidget, name: str, value: str) -> None:
    if widget.property(name) != value:
        widget.setProperty(name, value)
        restyle(widget)


def plain_table(table: QTableWidget, row_px: int) -> None:
    """The look of the workspace tables (entries, versions): no row header, no grid, one line
    per row, no selection or item editing (cells hold their own fields), a context menu,
    rows of `row_px`, left-aligned header sections the user can drag."""
    table.verticalHeader().hide()
    table.setShowGrid(False)
    table.setWordWrap(False)  # one line per row; long text is elided
    table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    table.verticalHeader().setDefaultSectionSize(row_px)
    table.setItemDelegate(CellDelegate(table))
    table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    header = table.horizontalHeader()
    header.setHighlightSections(False)
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)


def label(
    text: str = "",
    *,
    tone: str | None = None,
    mono: bool = False,
    elide: bool = False,
    wrap: bool = False,
) -> QLabel:
    """`tone`: "2" / "3" for secondary / tertiary text, "bad" for errors."""
    widget = QLabel(text)
    # plain unless a caller opts in: names and paths may contain "<", "&" (a project named
    # "<b>x</b>" must show as typed)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if tone:
        widget.setProperty("tone", tone)
    if mono:
        widget.setProperty("mono", "1")
    widget.setWordWrap(wrap)
    widget.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
    if elide:
        widget.setMinimumWidth(0)
    return widget


class ElidedLabel(QLabel):
    """One line that ends in "…" when it does not fit; the full text is the tooltip."""

    def __init__(
        self, text: str = "", mode: Qt.TextElideMode = Qt.TextElideMode.ElideRight
    ) -> None:
        super().__init__()
        self._full = ""
        self._mode = mode
        self.setMinimumWidth(1)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.set_full_text(text)

    def set_full_text(self, text: str) -> None:
        self._full = text
        self.setToolTip(plain_tooltip(text))
        self._elide()

    def full_text(self) -> str:
        return self._full

    def minimumSizeHint(self) -> QSize:
        return QSize(1, super().minimumSizeHint().height())

    def sizeHint(self) -> QSize:
        return QSize(
            self.fontMetrics().horizontalAdvance(self._full) + 2, super().sizeHint().height()
        )

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        width = max(self.width(), 1)
        self.setText(self.fontMetrics().elidedText(self._full, self._mode, width))


class CellDelegate(QStyledItemDelegate):
    """The item cells of the workspace tables: a cell whose text is cut off shows it whole as
    its tooltip, unless the item has a tooltip of its own."""

    def helpEvent(
        self,
        event: QHelpEvent,
        view: QAbstractItemView,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> bool:
        if event.type() != QEvent.Type.ToolTip or index.data(Qt.ItemDataRole.ToolTipRole):
            return super().helpEvent(event, view, option, index)
        text = index.data(Qt.ItemDataRole.DisplayRole)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        style = view.style()
        area = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, view)
        # the style's own text margin, as when it draws the text
        margin = style.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, None, view) + 1
        metrics = opt.fontMetrics  # pyright: ignore[reportAttributeAccessIssue]
        if isinstance(text, str) and metrics.horizontalAdvance(text) > area.width() - 2 * margin:
            QToolTip.showText(event.globalPos(), plain_tooltip(text), view)
        else:
            QToolTip.hideText()
        return True


class _CutTips(QObject):
    """See tip_when_cut()."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() != QEvent.Type.ToolTip or not isinstance(watched, QLineEdit):
            return False
        text = watched.text()
        room = watched.contentsRect().width() - 2 * FIELD_TEXT_MARGIN
        if not text or watched.fontMetrics().horizontalAdvance(text) <= room:
            return False  # the field's own tooltip, if any
        own = watched.toolTip()
        shown = "\n\n".join(part for part in (text, own) if part)
        if isinstance(event, QHelpEvent):
            QToolTip.showText(event.globalPos(), plain_tooltip(shown), watched)
        return True


FIELD_TEXT_MARGIN = 4
"""What a line edit leaves on either side of its text (QLineEdit's own margin and the frame
of a cell field)."""
_cut_tips: _CutTips | None = None


def tip_when_cut(edit: QLineEdit) -> None:
    """While `edit`'s text does not fit in it, its tooltip shows the whole text, followed by
    the field's own tooltip."""
    global _cut_tips
    if _cut_tips is None:
        _cut_tips = _CutTips()
    edit.installEventFilter(_cut_tips)


def plain_tooltip(text: str) -> str:
    """A tooltip that shows `text` as typed (Qt renders tooltips that look like HTML as
    rich text)."""
    return f"<qt>{html.escape(text)}</qt>" if "<" in text or "&" in text else text


def elided(
    text: str, *, tone: str | None = None, mono: bool = False, middle: bool = False
) -> ElidedLabel:
    mode = Qt.TextElideMode.ElideMiddle if middle else Qt.TextElideMode.ElideRight
    widget = ElidedLabel(text, mode)
    if tone:
        widget.setProperty("tone", tone)
    if mono:
        widget.setProperty("mono", "1")
    return widget


def tag(text: str, kind: str) -> QLabel:
    """Small coloured status label; kind: ok, warn, bad, info, gray. `text` goes through
    tr(), so tag texts can come from N_() constants."""
    widget = QLabel(tr(text))
    widget.setProperty("tag", kind)
    widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
    widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return widget


def button(text: str, kind: str | None = None, *, tooltip: str = "") -> QPushButton:
    """kind: None (plain), ibtn, primary, danger, newbtn, tab, addrow, danger-small,
    accent-small."""
    widget = QPushButton(text)
    if kind:
        widget.setProperty("kind", kind)
    if tooltip:
        widget.setToolTip(tooltip)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    return widget


def small[W: QWidget](widget: W) -> W:
    """Secondary text a size smaller (notes and remarks under a field)."""
    widget.setProperty("size", "small")
    if widget.testAttribute(Qt.WidgetAttribute.WA_WState_Polished):
        restyle(widget)
    return widget


def field_caption(title: str) -> QLabel:
    """Caption in the left column of a two-column form, level with the field's top."""
    caption = label(title, tone="3")
    caption.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    return caption


def browse_row(field: QWidget, kind: str | None = None) -> tuple[QHBoxLayout, QPushButton]:
    """`field` stretched beside a "Browse…" button (`kind` as for button()), for path
    inputs; the caller connects the button."""
    browse = button(tr("Browse…"), kind)
    row = QHBoxLayout()
    row.setSpacing(6)
    row.addWidget(field, 1)
    row.addWidget(browse)
    return row, browse


def warning_label(text: str) -> QLabel:
    """Wrapped text in the warning hint style (as above the Flash button)."""
    widget = label(text, wrap=True)
    widget.setProperty("hint", "warn")
    widget.setContentsMargins(9, 7, 9, 7)  # not padding: see connection.HintLabel
    return widget


def titled_box(title: str, spacing: int = 0) -> tuple[QFrame, QVBoxLayout]:
    """A framed box (at most 640 px wide) headed by `title`; its content goes into the
    returned layout, `spacing` apart."""
    frame = QFrame()
    frame.setObjectName("box")
    frame.setMaximumWidth(640)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(0, 0, 0, 8)
    layout.setSpacing(spacing)
    head = QLabel(title)
    head.setObjectName("boxhead")
    layout.addWidget(head)
    return frame, layout


class ClickRow(QFrame):
    """A framed row (theme: #rec) that reacts to a press anywhere on it."""

    pressed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("rec")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.pressed.emit()


def clear_layout(layout: QLayout) -> None:
    """Remove and delete every item of a layout (nested layouts included)."""
    while layout.count():
        item = layout.takeAt(0)
        if item is None:
            break
        child = item.widget()
        if child is not None:
            child.deleteLater()
        nested = item.layout()
        if nested is not None:
            clear_layout(nested)


class _MenuItem(QLabel):
    """Body of danger_action(): looks like a menu item, triggers its action on release."""

    def __init__(self, text: str, action: QWidgetAction, menu: QMenu) -> None:
        super().__init__(text)
        self._action = action
        self._menu = menu
        self.setProperty("menuitem", "danger")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def mouseReleaseEvent(self, ev: QMouseEvent) -> None:
        if ev.button() == Qt.MouseButton.LeftButton:
            self._menu.close()
            self._action.trigger()


def danger_action(menu: QMenu, text: str, slot: Callable[[], None]) -> QWidgetAction:
    """A menu item drawn in the danger colour (Delete…). Qt style sheets cannot colour one
    QAction, so the item is a label in a QWidgetAction; Enter on it triggers it as well."""
    action = QWidgetAction(menu)
    action.setDefaultWidget(_MenuItem(text, action, menu))
    action.triggered.connect(slot)
    menu.addAction(action)
    return action


class Switch(QAbstractButton):
    """An on/off switch (a checkable button drawn as a track with a knob). Colours come from
    set_colors() (the palette); toggled() as for any checkable button."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._on, self._off, self._knob, self._dim = "#c8582f", "#d9dde3", "#ffffff", "#8a92a0"
        self._position = 0.0
        """0 off .. 1 on: where the knob is drawn (slides after a toggle)."""
        self._slide = QVariantAnimation(self)
        self._slide.setEasingCurve(motion.OUT)
        self._slide.valueChanged.connect(self._slid)
        self.toggled.connect(self._toggled)

    def _toggled(self, checked: bool) -> None:
        end = 1.0 if checked else 0.0
        self._slide.stop()
        length = motion.duration(motion.BASE) if self.isVisible() else 0
        if length:
            self._slide.setStartValue(self._position)
            self._slide.setEndValue(end)
            self._slide.setDuration(length)
            self._slide.start()
        else:
            self._slid(end)

    def _slid(self, value: object) -> None:
        self._position = float(value)  # pyright: ignore[reportArgumentType]
        self.update()

    def set_colors(self, on: str, off: str, knob: str, disabled: str) -> None:
        self._on, self._off, self._knob, self._dim = on, off, knob, disabled
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(30, 16)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        if not self.isEnabled():  # off as well as on: a disabled switch looks unavailable
            painter.setOpacity(0.5)
        track = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        on = QColor(self._on if self.isEnabled() else self._dim)
        off = QColor(self._off)
        if self._slide.state() != QVariantAnimation.State.Running:
            # setChecked() with signals blocked (a stored setting shown silently) skips
            # _toggled; the knob then follows the checked state itself
            self._position = 1.0 if self.isChecked() else 0.0
        t = self._position
        color = QColor.fromRgbF(
            off.redF() + (on.redF() - off.redF()) * t,
            off.greenF() + (on.greenF() - off.greenF()) * t,
            off.blueF() + (on.blueF() - off.blueF()) * t,
        )
        painter.setBrush(color)
        painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)
        size = track.height() - 4
        left, right = track.left() + 2, track.right() - 2 - size
        x = left + (right - left) * t
        painter.setBrush(QColor(self._knob))
        painter.drawEllipse(QRectF(x, track.top() + 2, size, size))
        painter.end()


class IconLabel(QLabel):
    """A QIcon drawn at `size` logical pixels by the widget itself, so the picture for the
    screen's pixel ratio is used (a pixmap set on a QLabel is the one for the ratio it was
    asked at, blurred on a screen scaled otherwise). Disabled draws the icon's disabled
    mode."""

    def __init__(self, size: int = 16) -> None:
        super().__init__()
        self._icon = QIcon()
        self._size = size
        self.setFixedSize(size, size)

    def set_icon(self, icon: QIcon) -> None:
        self._icon = icon
        self.update()

    def icon(self) -> QIcon:
        return self._icon

    def paintEvent(self, event: QPaintEvent) -> None:
        if self._icon.isNull():
            return
        painter = QPainter(self)
        mode = QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled
        self._icon.paint(painter, self.rect(), Qt.AlignmentFlag.AlignCenter, mode)
        painter.end()


class HelpMark(IconLabel):
    """A help icon with its explanation as the tooltip, shown as soon as the mouse is over
    it: an ordinary tooltip waits until the mouse has rested for a while, and each small
    movement starts the wait again, which on a small icon takes long."""

    def __init__(self) -> None:
        super().__init__(14)

    def enterEvent(self, event: QEnterEvent) -> None:
        super().enterEvent(event)
        if self.toolTip():
            QToolTip.showText(event.globalPosition().toPoint(), self.toolTip(), self)

    def leaveEvent(self, event: QEvent) -> None:
        super().leaveEvent(event)
        QToolTip.hideText()


class ProgressLine(QWidget):
    """A 4 px progress bar drawn by itself: a track (hidden while idle) and a fill from the
    left. value() / setValue() as QProgressBar's (0..100). set_result() colours the fill
    for the end of a job: "ok", "bad", or "" for the accent. While busy() (a step whose
    length is unknown, such as connecting) a short segment runs back and forth instead."""

    HEIGHT = 4

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._value = 0
        self._shown = 0.0
        """The fill as drawn, which follows _value (animated while animations play)."""
        self._result = ""
        self._idle = True
        self._busy = False
        self._phase = 0.0
        self._colors = {"track": "#F0EEEB", "fill": "#C8582F", "ok": "#2E8B57", "bad": "#C4314B"}
        self._follow = QVariantAnimation(self)
        self._follow.setEasingCurve(QEasingCurve.Type.Linear)
        self._follow.valueChanged.connect(self._moved)
        self._sweep = QVariantAnimation(self)
        self._sweep.setStartValue(0.0)
        self._sweep.setEndValue(1.0)
        self._sweep.setDuration(SWEEP_MS)
        self._sweep.setLoopCount(-1)
        self._sweep.setEasingCurve(QEasingCurve.Type.Linear)  # eased per trip in paintEvent
        self._sweep.valueChanged.connect(self._swept)
        self._opacity = 1.0
        self._keep = QTimer(self)
        self._keep.setSingleShot(True)
        self._keep.timeout.connect(self._fade_result)
        self._fade = QVariantAnimation(self)
        self._fade.setStartValue(1.0)
        self._fade.setEndValue(0.0)
        self._fade.setEasingCurve(motion.IN)
        self._fade.valueChanged.connect(self._dim)
        self._fade.finished.connect(self._faded)

    def set_colors(self, track: str, fill: str, ok: str, bad: str) -> None:
        self._colors = {"track": track, "fill": fill, "ok": ok, "bad": bad}
        self.update()

    def value(self) -> int:
        return self._value

    def setValue(self, value: int) -> None:
        value = max(0, min(100, value))
        if value == self._value and not self._idle:
            return
        self._value = value
        self._idle = False
        length = motion.duration(motion.BASE)
        self._follow.stop()
        if length and value > self._shown:
            self._follow.setStartValue(self._shown)
            self._follow.setEndValue(float(value))
            self._follow.setDuration(length)
            self._follow.start()
        else:
            self._shown = float(value)
            self.update()

    def set_idle(self, idle: bool) -> None:
        """Idle: the track is not drawn (its place is kept)."""
        self._idle = idle
        self.update()

    def set_result(self, result: str) -> None:
        """Colour the fill for the end of a job. "ok" fades away after RESULT_KEEP_MS; "bad"
        stays until the next job."""
        self._result = result
        self._fade.stop()
        self._keep.stop()
        self._opacity = 1.0
        if result == "ok":
            self._keep.start(RESULT_KEEP_MS)
        self.update()

    def _fade_result(self) -> None:
        length = motion.fade(motion.SLOW)
        if length <= 0 or not self.isVisible():
            self._faded()
            return
        self._fade.setDuration(length)
        self._fade.start()

    def _faded(self) -> None:
        self._opacity = 1.0
        self._result = ""
        self._idle = True
        self.update()

    def _dim(self, value: object) -> None:
        self._opacity = float(value)  # pyright: ignore[reportArgumentType]
        self.update()

    def set_busy(self, busy: bool) -> None:
        if busy == self._busy:
            return
        self._busy = busy
        if busy and motion.enabled():
            self._sweep.start()
        else:
            self._sweep.stop()
        self.update()

    def busy(self) -> bool:
        return self._busy

    def _moved(self, value: object) -> None:
        self._shown = float(value)  # pyright: ignore[reportArgumentType]
        self.update()

    def _swept(self, value: object) -> None:
        self._phase = float(value)  # pyright: ignore[reportArgumentType]
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        radius = self.height() / 2
        whole = QRectF(self.rect())
        painter.setOpacity(self._opacity)
        if not self._idle or self._busy:
            painter.setBrush(QColor(self._colors["track"]))
            painter.drawRoundedRect(whole, radius, radius)
        painter.setBrush(QColor(self._colors.get(self._result, self._colors["fill"])))
        sweeping = self._sweep.state() == QAbstractAnimation.State.Running
        if self._busy and sweeping:  # animations off: the track alone
            width = whole.width() * 0.3
            trip = 1 - abs(1 - 2 * self._phase)  # there and back
            eased = QEasingCurve(motion.IN_OUT).valueForProgress(trip)
            x = (whole.width() - width) * eased
            painter.drawRoundedRect(QRectF(x, 0, width, whole.height()), radius, radius)
        elif not self._busy and not self._idle and self._shown > 0:
            width = whole.width() * self._shown / 100
            painter.drawRoundedRect(QRectF(0, 0, width, whole.height()), radius, radius)
        painter.end()


SWEEP_MS = 1200
"""One trip of the busy segment there and back."""
RESULT_KEEP_MS = 2000
"""How long a successful end stays coloured before it fades."""


class Segmented(QWidget):
    """A segmented control: checkable buttons (kind "segment") on a sunken track, the
    checked one under a raised thumb that slides between them. `group` is a QButtonGroup of
    the buttons (exclusive), so callers use it as they would any button group."""

    def __init__(self) -> None:
        super().__init__()
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(3, 3, 3, 3)
        self._layout.setSpacing(0)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._colors = ("#F0EEEB", "#FFFFFF", "#DAD7D2")
        self._thumb = QRectF()
        self._slide = QVariantAnimation(self)
        self._slide.setEasingCurve(motion.OUT)
        self._slide.valueChanged.connect(self._moved)
        self.group.idToggled.connect(self._toggled)

    def add(self, text: str, index: int) -> QPushButton:
        widget = button(text, "segment")
        widget.setCheckable(True)
        self.group.addButton(widget, index)
        self._layout.addWidget(widget)
        return widget

    def set_colors(self, track: str, thumb: str, edge: str) -> None:
        self._colors = (track, thumb, edge)
        self.update()

    def _target(self) -> QRectF:
        checked = self.group.checkedButton()
        if checked is None or checked.isHidden():
            return QRectF()
        return QRectF(checked.geometry())

    def _toggled(self, _index: int, on: bool) -> None:
        if not on:
            return
        target = self._target()
        length = motion.duration(motion.BASE)
        self._slide.stop()
        if length and not self._thumb.isNull() and self.isVisible():
            self._slide.setStartValue(self._thumb)
            self._slide.setEndValue(target)
            self._slide.setDuration(length)
            self._slide.start()
        else:
            self._thumb = target
            self.update()

    def _moved(self, value: object) -> None:
        if isinstance(value, QRectF):
            self._thumb = QRectF(value)
        self.update()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if self._slide.state() != QVariantAnimation.State.Running:
            self._thumb = self._target()

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.LayoutRequest:  # a button shown, hidden or renamed
            result = super().event(event)
            if self._slide.state() != QVariantAnimation.State.Running:
                self._thumb = self._target()
                self.update()
            return result
        return super().event(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        track, thumb, edge = self._colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(track))
        painter.drawRoundedRect(QRectF(self.rect()), 8, 8)
        if not self._thumb.isNull():
            shade = QColor(edge)
            for grow, alpha in ((1.0, 0.55), (2.0, 0.18)):  # a near shadow, two soft rings
                shade.setAlphaF(alpha)
                painter.setBrush(shade)
                painter.drawRoundedRect(
                    self._thumb.adjusted(-grow / 2, -grow / 4, grow / 2, grow), 6 + grow, 6 + grow
                )
            painter.setBrush(QColor(thumb))
            painter.drawRoundedRect(self._thumb, 6, 6)
        painter.end()


class WrapCheckBox(QCheckBox):
    """A check box whose text wraps onto more lines in a narrow column: QCheckBox draws its
    text on one line and cuts it off. The box stays beside the first line; a click anywhere
    on the text toggles it, as on a QCheckBox."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        # QCheckBox's own policy is fixed in height, which keeps it on one line
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def _indent(self) -> int:
        """Where the text starts: the box and the style sheet's spacing."""
        option = QStyleOptionButton()
        self.initStyleOption(option)
        style = self.style()
        box = style.pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth, option, self)
        return box + style.pixelMetric(QStyle.PixelMetric.PM_CheckBoxLabelSpacing, option, self)

    def _text_height(self, width: int) -> int:
        area = QRect(0, 0, max(width - self._indent(), 1), 100_000)
        flags = Qt.TextFlag.TextWordWrap
        return self.fontMetrics().boundingRect(area, flags, self.text()).height()

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return max(self._text_height(width), super().sizeHint().height())

    def sizeHint(self) -> QSize:
        width = self._indent() + self.fontMetrics().horizontalAdvance(self.text()) + 1
        return QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self) -> QSize:
        longest = max(
            (self.fontMetrics().horizontalAdvance(w) for w in self.text().split()), default=0
        )
        width = self._indent() + longest + 1
        return QSize(width, super().minimumSizeHint().height())

    def hitButton(self, pos: QPoint) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QStylePainter(self)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        style = self.style()
        side = style.pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth, option, self)
        line = self.fontMetrics().height()
        option.rect = QRect(0, max((line - side) // 2, 0), side, side)
        painter.drawPrimitive(QStyle.PrimitiveElement.PE_IndicatorCheckBox, option)
        indent = self._indent()
        area = QRect(indent, 0, self.width() - indent, self.height())
        flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap
        painter.drawItemText(
            area,
            int(flags),
            self.palette(),
            self.isEnabled(),
            self.text(),
            QPalette.ColorRole.WindowText,
        )


class ElidedComboBox(QComboBox):
    """A combo box whose shown text ends in "..." when the box is too narrow for it (with a
    style sheet, Qt cuts it off instead); the list shows every item whole."""

    def shown_text(self) -> str:
        """The current text as it fits the box's text field."""
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        field = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox,
            option,
            QStyle.SubControl.SC_ComboBoxEditField,
            self,
        )
        return self.fontMetrics().elidedText(
            option.currentText, Qt.TextElideMode.ElideRight, field.width()
        )

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        option.currentText = self.shown_text()
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)


def show_lines(edit: QPlainTextEdit, lines: int) -> None:
    """Make `edit` exactly `lines` lines of its text tall, measured once the style sheet has
    set its font, padding and border (more lines scroll)."""
    edit.ensurePolished()
    margins = edit.contentsMargins()  # border and padding
    text = lines * edit.fontMetrics().lineSpacing() + 2 * edit.document().documentMargin()
    edit.setFixedHeight(math.ceil(text) + margins.top() + margins.bottom())
