"""The Versions tab of a tracking firmware: its build versions, newest first, with editable
names, notes and pins, and a context menu per version (the window does what it asks:
VersionsTab.version_action). Back up this build is in the right panel."""

import dataclasses
from collections.abc import Mapping, Sequence

from PySide6.QtCore import (
    QModelIndex,
    QPersistentModelIndex,
    QPoint,
    QRect,
    Qt,
    Signal,
)
from PySide6.QtGui import QAction, QColor, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMenu,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from embr.app.tracking import TrackStatus
from embr.core.firmware.model import Firmware
from embr.core.versions import (
    MAJOR_CHANGES,
    Change,
    ChangeKind,
    Version,
    change_text,
    elf_entry,
    framework_text,
    minute,
    version_changes,
)
from embr.i18n import ITEM_SEPARATOR, N_, tr
from embr.ui.column_fit import ColumnFit
from embr.ui.dialogs.archive import ORIGIN_LABELS
from embr.ui.dialogs.device import size_text
from embr.ui.owner import Owner
from embr.ui.widgets import button, danger_action, label, plain_table, small, tip_when_cut
from embr.ui.workspace.entries import NOTE_MIN_WIDTH, ROW_PX

COLUMN_WIDTHS = "version_column_widths"
"""settings.ini [ui]: widths the user dragged the version columns to, 0 = fit (Name to
Flashed, in column order)."""
NAME, TARGET, CREATED, GIT, APP, FRAMEWORK, ORIGIN, CHANGES, FLASHED = range(1, 10)
NAME_WIDTH = (160, 300)
"""Narrowest and widest the Name column is fitted to (the user may drag it past either)."""
NOTE, PINNED = 10, 11
_DRAGGABLE = tuple(range(NAME, NOTE))
"""Name to Flashed; Note takes what is left, # and Pinned keep their width."""
_GIVE_WAY = (
    (FRAMEWORK, 70),
    (GIT, 70),
    (APP, 70),
    (NAME, 120),
    (CHANGES, 180),
    (NAME, 90),
    (CHANGES, 60),
)
"""(column, width it gives way down to) in the order columns give way when the window is
too narrow. Changes and Name do it in two steps: they keep a readable width while the
columns with shorter text give way, and give way further only after those. Target (a
chip name, short) and the other columns keep their content width."""
_UNTRANSLATED = ("#", "Git", "PROJECT_VER")
"""Column titles that read the same in every language."""
HEADER_TIPS = {
    TARGET: N_("Chip the version is built for"),
    GIT: N_("git describe of the project at backup time"),
    APP: N_("Version written into the firmware (PROJECT_VER)"),
}
NO_FLASHES = "—"
"""Flashed column of a version never flashed."""
NAME_HINT = N_("Version name. Clear the field and confirm to restore the default name")
CHANGE_WORDS = {
    ChangeKind.TARGET: N_("target"),
    ChangeKind.PROJECT: N_("project"),
    ChangeKind.FLASH_SETTINGS: N_("flash settings"),
}
ELF_KEPT = N_("The ELF file is kept with this version.")
ARROW = "\u2192"
RUNS_ROLE = Qt.ItemDataRole.UserRole + 1
"""Changes cell: [(text, major)] for _ChangesDelegate, the major parts in the accent colour."""


def shown_framework(version: Version) -> str:
    """The Framework column (core.versions.framework_text)."""
    return framework_text(version)


def change_texts(found: Sequence[Change]) -> list[str]:
    """Each change as the Changes column shows it, in the current language."""
    words = {kind: tr(word) for kind, word in CHANGE_WORDS.items()}
    return [change_text(c, arrow=ARROW, words=words) for c in found]


def changes(version: Version, previous: Version | None, targets: Mapping[str, str]) -> str:
    """The Changes column (core.versions.version_changes): the target, framework and project
    first, a rename as "old \u2192 new". `targets`: version id -> its Target column."""
    found = version_changes(version, previous, target=lambda v: targets.get(v.id, ""))
    return tr(ITEM_SEPARATOR).join(change_texts(found))


def flashed_tooltip(flashes: Sequence[tuple[str, str]]) -> str:
    """'Flashed N times:' and one line per flash (board MAC, flash time), so a board
    flashed twice has two lines; "" when never flashed."""
    if not flashes:
        return ""
    lines = [f"{mac} · {minute(at)}" for mac, at in flashes]
    head = tr("Flashed once:") if len(flashes) == 1 else tr(f"Flashed {len(flashes)} times:")
    return "\n".join([head, *lines])


def footer_text(count: int, freed: int) -> str:
    """The number of versions and the space only they use (BuildVersions.exclusive_size)."""
    size = size_text(freed)
    if count == 1:
        return tr(f"1 version · {size} used only by it")
    return tr(f"{count} versions · {size} used only by them")


def rules_text(keep: int) -> str:
    """The automatic clean-up rule above the table, with the current keep_auto."""
    return tr(
        f"Automatic and CLI backups are kept up to the latest {keep}; older ones are removed "
        "when a new version is created. Versions created by hand, pinned, renamed, with a "
        "note or flashed are never removed automatically."
    )


class VersionsTab(QWidget):
    COLUMNS = (
        "#",
        N_("Name"),
        N_("Target"),
        N_("Created"),
        "Git",
        "PROJECT_VER",
        N_("Framework"),
        N_("Origin"),
        N_("Changes"),
        N_("Flashed"),
        N_("Note"),
        N_("Pinned"),
    )
    version_action = Signal(str, str)
    """(action, version id) chosen in the context menu or by a double click on a row:
    view, save, merge, elf (save the ELF as a file), pin, delete."""
    clean_requested = Signal(str)
    """Clean versions... was clicked; the firmware id."""

    def __init__(self, owner: Owner) -> None:
        super().__init__()
        self._owner = owner
        self._firmware: Firmware | None = None
        self._versions: list[Version] = []
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setObjectName("versions")
        self.table.setHorizontalHeaderLabels(
            [c if c in _UNTRANSLATED else tr(c) for c in self.COLUMNS]
        )
        for column, tip in HEADER_TIPS.items():
            title = self.table.horizontalHeaderItem(column)
            if title is not None:
                title.setToolTip(tr(tip))
        plain_table(self.table, ROW_PX)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.cellDoubleClicked.connect(self._double_clicked)  # not on the input fields
        header = self.table.horizontalHeader()
        for column in (0, PINNED):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
        self.columns = ColumnFit(
            self.table,
            stretch=NOTE,
            stretch_min=NOTE_MIN_WIDTH,
            draggable=_DRAGGABLE,
            settings=owner.context.settings,
            key=COLUMN_WIDTHS,
            wanted=self._wanted,
            steps=lambda: _GIVE_WAY,
        )
        self.table.setItemDelegateForColumn(CHANGES, _ChangesDelegate(self.table, owner))
        self.table.itemChanged.connect(self._pinned)
        self.rules = small(label("", tone="3", wrap=True))
        self.clean_button = button(tr("Clean versions…"), "ibtn")
        self.clean_button.clicked.connect(self._clean_clicked)
        top = QHBoxLayout()
        top.setSpacing(12)
        # the rules take the row, the button sits at its right end
        top.addWidget(self.rules, 1)
        top.addWidget(self.clean_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.empty = label(tr("No versions yet."), tone="3")
        self.footer = small(label("", tone="3"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addLayout(top)
        layout.addWidget(self.table)
        layout.addWidget(self.empty)
        layout.addWidget(self.footer)
        layout.addStretch(1)
        self._filling = False
        self._committed: tuple[str, int] | None = None
        """(version id, column) of the name just saved: the refresh that follows shows the
        stored name, not the text still in the focused field (an emptied name)."""

    @property
    def shown(self) -> list[Version]:
        """The versions in the table, newest first."""
        return list(self._versions)

    def show_firmware(self, status: TrackStatus) -> None:
        firmware = status.firmware
        same = self._firmware is not None and self._firmware.id == firmware.id
        typing = self._typing() if same else None
        if typing is not None and typing[:2] == self._committed:
            typing = None
        self._committed = None
        self._firmware = firmware
        owner = self._owner
        store = owner.context.versions
        self._versions = store.for_firmware(firmware.id)
        flashes: Mapping[str, list[tuple[str, str]]] = store.flash_counts(firmware.id)
        locked = owner.is_locked(firmware.id) or firmware.read_only
        self._filling = True
        separator = tr(ITEM_SEPARATOR)
        targets = {v.id: separator.join(owner.library.versions.targets(v)) for v in self._versions}
        self.table.setRowCount(len(self._versions))
        for row, version in enumerate(self._versions):
            older = self._versions[row + 1] if row + 1 < len(self._versions) else None
            self._fill_row(row, version, older, targets, flashes.get(version.id, []), locked)
        self._filling = False
        has_rows = bool(self._versions)
        self.rules.setText(rules_text(owner.library.versions.keep_auto()))
        self.clean_button.setEnabled(has_rows and not locked)
        self.table.setVisible(has_rows)
        self.empty.setVisible(not has_rows)
        self.footer.setVisible(has_rows)
        if has_rows:
            freed = owner.library.versions.exclusive_size(firmware.id)
            self.footer.setText(footer_text(len(self._versions), freed))
        self.columns.fit_height()
        self.columns.fit()
        if typing is not None:
            self._restore_typing(*typing)

    def _fill_row(
        self,
        row: int,
        version: Version,
        older: Version | None,
        targets: Mapping[str, str],
        flashes: Sequence[tuple[str, str]],
        locked: bool,
    ) -> None:
        p = self._owner.palette
        seq = QTableWidgetItem(f"#{version.seq}")
        seq.setData(Qt.ItemDataRole.UserRole, version.id)
        name = QLineEdit(version.name)
        name.setCursorPosition(0)  # a name wider than its column shows its start
        tip_when_cut(name)
        name.setProperty("kind", "cell")
        name.setReadOnly(locked)
        tips = [tr(NAME_HINT)]
        if version.params.project:
            tips.append(tr(f"Project: {version.params.project}"))
        if elf_entry(version) is not None:
            tips.append(tr(ELF_KEPT))
        name.setToolTip("\n".join(tips))
        name.editingFinished.connect(lambda v=version, w=name: self._rename(v, w))
        self.table.setCellWidget(row, NAME, _cell(name))
        found = version_changes(version, older, target=lambda v: targets.get(v.id, ""))
        shown = change_texts(found)
        separator = tr(ITEM_SEPARATOR)
        change = QTableWidgetItem(separator.join(shown))
        runs: list[tuple[str, bool]] = []
        for at, (item, text) in enumerate(zip(found, shown, strict=True)):
            if at:
                runs.append((separator, False))
            runs.append((text, item.kind in MAJOR_CHANGES))
        change.setData(RUNS_ROLE, runs)
        texts = (
            (0, seq, p.fg_3),
            (TARGET, QTableWidgetItem(targets.get(version.id, "")), p.fg_2),
            (CREATED, QTableWidgetItem(minute(version.created_at)), p.fg_2),
            (GIT, QTableWidgetItem(version.git_describe or ""), p.fg_2),
            (APP, QTableWidgetItem(version.shown_app_version or ""), p.fg_2),
            (FRAMEWORK, QTableWidgetItem(shown_framework(version)), p.fg_2),
            (ORIGIN, QTableWidgetItem(tr(ORIGIN_LABELS[version.origin])), p.fg_3),
            (CHANGES, change, p.fg_2),
            (FLASHED, QTableWidgetItem(str(len(flashes)) if flashes else NO_FLASHES), p.fg_2),
        )
        for column, item, color in texts:
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            item.setForeground(QColor(color))
            tip = (
                flashed_tooltip(flashes)
                if column == FLASHED
                else "\n".join(shown)
                if column == CHANGES
                else item.text()
                if column in (TARGET, GIT, APP, FRAMEWORK)
                else ""
            )
            item.setToolTip(tip)
            self.table.setItem(row, column, item)
        note = QLineEdit(version.note)
        note.setCursorPosition(0)  # like the name: a long note shows its start
        tip_when_cut(note)
        note.setProperty("kind", "cell")
        note.setPlaceholderText(tr("add note"))
        note.setReadOnly(locked)
        note.editingFinished.connect(lambda v=version, w=note: self._note(v, w))
        self.table.setCellWidget(row, NOTE, _cell(note))
        pin = QTableWidgetItem()
        pin.setData(Qt.ItemDataRole.UserRole, version.id)
        flags = Qt.ItemFlag.ItemIsEnabled
        if not locked:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        pin.setFlags(flags)
        pin.setCheckState(Qt.CheckState.Checked if version.pinned else Qt.CheckState.Unchecked)
        self.table.setItem(row, PINNED, pin)

    # ---- context menu -----------------------------------------------------------------

    def menu_for(self, version: Version) -> tuple[QMenu, dict[str, QAction]]:
        """The context menu of a row and its actions by name. While the firmware is locked
        or read-only only View this version, Merge to .bin... and Save ELF as... are
        available; Save ELF as... only when the version keeps an ELF file."""
        firmware = self._firmware
        assert firmware is not None
        locked = self._owner.is_locked(firmware.id) or firmware.read_only
        menu = QMenu(self)
        actions: dict[str, QAction] = {
            "view": menu.addAction(tr("View this version")),
            "save": menu.addAction(tr("Save as firmware…")),
            "merge": menu.addAction(tr("Merge to .bin…")),
            "elf": menu.addAction(tr("Save ELF as…")),
            "pin": menu.addAction(tr("Unpin") if version.pinned else tr("Pin")),
        }
        menu.addSeparator()
        actions["delete"] = danger_action(menu, tr("Delete…"), lambda: None)
        for name in ("save", "pin", "delete"):
            actions[name].setEnabled(not locked)
        actions["elf"].setEnabled(elf_entry(version) is not None)
        return menu, actions

    def _clean_clicked(self) -> None:
        if self._firmware is not None:
            self.clean_requested.emit(self._firmware.id)

    def _double_clicked(self, row: int, _column: int) -> None:
        item = self.table.item(row, 0)
        if item is not None:
            self.version_action.emit("view", str(item.data(Qt.ItemDataRole.UserRole)))

    def _context_menu(self, pos: QPoint) -> None:
        row = self.table.rowAt(pos.y())
        item = self.table.item(row, 0) if row >= 0 else None
        if self._firmware is None or item is None:
            return
        version_id = str(item.data(Qt.ItemDataRole.UserRole))
        version = next((v for v in self._versions if v.id == version_id), None)
        if version is None:
            return
        menu, actions = self.menu_for(version)
        chosen: list[str] = []
        for name, action in actions.items():
            action.triggered.connect(lambda _=False, n=name: chosen.append(n))
        menu.exec(self.table.viewport().mapToGlobal(pos))
        if chosen:
            self.version_action.emit(chosen[0], version_id)

    # ---- edits ------------------------------------------------------------------------

    def _rename(self, version: Version, widget: QLineEdit) -> None:
        if widget.isReadOnly() or widget.text().strip() == version.name:
            return
        try:
            renamed = self._owner.context.versions.rename(version.id, widget.text())
        except KeyError:  # deleted meanwhile
            return
        self._owner.note("dim", f"[version] #{version.seq} named '{renamed.name}'")
        widget.setText(renamed.name)
        widget.setCursorPosition(0)
        self._committed = (version.id, NAME)
        self._owner.changed()

    def _note(self, version: Version, widget: QLineEdit) -> None:
        text = widget.text().strip()
        if widget.isReadOnly() or text == version.note:
            return
        self._owner.context.versions.set_note(version.id, text)
        self._versions = [
            v if v.id != version.id else dataclasses.replace(v, note=text) for v in self._versions
        ]

    def _pinned(self, item: QTableWidgetItem) -> None:
        if self._filling or item.column() != PINNED:
            return
        pinned = item.checkState() == Qt.CheckState.Checked
        self._owner.context.versions.set_pinned(str(item.data(Qt.ItemDataRole.UserRole)), pinned)

    # ---- typing kept over a refresh -------------------------------------------------

    def _typing(self) -> tuple[str, int, str, int] | None:
        """(version id, column, text, cursor) of a name or note being typed, so that a refresh
        does not throw the typing away."""
        focused = QApplication.focusWidget()
        if not isinstance(focused, QLineEdit) or not self.table.isAncestorOf(focused):
            return None
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            version_id = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
            for column in (NAME, NOTE):
                cell = self.table.cellWidget(row, column)
                if isinstance(version_id, str) and cell.isAncestorOf(focused):
                    return version_id, column, focused.text(), focused.cursorPosition()
        return None

    def _restore_typing(self, version_id: str, column: int, text: str, cursor: int) -> None:
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is None or item.data(Qt.ItemDataRole.UserRole) != version_id:
                continue
            edit = self.table.cellWidget(row, column).findChild(QLineEdit)
            if isinstance(edit, QLineEdit) and not edit.isReadOnly():
                edit.setText(text)
                edit.setFocus()
                edit.setCursorPosition(cursor)
            return

    # ---- column widths ----------------------------------------------------------------

    def _wanted(self) -> dict[int, int]:
        """What each column's cells want (ColumnFit adds the titles); the names within
        NAME_WIDTH (a dragged width is not held to it)."""
        widths = {c: self.table.sizeHintForColumn(c) for c in range(len(self.COLUMNS)) if c != NOTE}
        low, high = NAME_WIDTH
        widths[NAME] = min(max(widths[NAME], self._name_width(), low), high)
        return widths

    def _name_width(self) -> int:
        """Cell widgets do not take part in content sizing: the names are measured, in the
        field's own font (the style sheet's, larger than the table's), plus the cell margins
        and the field's padding."""
        widest = 0
        for row in range(self.table.rowCount()):
            edit = self.table.cellWidget(row, NAME).findChild(QLineEdit)
            if isinstance(edit, QLineEdit):
                edit.ensurePolished()
                widest = max(widest, edit.fontMetrics().horizontalAdvance(edit.text()) + 40)
        return widest


def _cell(widget: QWidget, left: int = 0) -> QWidget:
    box = QWidget()
    row = QHBoxLayout(box)
    row.setContentsMargins(left, 0, 4, 0)
    row.addWidget(widget)
    return box


class _ChangesDelegate(QStyledItemDelegate):
    """Paints a Changes cell from its RUNS_ROLE parts: the major changes (the target, the
    framework, the project) in the accent colour, the rest in the item's own colour, cut
    off with "..." at the cell's end like the other cells."""

    def __init__(self, table: QTableWidget, owner: Owner) -> None:
        super().__init__(table)
        self._table = table
        self._owner = owner

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        runs = index.data(RUNS_ROLE)
        if not runs:
            super().paint(painter, option, index)
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        widget = self._table
        style = widget.style()
        plain = opt.palette.text().color()
        opt.text = ""
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, widget)
        area = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, widget)
        margin = style.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, None, widget) + 1
        area = area.adjusted(margin, 0, -margin, 0)
        metrics = opt.fontMetrics
        accent = QColor(self._owner.palette.accent)
        painter.save()
        painter.setFont(opt.font)
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        x = area.left()
        for text, major in runs:
            room = area.right() + 1 - x
            width = metrics.horizontalAdvance(text)
            cut = width > room
            if cut:  # the last part shown: it ends in "..."
                text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(room, 0))
                width = metrics.horizontalAdvance(text)
            painter.setPen(accent if major else plain)
            painter.drawText(QRect(x, area.top(), width, area.height()), align, text)
            x += width
            if cut:
                break
        painter.restore()
