"""Sidebar: search, New menu, project / group / firmware tree with drag and drop."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QMargins,
    QMimeData,
    QModelIndex,
    QPoint,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QContextMenuEvent,
    QDrag,
    QDragMoveEvent,
    QDropEvent,
    QHoverEvent,
    QIcon,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPixmap,
    QRegion,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QTreeWidget,
    QTreeWidgetItem,
    QTreeWidgetItemIterator,
    QVBoxLayout,
    QWidget,
)

from embr.app.library import ARCHIVE_ORIGIN, FirmwareFlag, FirmwareRow, Tree
from embr.app.sorting import SortMode
from embr.core import chipinfo
from embr.core.firmware.model import Source
from embr.i18n import N_, tr
from embr.ui import icons, motion, reorder
from embr.ui.reorder import EDGE, SCROLL_STEP, Block, Colors, Overlay
from embr.ui.theme import LIGHT, R_LG, Palette, caption_font
from embr.ui.widgets import IconLabel, button, elided, label, plain_tooltip, set_prop, tag

MIME = "application/x-embr-firmware"
PLUS = chr(0xFF0B)
"""Full-width plus, as in the UI mock."""
SEARCH_DELAY_MS = 150
"""query_changed is sent once typing has paused this long (each search rebuilds the tree)."""


@dataclass(frozen=True)
class Node:
    """What a tree row stands for."""

    kind: str
    """"header", "project", "group", "firmware", "placeholder", "spare" (the empty row
    at the end)."""
    project_id: str | None = None
    device: str = ""
    firmware_id: str | None = None
    drop: str | None = None
    """Drop target type: "project", "group", "standalone" or None."""


@dataclass
class _Sort:
    """A reorder in progress."""

    project_id: str | None
    """The project whose groups are reordered; None: the projects are (or firmware)."""
    spans: list[Block]
    dragged: int
    grip: int
    """Content y of the mouse within the dragged block when it was picked up."""
    allowed: tuple[int, int]
    """Content y range the mouse may be in for a drop (groups: their own project)."""
    overlay: Overlay
    index: int
    valid: bool = True
    at: QPoint | None = None
    """Last mouse position in the viewport."""
    firmware_id: str | None = None
    """The firmware dragged (blocks are the firmware of its group); None: not a firmware."""
    section: tuple[str | None, str] | None = None
    """The dragged firmware's list: (project id, group) or (None, STANDALONE)."""
    target: QTreeWidgetItem | None = None
    """The row a firmware dragged out of its list is moved to on release."""


FOLD_TALL = 132
"""Rows moving farther than this (a tall block folding) take motion.SLOW, not BASE."""

STANDALONE = "\x00standalone"
"""_Sort.section of the standalone list (not a group name: those cannot hold a NUL)."""


def _tip(row: QWidget, text: str, *labels: QLabel) -> None:
    """The row's tooltip, also on its elided labels: they cover the row and would show their
    own (their full text) instead."""
    row.setToolTip(plain_tooltip(text))
    for each in labels:
        each.setToolTip(plain_tooltip(text))


def chip_name(chip: str | None) -> str:
    return "" if chip is None else chipinfo.display_name(chip)


def chips_text(mcus: tuple[str, ...]) -> str:
    """Sidebar: the MCU label, "multi" for a firmware holding files for several MCUs."""
    if len(mcus) > 1:
        return tr(MULTI)
    return mcus[0] if mcus else ""


MULTI = N_("multi")
NO_MATCHES = N_("(no matches)")

INDENT = 14
"""Tree: indent of groups (and of firmware, whose names line up with group names)."""
PROJECT_ROW, GROUP_ROW, FIRMWARE_ROW, HEADER_ROW, PLACEHOLDER_ROW = 30, 28, 44, 34, 26
"""Row heights."""
SPARE_MIN = FIRMWARE_ROW
"""Height of the spare row at the end when the rows fill the list (a firmware row's)."""
NAME_MIN = 72
"""Firmware rows: below this much room for the name, optional meta gives way."""
CARET = 12


class Row(QWidget):
    """Content of one tree row: caret, label (one or two lines), meta on the right."""

    def __init__(self, indent: int, caret: QIcon | None = None) -> None:
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setAutoFillBackground(False)
        self.caret = IconLabel(CARET)
        if caret is not None:
            self.caret.set_icon(caret)
        self.text = QVBoxLayout()
        self.text.setContentsMargins(0, 0, 0, 0)
        self.text.setSpacing(0)
        self.meta = QHBoxLayout()
        self.meta.setContentsMargins(0, 0, 0, 0)
        self.meta.setSpacing(4)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6 + indent, 4, 8, 4)
        layout.setSpacing(6)
        layout.addWidget(self.caret)
        layout.addLayout(self.text, 1)
        layout.addLayout(self.meta)
        self._optional: list[tuple[int, QWidget]] = []
        """(rank, widget): meta widgets that give way when the row is narrow."""

    def add_optional(self, widget: QWidget, rank: int) -> None:
        """A meta widget, shown in place, that gives way to the name in a narrow sidebar;
        a lower rank is hidden first."""
        self.meta.addWidget(widget)
        self._optional.append((rank, widget))
        self._optional.sort(key=lambda item: item[0])

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if not self._optional:
            return
        layout = self.layout()
        margins = layout.contentsMargins() if layout is not None else QMargins()
        fixed = margins.left() + margins.right() + self.caret.width() + 8
        shown: list[QWidget] = []
        for i in range(self.meta.count()):
            item = self.meta.itemAt(i)
            widget = item.widget() if item is not None else None
            if widget is not None:
                shown.append(widget)
        for _, widget in self._optional:
            widget.setVisible(True)
        for _, widget in self._optional:
            meta = sum(w.sizeHint().width() + 4 for w in shown if not w.isHidden())
            if self.width() - fixed - meta >= NAME_MIN:
                break
            widget.setVisible(False)


class Flashing(QWidget):
    """The "flashing" tag of the firmware being flashed, led by a dot that breathes
    (opacity 0.35 to 1 and back over BREATH_MS) while animations play."""

    BREATH_MS = 1400

    def __init__(self, text: str, color: str) -> None:
        super().__init__()
        self._color = QColor(color)
        self._level = 1.0
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 0, 0)  # room for the dot
        layout.setSpacing(0)
        layout.addWidget(tag(text, "info"))
        self._breath = QVariantAnimation(self)
        self._breath.setStartValue(1.0)
        self._breath.setKeyValueAt(0.5, 0.35)
        self._breath.setEndValue(1.0)
        self._breath.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._breath.setDuration(self.BREATH_MS)
        self._breath.setLoopCount(-1)
        self._breath.valueChanged.connect(self._breathe)
        if motion.enabled():
            self._breath.start()

    def _breathe(self, value: object) -> None:
        self._level = float(value)  # pyright: ignore[reportArgumentType]
        self.update(0, 0, 10, self.height())

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        color = QColor(self._color)
        color.setAlphaF(self._level)
        painter.setBrush(color)
        painter.drawEllipse(QRectF(0, self.height() / 2 - 3, 6, 6))
        painter.end()


QUIET_ROWS = frozenset({"header", "placeholder", "spare"})
"""Rows that do nothing when clicked (the section headers, placeholders and the spare row):
no hover background."""


class FirmwareTree(QTreeWidget):
    """Rows are QTreeWidgetItems carrying a Node, drawn with Row widgets. Dragging a
    firmware row emits move_requested on a valid drop; the tree itself never moves items.
    Files dragged in from Explorer emit files_dropped: on a
    project, group or the standalone header, or on a firmware row. Dragging a project row,
    or a named group row within its project, reorders them (module reorder):
    projects_reordered / groups_reordered on a drop that changes the order. Not while
    `sortable` is off (a search shows part of the list) nor for the groups of a project in
    `read_only`; Esc or a drop outside the allowed area puts everything back. In the manual
    order (`manual`) firmware rows are dragged the same way: within their own list they are
    reordered (firmware_reordered), over another group, project or the standalone area they
    are moved there (move_requested); otherwise, and while searching, a firmware drag is a
    plain drag and drop that can only move."""

    move_requested = Signal(str, object, str)
    """firmware id, project id (None = standalone), group ("" = ungrouped)."""
    files_dropped = Signal(list, object)
    """local paths (list[str]), the Node they were dropped on."""
    menu_requested = Signal(str, QPoint)
    """firmware id, global position: right-click on a firmware row."""
    projects_reordered = Signal(list)
    """project ids (list[str]) in their new order."""
    groups_reordered = Signal(str, list)
    """project id, its group names (list[str]) in their new order."""
    sort_finished = Signal()
    """A reorder ended (dropped or cancelled); the rows may be shown again."""
    firmware_reordered = Signal(list)
    """firmware ids (list[str]) of one group or the standalone list, in their new order."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("tree")
        self.setHeaderHidden(True)
        self.setRootIsDecorated(False)
        self.setIndentation(0)
        self.setUniformRowHeights(False)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._press: QPoint | None = None
        self._current: QTreeWidgetItem | None = None
        """The current row before the last press (put back when the press starts a reorder)."""
        self._drop_row: QWidget | None = None
        self._drop_node: Node | None = None
        """What the highlighted drop row stands for, to find its new row after a rebuild."""
        self.sortable = True
        self.manual = True
        """The sidebar shows the manual order: projects, groups and firmware rows can be
        reordered."""
        self.read_only: frozenset[str] = frozenset()
        self.colors = Colors(LIGHT.chrome, LIGHT.raised, LIGHT.line_strong, LIGHT.accent_soft)
        self._sort: _Sort | None = None
        self._sliding: Overlay | None = None
        self._scroller = QTimer(self)
        self._scroller.setInterval(16)
        self._scroller.timeout.connect(self._edge_scroll)

    def viewportEvent(self, event: QEvent) -> bool:
        """The mouse over a row of QUIET_ROWS counts as over no row: the view draws the hover
        background of the row under the mouse whatever its delegate does."""
        if event.type() in (QEvent.Type.HoverEnter, QEvent.Type.HoverMove):
            hover = cast(QHoverEvent, event)
            node = self.node(self.itemAt(hover.position().toPoint()))
            if node is not None and node.kind in QUIET_ROWS:
                left = QHoverEvent(
                    QEvent.Type.HoverLeave,
                    hover.position(),
                    hover.globalPosition(),
                    hover.oldPosF(),
                    hover.modifiers(),
                )
                return super().viewportEvent(left)
        return super().viewportEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        node = self.node(self.itemAt(event.pos()))
        if node is not None and node.firmware_id is not None:
            self.menu_requested.emit(node.firmware_id, event.globalPos())

    def node(self, item: QTreeWidgetItem | None) -> Node | None:
        if item is None:
            return None
        value = item.data(0, Qt.ItemDataRole.UserRole)
        return value if isinstance(value, Node) else None

    # ---- dragging firmware rows -------------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._press = event.position().toPoint()
        self._current = self.currentItem()  # a press selects a project row; a drag does not
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._sort is not None:
            self._sort_to(event.position().toPoint())
            return
        start = self._press
        if start is None or not event.buttons() & Qt.MouseButton.LeftButton:
            return
        if (event.position().toPoint() - start).manhattanLength() < 8:
            return
        node = self.node(self.itemAt(start))
        if node is not None and self._can_sort(node):
            self._press = None
            self._begin_sort(node, start)
            if self._sort is not None:
                self._sort_to(event.position().toPoint())
            return
        if node is None or node.firmware_id is None:
            return
        self._press = None
        mime = QMimeData()
        mime.setData(MIME, node.firmware_id.encode())
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.MoveAction)
        self._highlight(None)

    def dragEnterEvent(self, event: QDragMoveEvent) -> None:  # type: ignore[override]
        if event.mimeData().hasFormat(MIME) or event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        mime = event.mimeData()
        target = self._target(event.position().toPoint(), files=not mime.hasFormat(MIME))
        if target is None or not (mime.hasFormat(MIME) or mime.hasUrls()):
            self._highlight(None)
            event.ignore()
            return
        self._highlight(target)
        event.acceptProposedAction()

    def dragLeaveEvent(self, event: object) -> None:  # type: ignore[override]
        self._highlight(None)

    def dropEvent(self, event: QDropEvent) -> None:
        mime = event.mimeData()
        files = not mime.hasFormat(MIME) and mime.hasUrls()
        item = self._target(event.position().toPoint(), files=files)
        self._highlight(None)
        node = self.node(item)
        if node is not None and files:
            event.acceptProposedAction()
            paths = [u.toLocalFile() for u in mime.urls() if u.isLocalFile()]
            self.files_dropped.emit(paths, node)
            return
        if node is None or not mime.hasFormat(MIME):
            event.ignore()
            return
        firmware_id = bytes(event.mimeData().data(MIME).data()).decode()
        event.acceptProposedAction()
        if node.drop == "standalone":
            self.move_requested.emit(firmware_id, None, "")
        elif node.drop == "project":
            self.move_requested.emit(firmware_id, node.project_id, "")
        elif node.drop == "group":
            self.move_requested.emit(firmware_id, node.project_id, node.device)

    def _target(self, pos: QPoint, *, files: bool = False) -> QTreeWidgetItem | None:
        """The row a drop lands on: a project, group or the standalone header; for files
        also a firmware row. The empty space below the rows counts as the spare row at the
        end, a standalone drop target."""
        item = self.itemAt(pos)
        if item is None:
            return self._spare_row()
        node = self.node(item)
        if node is None:
            return None
        return item if node.drop is not None or (files and node.kind == "firmware") else None

    def _spare_row(self) -> QTreeWidgetItem | None:
        last = self.topLevelItem(self.topLevelItemCount() - 1)
        node = self.node(last)
        return last if node is not None and node.kind == "spare" else None

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.fit_placeholders()
        self.fit_spare()

    def fit_placeholders(self) -> None:
        """A placeholder's text wraps at the list's width: its row is as tall as the wrapped
        text. (A wrapped label's own size hint guesses a width, too wide for text without
        spaces such as Chinese, and the row would cut the second line.)"""
        width = self.viewport().width()
        for index in range(self.topLevelItemCount()):
            item = self.topLevelItem(index)
            node = self.node(item)
            if item is None or node is None or node.kind != "placeholder":
                continue
            widget = self.itemWidget(item, 0)
            wanted = widget.heightForWidth(width)
            size = item.sizeHint(0)
            height = max(PLACEHOLDER_ROW, wanted)
            if size.height() != height:
                size.setHeight(height)
                item.setSizeHint(0, size)

    def fit_spare(self) -> None:
        """The spare row fills the empty space below the other rows, so a drag over any of
        it shows the drop highlight on all of it; at least SPARE_MIN high, also when the
        list scrolls. Content never exceeds the viewport because of it (no scroll bar)."""
        spare = self._spare_row()
        if spare is None:
            return
        # the heights the view lays out: a row is as tall as its widget needs (a wrapped
        # placeholder) when that is more than its item's size hint
        count = self.topLevelItemCount() - 1
        rows = (self.topLevelItem(i) for i in range(count))
        others = sum(self.indexRowSizeHint(self.indexFromItem(r)) for r in rows if r is not None)
        height = max(SPARE_MIN, self.viewport().height() - others)
        size = spare.sizeHint(0)
        if size.height() != height:
            size.setHeight(height)
            spare.setSizeHint(0, size)

    def _highlight(self, item: QTreeWidgetItem | None) -> None:
        row = self.itemWidget(item, 0) if item is not None else None
        if self._drop_row is not None and self._drop_row is not row:
            set_prop(self._drop_row, "dropping", "0")
        if row is not None:  # a Row, or the STANDALONE FIRMWARE header
            set_prop(row, "dropping", "1")
            self._drop_row = row
            self._drop_node = self.node(item)
        else:
            self._drop_row = None
            self._drop_node = None

    def rows_rebuilt(self) -> None:
        """The rows were rebuilt (a refresh during a drag): the highlighted row widget is
        gone; highlight the new row of the same node, if there is one."""
        node = self._drop_node
        self._drop_row = None
        self._drop_node = None
        if node is None:
            return
        found = QTreeWidgetItemIterator(self)
        while item := found.value():  # None after the last row
            if self.node(item) == node:
                self._highlight(item)
                return
            found += 1

    # ---- reordering projects and groups -----------------------------------------------

    def sorting(self) -> bool:
        return self._sort is not None

    # ---- rows sliding to a new order --------------------------------------------------

    def row_places(self) -> dict[str, tuple[int, int, int]]:
        """Every row by what it stands for: (index, content y, height)."""
        found: dict[str, tuple[int, int, int]] = {}
        top = 0
        for index in range(self.topLevelItemCount()):
            item = self.topLevelItem(index)
            node = self.node(item)
            height = self.indexRowSizeHint(self.indexFromItem(item)) if item is not None else 0
            key = repr(node)
            while key in found:  # two rows alike (placeholders): told apart by order
                key += "'"
            found[key] = (index, top, height)
            top += height
        return found

    def slide_from(self, before: dict[str, tuple[int, int, int]]) -> None:
        """The rows were rebuilt in a new order: each row shown slides from where it was
        (`before`, from row_places()) to its new place. Rows new to the list (unfolded) stay
        in their place under the others, which slide off them."""
        self._end_slide()
        length = motion.duration(motion.BASE)
        if length <= 0 or not before or not self.isVisible():
            return
        after = self.row_places()
        common = [key for key in after if key in before]
        moves = [abs(after[key][1] - before[key][1]) for key in common]
        if not any(moves):
            return
        if max(moves) > FOLD_TALL:  # a tall block folding: more time to follow
            length = motion.duration(motion.SLOW)
        scroll = self.verticalScrollBar().value()
        bottom = scroll + self.viewport().height()
        new = [
            Block(key, index, 1, top, height)
            for key, (index, top, height) in after.items()
            if key not in before
        ]
        spans = new + sorted(
            (Block(key, after[key][0], 1, before[key][1], after[key][2]) for key in common),
            key=lambda block: block.top,
        )
        pictures: dict[str, QPixmap] = {}
        for block in spans:
            new_top = after[block.key][1]
            shown = any(y < bottom and y + block.height > scroll for y in (block.top, new_top))
            if not shown:
                pictures[block.key] = QPixmap()
                continue
            # rendered, not grabbed: the rows were just built and the view has not placed
            # their widgets yet. On the sidebar's background, so a row sliding over an
            # unfolded one hides it.
            row = self._picture(Block(block.key, block.first, 1, new_top, block.height), live=False)
            solid = QPixmap(row.size())
            solid.setDevicePixelRatio(row.devicePixelRatio())
            solid.fill(QColor(self.colors.background))
            painter = QPainter(solid)
            painter.drawPixmap(0, 0, row)
            painter.end()
            pictures[block.key] = solid
        overlay = Overlay(
            self.viewport(),
            spans,
            pictures,
            self.verticalScrollBar().value,
            self.colors,
            ms=length,
        )
        overlay.place({key: after[key][1] for key in after})
        self._sliding = overlay
        QTimer.singleShot(length + 30, lambda: self._end_slide(overlay))

    def _end_slide(self, overlay: Overlay | None = None) -> None:
        current = self._sliding
        if current is None or (overlay is not None and overlay is not current):
            return
        self._sliding = None
        current.hide()
        current.deleteLater()

    def _can_sort(self, node: Node) -> bool:
        if not self.sortable or not self.manual:  # an automatic order is never rearranged
            return False
        if node.kind == "firmware":
            return node.firmware_id is not None
        if node.project_id is None:
            return False
        if node.kind == "project":
            return True
        return node.kind == "group" and bool(node.device) and node.project_id not in self.read_only

    def _keys(self, project_id: str | None) -> list[tuple[str | None, int]]:
        """(block key, height) of every row: the project id for the rows of a project
        (project_id None), or the group name for a named group of `project_id` and its
        firmware rows; None for the rest."""
        rows: list[tuple[str | None, int]] = []
        project: str | None = None
        key: str | None = None
        for index in range(self.topLevelItemCount()):
            item = self.topLevelItem(index)
            node = self.node(item)
            kind = node.kind if node is not None else ""
            if kind == "project" and node is not None:
                project = node.project_id
                key = project if project_id is None else None
            elif kind in ("header", "spare"):
                project = key = None
            elif kind == "group" and node is not None and project_id is not None:
                key = node.device if project == project_id and node.device else None
            elif kind == "placeholder" and project_id is not None:
                key = None
            height = self.indexRowSizeHint(self.indexFromItem(item)) if item else 0
            rows.append((key, height))
        return rows

    def _firmware_keys(
        self, firmware_id: str
    ) -> tuple[list[tuple[str | None, int]], tuple[str | None, str] | None]:
        """(block key, height) of every row: the firmware id for the firmware rows of the
        list (group, or the standalone firmware) that `firmware_id` is shown in, None for
        the rest; and that list (_Sort.section)."""
        sections: list[tuple[str | None, str] | None] = []
        found: tuple[str | None, str] | None = None
        section: tuple[str | None, str] | None = None
        for index in range(self.topLevelItemCount()):
            node = self.node(self.topLevelItem(index))
            kind = node.kind if node is not None else ""
            if node is not None and kind == "project":
                section = (node.project_id, "")
            elif node is not None and kind == "group" and section is not None:
                section = (section[0], node.device)
            elif node is not None and kind == "header":
                section = (None, STANDALONE) if node.drop == "standalone" else None
            elif kind == "spare":
                section = None
            sections.append(section if kind == "firmware" else None)
            if node is not None and node.firmware_id == firmware_id:
                found = section
        rows: list[tuple[str | None, int]] = []
        for index, where in enumerate(sections):
            item = self.topLevelItem(index)
            node = self.node(item)
            key = node.firmware_id if node is not None and where == found else None
            rows.append((key, self.indexRowSizeHint(self.indexFromItem(item)) if item else 0))
        return rows, found

    def _begin_sort(self, node: Node, press: QPoint) -> None:
        self._end_slide()
        project_id = node.project_id if node.kind == "group" else None
        section: tuple[str | None, str] | None = None
        if node.kind == "firmware" and node.firmware_id is not None:
            project_id = None
            rows, section = self._firmware_keys(node.firmware_id)
            picked = node.firmware_id
        else:
            rows = self._keys(project_id)
            picked = node.device if node.kind == "group" else node.project_id
        spans = reorder.blocks(rows)
        dragged = next((i for i, b in enumerate(spans) if b.key == picked), None)
        if dragged is None or (len(spans) < 2 and section is None):
            return
        scroll = self.verticalScrollBar().value()
        allowed = (spans[0].top, spans[-1].top + spans[-1].height)
        if project_id is not None:  # the project's own rows: its row down to its last
            tops = [sum(h for _, h in rows[:i]) for i in range(len(rows) + 1)]
            first = next(
                i
                for i in range(len(rows))
                if (n := self.node(self.topLevelItem(i))) is not None
                and n.kind == "project"
                and n.project_id == project_id
            )
            end = next(
                (
                    i
                    for i in range(first + 1, len(rows))
                    if (n := self.node(self.topLevelItem(i))) is not None
                    and n.kind in ("project", "header")
                ),
                len(rows),
            )
            allowed = (tops[first], tops[end])
        if self.currentItem() is not self._current:  # the press selected the dragged row
            if self._current is None:
                self.clearSelection()
                self.setCurrentIndex(QModelIndex())
            else:
                # put back without scrolling to it (the list would jump under the mouse)
                kept = self.verticalScrollBar().value()
                self.setCurrentItem(self._current)
                self.verticalScrollBar().setValue(kept)
                scroll = kept
        pictures = {b.key: self._picture(b) for b in spans}
        overlay = Overlay(
            self.viewport(), spans, pictures, self.verticalScrollBar().value, self.colors
        )
        block = spans[dragged]
        grip = press.y() + scroll - block.top
        self._sort = _Sort(project_id, spans, dragged, grip, allowed, overlay, dragged)
        if section is not None:
            self._sort.firmware_id = picked
            self._sort.section = section
        overlay.lift(dragged, block.top)
        self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
        self.grabKeyboard()
        self._scroller.start()

    def _picture(self, block: Block, *, live: bool = True) -> QPixmap:
        """The block's rows as shown: grabbed from the viewport when on screen (with the
        selection), from the row widgets otherwise. At the screen's pixel ratio: a picture of
        logical size would be drawn scaled up, blurred, on a scaled display."""
        width = self.viewport().width()
        ratio = self.devicePixelRatioF()
        picture = QPixmap(round(width * ratio), round(block.height * ratio))
        picture.setDevicePixelRatio(ratio)
        picture.fill(Qt.GlobalColor.transparent)
        painter = QPainter(picture)
        y = 0
        screen = self.viewport().rect()
        for index in range(block.first, block.first + block.count):
            item = self.topLevelItem(index)
            if item is None:
                continue
            height = self.indexRowSizeHint(self.indexFromItem(item))
            rect = self.visualItemRect(item)
            widget = self.itemWidget(item, 0)
            if live and screen.contains(rect) and rect.height() == height:
                painter.drawPixmap(0, y, self.viewport().grab(rect))
            else:
                if item.isSelected():  # the view paints the selection, not the row widget
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                    painter.setPen(Qt.PenStyle.NoPen)
                    color = self.colors.selected
                    if not self.window().isActiveWindow() and self.colors.selected_inactive:
                        color = self.colors.selected_inactive
                    painter.setBrush(QColor(color))
                    painter.drawRoundedRect(QRectF(0, y, width, height), R_LG, R_LG)
                widget.resize(width, height)
                layout = widget.layout()
                if layout is not None:  # rows just built are laid out only on the next pass
                    layout.activate()
                # the children only: the row has no background of its own, and grab() would
                # fill one in (the window colour) over the selection painted above
                widget.render(painter, QPoint(0, y), QRegion(), QWidget.RenderFlag.DrawChildren)
            y += height
        painter.end()
        return picture

    def _sort_to(self, at: QPoint) -> None:
        sort = self._sort
        if sort is None:
            return
        sort.at = at
        scroll = self.verticalScrollBar().value()
        block = sort.spans[sort.dragged]
        mouse = at.y() + scroll
        low, high = sort.allowed
        inside = 0 <= at.x() < self.viewport().width() and 0 <= at.y() < self.viewport().height()
        sort.valid = inside and low <= mouse < high
        if sort.firmware_id is not None:
            target = None if sort.valid or not inside else self._move_target(at, sort)
            sort.target = target
            self._highlight(target)
        top = mouse - sort.grip
        region_top, region_bottom = sort.overlay.region
        within = min(max(top, region_top - block.height), region_bottom)
        sort.index = (
            reorder.landing(sort.spans, sort.dragged, within) if sort.valid else sort.dragged
        )
        sort.overlay.lift(sort.dragged, top)
        sort.overlay.place(reorder.slots(sort.spans, sort.dragged, sort.index))
        allowed = sort.valid or sort.target is not None
        cursor = Qt.CursorShape.ClosedHandCursor if allowed else Qt.CursorShape.ForbiddenCursor
        self.viewport().setCursor(cursor)

    def _move_target(self, at: QPoint, sort: _Sort) -> QTreeWidgetItem | None:
        """The row a firmware dragged out of its list would move to: another group, a
        project (its ungrouped firmware) or the standalone area; None over its own list."""
        item = self._target(at)
        node = self.node(item)
        if node is None or node.drop is None:
            return None
        if node.drop == "standalone":
            where: tuple[str | None, str] = (None, STANDALONE)
        else:
            where = (node.project_id, node.device if node.drop == "group" else "")
        return None if where == sort.section else item

    def _edge_scroll(self) -> None:
        sort = self._sort
        if sort is None or sort.at is None:
            self._scroller.stop()
            return
        bar = self.verticalScrollBar()
        if sort.at.y() < EDGE:
            step = -SCROLL_STEP
        elif sort.at.y() >= self.viewport().height() - EDGE:
            step = SCROLL_STEP
        else:
            return
        before = bar.value()
        bar.setValue(before + step)
        if bar.value() != before:
            self._sort_to(sort.at)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._sort is None:
            super().mouseReleaseEvent(event)
            return
        sort = self._sort
        self._sort_to(event.position().toPoint())
        target = self.node(sort.target)
        if sort.firmware_id is not None and target is not None:
            self._end_sort(cancelled=False)
            device = target.device if target.drop == "group" else ""
            project = target.project_id if target.drop != "standalone" else None
            self.move_requested.emit(sort.firmware_id, project, device)
        elif sort.valid and sort.index != sort.dragged:
            keys = reorder.moved([b.key for b in sort.spans], sort.dragged, sort.index)
            self._end_sort(cancelled=False)
            if sort.firmware_id is not None:
                self.firmware_reordered.emit(keys)
            elif sort.project_id is None:
                self.projects_reordered.emit(keys)
            else:
                self.groups_reordered.emit(sort.project_id, keys)
        else:
            self._end_sort(cancelled=True)

    def event(self, event: QEvent) -> bool:
        """Esc during a reorder cancels it (the tree takes no focus; the keyboard is grabbed
        while dragging). The shortcut override is accepted first, or a window shortcut on Esc
        would take the key before it gets here."""
        kind = event.type()
        if (
            getattr(self, "_sort", None) is not None  # events come during __init__ too
            and kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress)
            and cast(QKeyEvent, event).key() == Qt.Key.Key_Escape
        ):
            event.accept()
            if kind == QEvent.Type.KeyPress:
                self._end_sort(cancelled=True)
            return True
        return super().event(event)

    def _end_sort(self, *, cancelled: bool) -> None:
        """Dropped: the overlay goes now (the rows are rebuilt in the new order). Cancelled:
        everything slides back first."""
        sort = self._sort
        if sort is None:
            return
        self._sort = None
        self._highlight(None)
        self._scroller.stop()
        self.releaseKeyboard()
        self.viewport().unsetCursor()
        overlay = sort.overlay
        if cancelled:
            overlay.drop_back()
            QTimer.singleShot(motion.duration(motion.DRAG) + 20, overlay.deleteLater)
        else:
            overlay.hide()
            overlay.deleteLater()
        self.sort_finished.emit()


SORT_LABELS: dict[SortMode, str] = {
    SortMode.MANUAL: N_("Manual order"),
    SortMode.NAME: N_("Name"),
    SortMode.USED: N_("Recently used"),
    SortMode.FLASHED: N_("Recently flashed"),
    SortMode.ADDED: N_("Date added"),
}


class Sidebar(QWidget):
    firmware_selected = Signal(str)
    firmware_clicked = Signal(str)
    """The user clicked a firmware row (a selection made by the program is not a click)."""
    sort_changed = Signal(object)
    """A SortMode picked from the sort menu."""
    project_selected = Signal(str)
    new_firmware = Signal()
    new_project = Signal()
    import_idf = Signal()
    import_pio = Signal()
    import_package = Signal()
    query_changed = Signal(str)
    files_dropped = Signal(list, object)
    """See FirmwareTree.files_dropped."""
    projects_reordered = Signal(list)
    """See FirmwareTree.projects_reordered."""
    groups_reordered = Signal(str, list)
    """See FirmwareTree.groups_reordered."""
    firmware_reordered = Signal(list)
    """See FirmwareTree.firmware_reordered."""
    pin_clicked = Signal(bool)
    """The pin was clicked: True to pin the sidebar, False to unpin it."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("sidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search"))
        self.search.setProperty("kind", "search")
        self.search.setClearButtonEnabled(True)
        self._search_icon = QAction(self.search)
        self.search.addAction(self._search_icon, QLineEdit.ActionPosition.LeadingPosition)
        self.sort_action = QAction(self.search)
        self.search.addAction(self.sort_action, QLineEdit.ActionPosition.TrailingPosition)
        self.sort_menu = QMenu(self)
        self._sort_group = QActionGroup(self.sort_menu)
        self._sort_actions: dict[SortMode, QAction] = {}
        for mode, text in SORT_LABELS.items():
            action = self.sort_menu.addAction(tr(text))
            action.setCheckable(True)
            action.setActionGroup(self._sort_group)
            action.triggered.connect(lambda _=False, m=mode: self._pick_sort(m))
            self._sort_actions[mode] = action
            if mode is SortMode.MANUAL:
                self.sort_menu.addSeparator()
        self.sort_action.triggered.connect(self._open_sort_menu)
        self._sort = SortMode.MANUAL
        self.new_button = button(tr("New   firmware · project"), "newbtn")
        self.new_menu = QMenu(self)
        self.new_menu.setToolTipsVisible(True)
        self.new_menu.addAction(tr("New firmware"), self.new_firmware.emit).setToolTip(
            tr("fixed, add entries by hand")
        )
        self.new_menu.addAction(tr("Import ESP-IDF build…"), self.import_idf.emit).setToolTip(
            tr("follows a build folder")
        )
        self.new_menu.addAction(tr("Import PlatformIO build…"), self.import_pio.emit).setToolTip(
            tr("follows the build folders of PlatformIO envs")
        )
        self.new_menu.addAction(tr("Import .embr package…"), self.import_package.emit).setToolTip(
            tr("projects and firmware exported from Embr")
        )
        self.new_menu.addSeparator()
        self.new_menu.addAction(tr("New project"), self.new_project.emit)
        self.new_button.clicked.connect(self._open_new_menu)
        self.pin_button = button("", "ghost")
        self.pin_button.clicked.connect(lambda: self.pin_clicked.emit(not self._pinned))
        self._pinned = True
        self._can_pin = True
        self.tree = FirmwareTree()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 4, 0)
        layout.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(4)
        top.addWidget(self.search, 1)
        top.addWidget(self.pin_button)
        layout.addLayout(top)
        layout.addWidget(self.new_button)
        layout.addWidget(self.tree, 1)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(SEARCH_DELAY_MS)
        self._search_timer.timeout.connect(lambda: self.query_changed.emit(self.search.text()))
        self.search.textChanged.connect(self._typed)
        self.tree.itemClicked.connect(self._clicked)
        self.tree.files_dropped.connect(self.files_dropped.emit)
        self.tree.projects_reordered.connect(self.projects_reordered.emit)
        self.tree.groups_reordered.connect(self.groups_reordered.emit)
        self.tree.firmware_reordered.connect(self.firmware_reordered.emit)
        self.tree.sort_finished.connect(self._sort_finished)
        self._folded: set[str] = set()
        self._data: Tree | None = None
        self._selected: tuple[str, str] | None = None
        self._dimmed: Mapping[str, str] = {}
        self._busy_id: str | None = None
        self._built: tuple[object, ...] | None = None
        """What the rows were last built from (the selection aside); None when they must be
        built again."""
        self._palette: Palette = LIGHT
        self._slide_next = False

    def _typed(self, _text: str) -> None:
        self._search_timer.start()  # restarted by every key

    def apply_palette(self, p: Palette) -> None:
        """New colours; the rows, whose icons carry them, are built again on the next
        show_tree()."""
        self._palette = p
        self._search_icon.setIcon(icons.icon("search", p.fg_3, 14))
        self._paint_sort()
        self._paint_pin()
        self.new_button.setIcon(icons.icon("plus", p.fg_2, 14, hover_color=p.fg))
        self.tree.colors = Colors(p.chrome, p.raised, p.line_strong, p.accent_soft, p.sel_inactive)
        self._built = None

    def _caret(self, folded: bool) -> QIcon:
        p = self._palette
        return icons.icon("chevron-right" if folded else "chevron-down", p.fg_3, CARET)

    def resizeEvent(self, event: QResizeEvent) -> None:
        """A narrow sidebar shows "+ New" instead of the whole button text (a button cannot
        elide; its text would be cut on both sides)."""
        super().resizeEvent(event)
        full, short = tr("New   firmware · project"), tr("New")
        room = self.new_button.width() - 40  # icon, padding and border
        fits = self.new_button.fontMetrics().horizontalAdvance(full) <= room
        self.new_button.setText(full if fits else short)

    @property
    def sort(self) -> SortMode:
        return self._sort

    def set_sort(self, mode: SortMode) -> None:
        """Show `mode` as the current order (the button turns accent for an automatic one)."""
        self._sort = mode
        self.tree.manual = mode is SortMode.MANUAL
        self._sort_actions[mode].setChecked(True)
        self._paint_sort()

    def _paint_sort(self) -> None:
        p = self._palette
        automatic = self._sort is not SortMode.MANUAL
        color = p.accent if automatic else p.fg_3
        self.sort_action.setIcon(icons.icon("arrow-up-down", color, 14, hover_color=p.fg))
        text = tr("Sort: {0}").format(tr(SORT_LABELS[self._sort]))
        self.sort_action.setToolTip(text)
        self.sort_action.setText(text)

    def show_pin(self, pinned: bool, can_pin: bool) -> None:
        """The pin's state: pinned (accent colour) or not; an unpinned sidebar cannot be
        pinned while the window is too narrow for its column."""
        self._pinned, self._can_pin = pinned, can_pin
        self._paint_pin()

    def _paint_pin(self) -> None:
        p = self._palette
        side = self.search.sizeHint().height()
        self.pin_button.setFixedSize(side, side)
        enabled = self._pinned or self._can_pin
        self.pin_button.setEnabled(enabled)
        if not enabled:
            color, tip = p.fg_dis, tr("The window is too narrow to pin the sidebar.")
        elif self._pinned:
            color, tip = p.accent, tr("Unpin sidebar")
        else:
            color, tip = p.fg_3, tr("Pin sidebar")
        self.pin_button.setIcon(
            icons.icon("pin", color, 14, hover_color=p.fg, disabled_color=color)
        )
        self.pin_button.setToolTip(tip)

    def _open_sort_menu(self) -> None:
        right = self.search.mapToGlobal(QPoint(self.search.width(), self.search.height() + 4))
        self.sort_menu.popup(right - QPoint(self.sort_menu.sizeHint().width(), 0))

    def _pick_sort(self, mode: SortMode) -> None:
        if mode is not self._sort:
            self.set_sort(mode)
            self.sort_changed.emit(mode)

    def _open_new_menu(self) -> None:
        self.new_menu.popup(self.new_button.mapToGlobal(QPoint(0, self.new_button.height() + 4)))

    # ---- content ----------------------------------------------------------------------

    def show_tree(
        self,
        data: Tree,
        selected: tuple[str, str] | None,
        dimmed: Mapping[str, str],
        busy_id: str | None,
    ) -> None:
        """selected: ("firmware" | "project", id). dimmed: firmware that do not fit the
        identified chip (chip or revision) with the reason, shown on hover. busy_id:
        firmware being flashed."""
        self._data, self._selected, self._dimmed, self._busy_id = (
            data,
            selected,
            dimmed,
            busy_id,
        )
        if self.tree.sorting():  # the rows being dragged stay; shown when the drag ends
            self._built = None
            return
        query = self.search.text().strip()
        built = (data, dict(dimmed), busy_id, frozenset(self._folded), query)
        if built == self._built:  # the same rows: rebuilding them takes long
            self._select(selected)
            return
        self.tree.sortable = not query
        self.tree.read_only = frozenset(p.id for p in data.projects if p.read_only)
        scroll = self.tree.verticalScrollBar().value()
        before = self.tree.row_places() if self._slide_next else None
        self._slide_next = False
        self.tree.clear()
        self._header(tr("PROJECTS"))
        if query and not data.projects:
            self._placeholder(tr(NO_MATCHES), INDENT)
        for project in data.projects:
            key = f"p:{project.id}"
            folded = key in self._folded
            row = Row(0, self._caret(folded))
            name = elided(project.name)
            name.setProperty("strong", "1")
            row.text.addWidget(name)
            row.meta.addWidget(label(str(project.firmware_count), tone="3"))
            _tip(row, project.notes or project.name, name)
            item = self._add(row, Node("project", project.id, drop="project"), PROJECT_ROW)
            if selected == ("project", project.id):
                self.tree.setCurrentItem(item)
            if folded:
                continue
            if not project.groups:
                self._placeholder(tr("(no groups, no firmware)"), INDENT)
            for group in project.groups:
                gkey = f"g:{project.id}:{group.name}"
                gfolded = gkey in self._folded
                grow = Row(INDENT, self._caret(gfolded))
                gname = elided(group.name or tr("Ungrouped"), tone="2" if group.name else "3")
                grow.text.addWidget(gname)
                if not group.firmware:
                    grow.meta.addWidget(label(tr("empty"), tone="3"))
                else:
                    grow.meta.addWidget(label(str(len(group.firmware)), tone="3"))
                self._add(grow, Node("group", project.id, group.name, drop="group"), GROUP_ROW)
                if not gfolded:
                    for fw in group.firmware:
                        self._firmware(fw, INDENT)  # name aligned with the group name
        self._header(tr("STANDALONE FIRMWARE"), Node("header", drop="standalone"))
        if not data.standalone:
            self._placeholder(
                tr(NO_MATCHES)
                if query  # a search left them out; there may be some
                else tr("(none — drop firmware here to detach it from its project)"),
                INDENT,
                Node("placeholder", drop="standalone"),
            )
        for fw in data.standalone:
            self._firmware(fw, INDENT)
        # the empty space at the very end (a firmware row's worth when the list scrolls), to
        # drop files or firmware on as standalone
        spare = self._add(Row(INDENT), Node("spare", drop="standalone"), SPARE_MIN)
        spare.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsDropEnabled)
        self.tree.fit_placeholders()
        self.tree.fit_spare()
        self.tree.verticalScrollBar().setValue(scroll)
        self.tree.rows_rebuilt()
        self._built = built
        if before is not None:
            self.tree.slide_from(before)

    def slide_next(self) -> None:
        """The next rebuild shows a new order: the rows slide there."""
        self._slide_next = True

    def _select(self, selected: tuple[str, str] | None) -> None:
        """Make the row of `selected` the current one, as a build does: no row when it is not
        shown (folded, or left out by the search). Also puts back a current row moved by keys
        or by the press that started a drag."""
        scroll = self.tree.verticalScrollBar().value()
        for index in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(index)
            node = self.tree.node(item)
            if item is None or node is None or selected is None or node.kind != selected[0]:
                continue
            if (node.firmware_id if node.kind == "firmware" else node.project_id) == selected[1]:
                if self.tree.currentItem() is not item:
                    self.tree.setCurrentItem(item)
                break
        else:
            if self.tree.currentItem() is not None or self.tree.selectedItems():
                self.tree.clearSelection()
                self.tree.setCurrentIndex(QModelIndex())
        self.tree.verticalScrollBar().setValue(scroll)

    def _header(self, text: str, node: Node | None = None) -> None:
        widget = QWidget()
        widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)  # drop highlight
        caption = elided(text)  # narrow sidebar: "STANDALONE FIRMW…", not cut off
        caption.setProperty("group", "1")
        caption.setFont(caption_font())
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(8, 14, 8, 4)
        layout.addWidget(caption)
        item = self._add(widget, node or Node("header"), HEADER_ROW)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsDropEnabled)

    def _placeholder(self, text: str, indent: int, node: Node | None = None) -> None:
        row = Row(indent)
        caption = label(text, tone="3")
        caption.setWordWrap(True)
        row.text.addWidget(caption)
        item = self._add(row, node or Node("placeholder"), PLACEHOLDER_ROW)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsDropEnabled)

    def _firmware(self, fw: FirmwareRow, indent: int) -> None:
        p = self._palette
        reason = self._dimmed.get(fw.id)
        # dimmed: not for the identified board, or its files are missing; the text turns to
        # the disabled colour (no opacity effect, which nests badly with other effects)
        dim = reason is not None or fw.flag == FirmwareFlag.MISSING
        row = Row(indent)
        name = elided(fw.name)
        # a path, or the fixed text of archived firmware (translated)
        origin_text = tr(fw.origin) if fw.origin == ARCHIVE_ORIGIN else fw.origin
        origin = elided(origin_text, tone="3", mono=True)
        origin.setProperty("size", "micro")
        row.text.addWidget(name)
        if fw.origin:  # no second line: the name stays centred in the row
            row.text.addWidget(origin)
        source = {Source.IDF_BUILD: "IDF", Source.PIO_BUILD: "PIO", Source.ARCHIVED: "ARC"}.get(
            fw.source
        )
        if source is not None:
            row.add_optional(tag(source, "gray"), 2)
        state = None
        if fw.flag == FirmwareFlag.NEEDS_CONFIRMATION:
            state = ("triangle-alert", p.warn, tr("needs confirmation"))
        elif fw.flag == FirmwareFlag.MISSING:
            state = ("circle-x", p.bad, tr("file missing"))
        elif fw.flag == FirmwareFlag.BLOCKED:
            state = ("circle-x", p.bad, tr("build incomplete"))
        if fw.mcus:
            row.add_optional(label(chips_text(fw.mcus), tone="3"), 1)  # hidden before the tag
        if fw.id == self._busy_id:
            row.meta.addWidget(Flashing(tr("flashing"), p.accent))
        # the state icon last, at the row's right end: in one column whatever else is shown
        if state is not None:
            mark = IconLabel(14)
            mark.set_icon(icons.icon(state[0], state[1], 14))
            mark.setAccessibleName(state[2])
            row.meta.addWidget(mark)
        tip = f"{fw.name}\n{origin_text}" if origin_text else fw.name
        if reason is not None:
            tip = tr("{0}\nNot for the identified board: {1}").format(tip, tr(reason))
        _tip(row, tip, name, origin)
        if dim:
            for text in row.findChildren(QLabel):
                text.setProperty("dim", "1")
        node = Node("firmware", fw.project_id, fw.device, fw.id)
        item = self._add(row, node, FIRMWARE_ROW)
        if self._selected == ("firmware", fw.id):
            self.tree.setCurrentItem(item)

    def _add(self, widget: QWidget, node: Node, height: int) -> QTreeWidgetItem:
        item = QTreeWidgetItem(self.tree)
        item.setData(0, Qt.ItemDataRole.UserRole, node)
        item.setSizeHint(0, widget.sizeHint().expandedTo(widget.minimumSizeHint()))
        size = item.sizeHint(0)
        size.setHeight(height)
        item.setSizeHint(0, size)
        flags = Qt.ItemFlag.ItemIsEnabled
        if node.kind in ("project", "firmware"):
            flags |= Qt.ItemFlag.ItemIsSelectable
        if node.kind == "firmware":
            flags |= Qt.ItemFlag.ItemIsDragEnabled
        if node.drop is not None:
            flags |= Qt.ItemFlag.ItemIsDropEnabled
        item.setFlags(flags)
        self.tree.setItemWidget(item, 0, widget)
        return item

    def _clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        node = self.tree.node(item)
        if node is None:
            return
        if node.kind == "firmware" and node.firmware_id is not None:
            self.firmware_clicked.emit(node.firmware_id)
            self.firmware_selected.emit(node.firmware_id)
        elif node.kind == "group" and node.project_id is not None:
            self._toggle(f"g:{node.project_id}:{node.device}")
        elif node.kind == "project" and node.project_id is not None:
            row = self.tree.itemWidget(item, 0)
            pos = self.tree.viewport().mapFromGlobal(self.cursor().pos())
            on_caret = isinstance(row, Row) and pos.x() < row.caret.geometry().right() + 6
            if on_caret:
                self._toggle(f"p:{node.project_id}")
            else:
                self.project_selected.emit(node.project_id)

    def _sort_finished(self) -> None:
        """Shown again after a reorder: what came meanwhile, and the press on a project row
        no longer shows it selected (a drag is not a click). The rows themselves never moved
        (the overlay did): with nothing new they stay, and the new order is shown by the
        refresh that saves it."""
        if self._data is not None:
            self.show_tree(self._data, self._selected, self._dimmed, self._busy_id)

    def _toggle(self, key: str) -> None:
        self._folded ^= {key}
        self._slide_next = True  # the rows below follow the fold
        if self._data is not None:
            self.show_tree(self._data, self._selected, self._dimmed, self._busy_id)
