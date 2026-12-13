"""A very wide window (3000 px): the side panels keep their width and the centre takes the
rest; in the centre only the chosen parts grow (the tables, the header's notes and the
forms and record list up to their limits, the banner and Versions text lines), so no
button, tag or label drifts away from what it belongs to. Column widths inside the
tables are covered by test_column_fit."""

import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QLabel,
    QLineEdit,
    QTableWidget,
    QWidget,
)

from embr.app import versions as app_versions
from embr.ui.theme import FORM_WIDTH, RECORDS_WIDTH
from embr.ui.window import EmbrWindow
from embr.ui.workspace.header import NOTES_WIDTH

SAMPLE = Path(__file__).parents[1] / "fixtures/idf/esp32s3_hello"
NORMAL, WIDE = 1440, 3000
UNLIMITED = 1 << 24
CONTROLS = (QLabel, QAbstractButton, QComboBox, QLineEdit)


@pytest.fixture(autouse=True)
def no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def read_state(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)


def _settle() -> None:
    for _ in range(3):
        QCoreApplication.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)


def _hello(window: EmbrWindow, tmp_path: Path) -> tuple[str, str]:
    """A project and a tracking firmware in it, with tags and one version; selected."""
    shutil.copytree(SAMPLE, tmp_path / "hello")
    library = window.library
    project = library.create_project("Station").id
    firmware = library.import_idf(tmp_path / "hello/build", name="hello", project_id=project).id
    library.set_param(firmware, "tags", ["release", "bench"])
    library.versions.backup(firmware, origin=app_versions.Origin.MANUAL, note="first")
    window.show()
    window.select_firmware(firmware)
    return project, firmware


def _inside(widget: QWidget, area: QWidget) -> bool:
    return area is widget or area.isAncestorOf(widget)


def _wrongly_grown(
    window: EmbrWindow,
    areas: tuple[QWidget, ...],
    limits: tuple[tuple[QWidget, int], ...],
    free: tuple[QWidget, ...] = (),
) -> list[tuple[str, int, int | None]]:
    """The controls shown in `areas` that are wider in a WIDE window than in a NORMAL one,
    leaving out those inside `free` and those inside a `limits` area that stay within its
    width. Each as (control, width in the wide window, limit or None)."""
    widths: dict[QWidget, list[int]] = {}
    for size in (NORMAL, WIDE):
        window.resize(size, 1000)
        _settle()
        assert window.width() == size
        for area in areas:
            for widget in area.findChildren(QWidget):
                if isinstance(widget, CONTROLS) and widget.isVisibleTo(window):
                    widths.setdefault(widget, []).append(widget.width())
    wrong: list[tuple[str, int, int | None]] = []
    for widget, shown in widths.items():
        if len(shown) < 2 or shown[1] <= shown[0] or any(_inside(widget, f) for f in free):
            continue
        limit = next((w for area, w in limits if _inside(widget, area)), None)
        if limit is None or shown[1] > limit:
            text = widget.text() if isinstance(widget, (QLabel, QAbstractButton, QLineEdit)) else ""
            wrong.append((f"{type(widget).__name__} {text[:40]!r}", shown[1], limit))
    return wrong


def test_the_side_panels_keep_their_width_and_the_centre_takes_the_rest(
    window: EmbrWindow, tmp_path: Path
) -> None:
    _hello(window, tmp_path)
    sizes: list[list[int]] = []
    for size in (NORMAL, WIDE):
        window.resize(size, 1000)
        _settle()
        sizes.append(window.columns.sizes())
    (side, centre, right), (wide_side, wide_centre, wide_right) = sizes
    assert (wide_side, wide_right) == (side, right)
    assert wide_centre - centre == WIDE - NORMAL


def test_on_each_firmware_page_only_the_chosen_parts_grow(
    window: EmbrWindow, tmp_path: Path
) -> None:
    _hello(window, tmp_path)
    view = window.firmware_view
    view.banner.show_text("The build changed since it was last confirmed.", "Confirm")
    # the text lines that take their whole row (a button after them sits at the row's
    # end), and the tables
    free = (view.banner.text, view.versions.rules, view.versions.footer)
    free += tuple(view.findChildren(QTableWidget))
    limits = (
        (window.header.notes, NOTES_WIDTH),
        (view.params, FORM_WIDTH),
        (view.records, RECORDS_WIDTH),
    )
    for page in range(view.pages.count()):
        view.pages.setCurrentIndex(page)
        _settle()
        assert view.banner.text.isVisibleTo(window)
        assert (page, _wrongly_grown(window, (window.header, view), limits, free)) == (page, [])


def test_the_project_page_form_stops_at_its_width(window: EmbrWindow, tmp_path: Path) -> None:
    project, _firmware = _hello(window, tmp_path)
    window.select_project(project)
    _settle()
    limits = ((window.header.notes, NOTES_WIDTH), (window.project_view, FORM_WIDTH))
    assert _wrongly_grown(window, (window.header, window.project_view), limits) == []
