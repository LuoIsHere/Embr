"""ColumnFit: columns get their content width or give way step by step; Note takes the rest;
when even the narrowest widths do not fit, the table scrolls sideways pixel by pixel and
grows by its scroll bar; dragged widths are kept and saved."""

from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QAbstractItemView, QApplication, QTableWidget

from embr.core.storage.settings import Settings
from embr.ui.column_fit import ColumnFit
from embr.ui.widgets import plain_table

ROW = 30
WANTED = {0: 200, 1: 300, 2: 150}
NOTE = 3
NOTE_MIN = 100


class Rig:
    def __init__(self, settings: Settings, kept: Mapping[int, int] | None = None) -> None:
        self.table = QTableWidget(2, 4)
        self.table.setHorizontalHeaderLabels(["A", "B", "C", "Note"])
        plain_table(self.table, ROW)
        self.steps = [(1, 200), (0, 120), (1, 80)]
        self.fit = ColumnFit(
            self.table,
            stretch=NOTE,
            stretch_min=NOTE_MIN,
            draggable=(0, 1, 2),
            settings=settings,
            key="test_columns",
            wanted=lambda: WANTED,
            steps=lambda: self.steps,
            kept=lambda: kept or {},
        )

    def show(self, viewport: int) -> None:
        self.table.show()
        frame = self.table.width() - self.table.viewport().width()
        self.table.resize(viewport + frame, 200)
        QApplication.processEvents()
        self.fit.fit_height()
        self.fit.fit()
        QApplication.processEvents()

    def widths(self) -> list[int]:
        return [self.table.columnWidth(c) for c in range(4)]


@pytest.fixture
def settings(qapp: QCoreApplication, tmp_path: Path) -> Iterator[Settings]:
    yield Settings(tmp_path / "settings.ini", tmp_path / "backup")


def test_every_column_gets_its_content_and_note_the_rest(settings: Settings) -> None:
    rig = Rig(settings)
    rig.show(1000)
    viewport = rig.table.viewport().width()
    assert rig.widths()[:3] == [200, 300, 150]
    assert sum(rig.widths()) == viewport and not rig.fit.overflow


def test_columns_give_way_in_their_steps(settings: Settings) -> None:
    rig = Rig(settings)
    rig.show(550 + NOTE_MIN)  # 100 too narrow: the first step gives it
    assert rig.widths()[:3] == [200, 200, 150]
    rig.show(400 + NOTE_MIN)  # the first two steps give 180, then the third gives 70
    assert rig.widths()[:3] == [120, 130, 150]
    assert not rig.fit.overflow


def test_a_column_never_gets_narrower_than_its_title(settings: Settings) -> None:
    rig = Rig(settings)
    rig.table.setHorizontalHeaderLabels(["A long column title that needs room", "B", "C", "Note"])
    title = rig.table.horizontalHeader().sectionSizeHint(0)
    assert title > WANTED[0]
    rig.show(1000)
    assert rig.widths()[0] == title  # wider than its cells want
    rig.show(300)
    assert rig.widths()[0] == title  # and it does not give way below it


def test_too_narrow_the_table_scrolls_pixel_by_pixel(settings: Settings) -> None:
    rig = Rig(settings)
    rig.show(1000)
    tall = rig.table.height()
    rig.show(300)
    assert rig.fit.overflow
    assert rig.widths() == [120, 80, 150, NOTE_MIN]  # every column at its narrowest
    table = rig.table
    assert table.horizontalScrollMode() == QAbstractItemView.ScrollMode.ScrollPerPixel
    assert table.horizontalScrollBar().maximum() == sum(rig.widths()) - table.viewport().width()
    assert table.height() == tall + table.horizontalScrollBar().sizeHint().height()
    rig.show(1000)
    assert not rig.fit.overflow and table.height() == tall


def test_a_dragged_width_is_kept_and_saved(settings: Settings) -> None:
    rig = Rig(settings)
    rig.show(1000)
    rig.table.horizontalHeader().resizeSection(2, 90)  # as a user dragging the edge
    assert rig.widths()[2] == 90
    assert settings.get("ui", "test_columns") == "0,0,90"
    assert Rig(settings).fit.chosen == {2: 90}


def test_a_kept_width_holds_against_a_narrow_drag(settings: Settings) -> None:
    rig = Rig(settings, kept={0: 180})
    rig.show(1000)
    rig.table.horizontalHeader().resizeSection(0, 60)
    assert rig.widths()[0] == 180
