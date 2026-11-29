"""Viewing a stored build version, driven offscreen on a real window: entered by a double
click or View this version, shown in the banner, the header and read-only entries, checked
and flashed as itself, and left in every way it may end. git is never run."""

import shutil
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit

from embr.app import versions as app_versions
from embr.app.checklist import CheckItem, CheckState
from embr.core.firmware.model import Firmware
from embr.core.serial import ConnectionType, PortInfo
from embr.core.versions import Origin, Version
from embr.ui.window import EmbrWindow
from embr.ui.workspace.header import NOTES_GAP
from embr.ui.workspace.view import VERSIONS_TAB

# pyright: reportPrivateUsage=false

SAMPLE = Path(__file__).parents[1] / "fixtures/idf/esp32s3_hello"
UART = PortInfo(
    device="COM7",
    vid=0x10C4,
    pid=0xEA60,
    serial_number="0001",
    description="USB to UART bridge",
    connection=ConnectionType.UART_BRIDGE,
    otg_chip=None,
)


@pytest.fixture(autouse=True)
def no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def read_state(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)


def _viewed(window: EmbrWindow, tmp_path: Path) -> tuple[str, Version]:
    """A tracked build backed up once, selected, its version viewed."""
    shutil.copytree(SAMPLE, tmp_path / "hello")
    firmware_id = window.library.import_idf(tmp_path / "hello/build").id
    version = window.library.versions.backup(firmware_id, origin=Origin.MANUAL)
    window.select_firmware(firmware_id)
    window.firmware_view.versions.version_action.emit("view", version.id)
    return firmware_id, version


def _header_texts(window: EmbrWindow) -> list[str]:
    return [w.text() for w in window.header.findChildren(QLabel)]


def test_a_double_click_shows_the_version(window: EmbrWindow, tmp_path: Path) -> None:
    shutil.copytree(SAMPLE, tmp_path / "hello")
    firmware_id = window.library.import_idf(tmp_path / "hello/build").id
    version = window.library.versions.backup(firmware_id, origin=Origin.MANUAL)
    window.select_firmware(firmware_id)
    tab = window.firmware_view.versions
    _, actions = tab.menu_for(tab.shown[0])
    assert next(iter(actions)) == "view" and actions["view"].text() == "View this version"

    tab.table.cellDoubleClicked.emit(0, 2)  # the Created cell, not an input field
    assert window.viewing_version() == version


def test_the_page_shows_the_version_read_only(window: EmbrWindow, tmp_path: Path) -> None:
    firmware_id, version = _viewed(window, tmp_path)
    view = window.firmware_view
    banner = view.banner

    assert not banner.isHidden()
    assert banner.text.text() == f"Viewing version #1 <b>{version.name}</b> (read-only)"
    assert banner.action.text() == "Back to current build"
    assert f"#1 {version.name}" in _header_texts(window)
    assert window.library.firmware(firmware_id).name in _header_texts(window)
    entries = view.entries
    assert entries.add_row.isHidden()
    field = entries.table.cellWidget(0, 1).findChild(QLineEdit)
    assert isinstance(field, QLineEdit) and field.isReadOnly()
    shown = entries._firmware
    assert shown is not None and shown.read_only
    assert {e.file for e in shown.entries} == {f"archive:{e.sha256}" for e in version.entries}


def test_the_checks_are_those_of_the_version(
    window: EmbrWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    firmware_id, version = _viewed(window, tmp_path)
    shown: list[list[CheckItem] | None] = []
    monkeypatch.setattr(window.connection, "show_checks", shown.append)
    app = next(e for e in version.entries if e.kind == "app")
    (window.context.paths.archive / f"{app.sha256}.bin").unlink()

    window.right_panel.refresh()
    items = shown[-1]
    assert items is not None
    assert not [i for i in items if i.title.startswith("Build")]  # no build item for a version
    assert [i for i in items if i.state == CheckState.REFUSE]
    window.leave_version()
    items = shown[-1]
    assert items is not None and not [i for i in items if i.state == CheckState.REFUSE]
    assert window.viewing_version() is None and firmware_id


def test_flash_writes_the_version(
    window: EmbrWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    firmware_id, version = _viewed(window, tmp_path)
    calls: list[tuple[Firmware, str | None]] = []

    def flash_firmware(firmware: Firmware, *_args: Any, version_id: str | None = None) -> None:
        calls.append((firmware, version_id))

    def flash(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("the current build was flashed")

    monkeypatch.setattr(window.connection, "selected_port", lambda: UART)
    monkeypatch.setattr(window.ops, "flash_firmware", flash_firmware)
    monkeypatch.setattr(window.ops, "flash", flash)
    window.jobs.flash_or_cancel()

    ((firmware, version_id),) = calls
    assert version_id == version.id
    assert firmware.id == firmware_id and firmware.read_only
    assert [e.sha256 for e in firmware.entries] == [e.sha256 for e in version.entries]


def test_ways_the_viewing_ends(window: EmbrWindow, tmp_path: Path) -> None:
    firmware_id, version = _viewed(window, tmp_path)
    view = window.firmware_view

    view.tab_group.button(VERSIONS_TAB).click()  # switching tabs keeps it
    assert window.viewing_version() == version
    view.banner.action.click()
    assert window.viewing_version() is None
    assert not view.entries.add_row.isHidden()

    window.view_version(version.id)
    other = window.library.create_firmware("other")
    window.select_firmware(other.id)
    window.select_firmware(firmware_id)
    assert window.viewing_version() is None

    window.view_version(version.id)
    window.library.versions.delete([version.id])
    window.changed()
    assert window.viewing_version() is None
    assert view.banner.isHidden() or "Viewing version" not in view.banner.text.text()

    again = window.library.versions.backup(firmware_id, origin=Origin.MANUAL)
    window.view_version(again.id)
    window.clear_selection()
    assert window.viewing_version() is None


def test_a_rename_updates_the_banner_and_header(window: EmbrWindow, tmp_path: Path) -> None:
    _, version = _viewed(window, tmp_path)
    window.context.versions.rename(version.id, "Customer demo")
    window.changed()
    assert "Customer demo" in window.firmware_view.banner.text.text()
    assert "#1 Customer demo" in _header_texts(window)


def test_the_gap_above_the_banner_is_kept_only_while_it_shows(
    window: EmbrWindow, tmp_path: Path
) -> None:
    _viewed(window, tmp_path)
    view = window.firmware_view
    assert not view.banner.isHidden() and view._body.contentsMargins().top() == 10
    window.leave_version()
    assert view.banner.isHidden() and view._body.contentsMargins().top() == 0


def test_the_notes_follow_the_files_updated_time(window: EmbrWindow, tmp_path: Path) -> None:
    _viewed(window, tmp_path)
    window.leave_version()
    window.resize(3000, 800)  # wider than the notes may grow
    window.show()
    QApplication.processEvents()
    header = window.header
    header.files_updated.setText("Files updated 17:06:07")
    header.files_updated.show()
    QApplication.processEvents()
    shown = header.files_updated
    assert shown.width() <= shown.sizeHint().width()  # no blank stretch after its text
    assert header.notes.x() - (shown.x() + shown.width()) == NOTES_GAP
