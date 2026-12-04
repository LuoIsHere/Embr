"""Text cut off for lack of room is shown whole on hover: table cells (with no tooltip of
their own) and the line edits set up with tip_when_cut(). Text that fits shows no tooltip.
In the sidebar a firmware's state icon is the last thing in its row, whatever else is shown."""

# pyright: reportPrivateUsage=false

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import QApplication, QLineEdit, QTableWidget, QTableWidgetItem, QWidget

from embr.ui import widgets
from embr.ui.sidebar import Row
from embr.ui.widgets import IconLabel, plain_table, tip_when_cut
from embr.ui.window import EmbrWindow

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "idf" / "esp32_hello" / "build"
LONG = "Before the sensor fix: the humidity readings drift after a few hours in the sun"


class Shown:
    """What QToolTip.showText() was asked to show (offscreen there is no tooltip to read)."""

    def __init__(self) -> None:
        self.texts: list[str] = []

    def showText(self, _pos: QPoint, text: str, _widget: QWidget | None = None) -> None:
        self.texts.append(text)

    def hideText(self) -> None:
        pass


@pytest.fixture
def shown(monkeypatch: pytest.MonkeyPatch) -> Iterator[Shown]:
    fake = Shown()
    monkeypatch.setattr(widgets, "QToolTip", fake)
    yield fake


def _hover(widget: QWidget, at: QPoint) -> bool:
    event = QHelpEvent(QEvent.Type.ToolTip, at, widget.mapToGlobal(at))
    return QApplication.sendEvent(widget, event)


def _table(text: str, *, tip: str = "") -> QTableWidget:
    table = QTableWidget(1, 1)
    plain_table(table, 30)
    item = QTableWidgetItem(text)
    if tip:
        item.setToolTip(tip)
    table.setItem(0, 0, item)
    table.setColumnWidth(0, 120)
    table.resize(200, 100)
    table.show()
    QApplication.processEvents()
    return table


def _cell(table: QTableWidget) -> QPoint:
    return table.visualRect(table.model().index(0, 0)).center()


def test_a_cut_cell_shows_its_whole_text(qapp: QCoreApplication, shown: Shown) -> None:
    table = _table(LONG)
    assert _hover(table.viewport(), _cell(table))
    assert shown.texts == [LONG]


def test_a_cell_that_fits_shows_nothing(qapp: QCoreApplication, shown: Shown) -> None:
    table = _table("v1.2")
    _hover(table.viewport(), _cell(table))
    assert shown.texts == []


def test_a_cell_keeps_its_own_tooltip(qapp: QCoreApplication, shown: Shown) -> None:
    table = _table(LONG, tip="its own")
    _hover(table.viewport(), _cell(table))
    assert shown.texts == []  # left to the view, which shows the item's own tooltip


def _field(text: str, width: int, *, tip: str = "") -> QLineEdit:
    edit = QLineEdit(text)
    edit.setToolTip(tip)
    tip_when_cut(edit)
    edit.resize(width, 28)
    edit.show()
    QApplication.processEvents()
    return edit


def test_a_cut_field_shows_its_whole_text_then_its_own_tip(
    qapp: QCoreApplication, shown: Shown
) -> None:
    edit = _field(LONG, 120, tip="Double-click to edit")
    assert _hover(edit, QPoint(10, 10))
    assert shown.texts == [f"{LONG}\n\nDouble-click to edit"]


def test_a_field_that_fits_keeps_its_own_tip(qapp: QCoreApplication, shown: Shown) -> None:
    edit = _field("v1.2", 300, tip="Double-click to edit")
    at = QPoint(10, 10)
    event = QHelpEvent(QEvent.Type.ToolTip, at, edit.mapToGlobal(at))
    assert widgets._cut_tips is not None
    assert not widgets._cut_tips.eventFilter(edit, event)  # passed on to the field
    assert shown.texts == []


def _widget(row: Row, index: int) -> QWidget | None:
    item = row.meta.itemAt(index)
    return item.widget() if item is not None else None


def test_the_state_icon_ends_the_row(window: EmbrWindow, tmp_path: Path) -> None:
    folder = tmp_path / "files"
    folder.mkdir()
    files = [shutil.copyfile(image, folder / image.name) for image in FIXTURE.rglob("*.bin")]
    window.library.create_from_files(files, name="Field test build")
    files[-1].unlink()  # missing: the row shows the state icon
    window.resize(1280, 700)
    window.show()
    window.changed()
    QApplication.processEvents()
    tree = window.sidebar_panel.tree
    items = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    rows = [tree.itemWidget(item, 0) for item in items if item is not None]
    row = next(r for r in rows if isinstance(r, Row) and r.meta.count())
    meta = [w for i in range(row.meta.count()) if (w := _widget(row, i)) is not None]
    assert isinstance(meta[-1], IconLabel)
    assert not any(isinstance(w, IconLabel) for w in meta[:-1])
    assert len(meta) > 1  # the chip label before it
