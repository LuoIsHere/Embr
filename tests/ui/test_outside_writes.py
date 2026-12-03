"""What another Embr process (the command line) writes shows up without selecting the
firmware again: records and versions through the database's data_version, project and
firmware files through their names, modification times and sizes, on activation and at
every refresh round."""

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QLabel, QPushButton

from embr.app import versions as app_versions
from embr.app.context import AppContext, open_context
from embr.app.tracking import Tracker
from embr.app.versions import BuildVersions
from embr.core.history import FlashRecord, Operation, RecordResult
from embr.core.storage.ids import new_id
from embr.core.versions import Origin
from embr.ui.window import EmbrWindow

SAMPLE = Path(__file__).parents[1] / "fixtures/idf/esp32s3_hello"


@pytest.fixture(autouse=True)
def no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def read_state(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)


@pytest.fixture
def other(window: EmbrWindow) -> Iterator[AppContext]:
    """The command line's own connection to the same data folder."""
    context = open_context(window.context.paths, cli=True)
    yield context
    context.close()


@pytest.fixture
def refreshes(window: EmbrWindow, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []
    changed, refresh_tree = window.changed, window.refresh_tree

    def counted_changed() -> None:
        calls.append("changed")
        changed()

    def counted_tree() -> None:
        calls.append("tree")
        refresh_tree()

    monkeypatch.setattr(window, "changed", counted_changed)
    monkeypatch.setattr(window, "refresh_tree", counted_tree)
    return calls


def _record(firmware_id: str, origin: str) -> FlashRecord:
    return FlashRecord(
        id=new_id(),
        operation=Operation.FLASH,
        timestamp="2026-11-30T10:00:00",
        result=RecordResult.OK,
        firmware_id=firmware_id,
        port="COM7",
        origin=origin,
    )


def _record_rows(window: EmbrWindow) -> int:
    rows = window.firmware_view.records.list
    widgets = [w for i in range(rows.count()) if (item := rows.itemAt(i)) and (w := item.widget())]
    return sum(1 for w in widgets if not isinstance(w, QPushButton))


def _sidebar_ids(window: EmbrWindow) -> set[str]:
    tree = window.sidebar_panel.tree
    found: set[str] = set()
    for index in range(tree.topLevelItemCount()):
        node = tree.node(tree.topLevelItem(index))
        if node is not None and node.firmware_id is not None:
            found.add(node.firmware_id)
    return found


def test_records_another_process_wrote_appear(
    window: EmbrWindow, other: AppContext, refreshes: list[str]
) -> None:
    firmware = window.library.create_firmware("fw").id
    window.select_firmware(firmware)
    window.context.history.add(_record(firmware, "gui"))
    window.select_firmware(firmware)
    assert _record_rows(window) == 1
    window.recheck.look_outside()  # the firmware file this window created: the sidebar
    refreshes.clear()

    window.recheck.look_outside()  # nothing written since: nothing rebuilt
    assert refreshes == []

    other.history.add(_record(firmware, "cli"))
    window.recheck.look_outside()
    assert refreshes[0] == "changed"
    assert _record_rows(window) == 2


def test_versions_another_process_wrote_appear(
    window: EmbrWindow, other: AppContext, tmp_path: Path
) -> None:
    shutil.copytree(SAMPLE, tmp_path / "hello")
    firmware = window.library.import_idf(tmp_path / "hello/build").id
    window.select_firmware(firmware)
    assert window.firmware_view.versions.shown == []

    cli = BuildVersions(other, Tracker(other, persist=False))
    version = cli.backup(firmware, origin=Origin.CLI)
    window.recheck.look_outside()
    assert [v.id for v in window.firmware_view.versions.shown] == [version.id]


def test_this_window_s_own_writes_rebuild_nothing(window: EmbrWindow, refreshes: list[str]) -> None:
    firmware = window.library.create_firmware("fw").id
    window.select_firmware(firmware)
    window.recheck.look_outside()  # the firmware file just created
    refreshes.clear()
    window.context.history.add(_record(firmware, "gui"))  # data_version stays
    window.recheck.look_outside()
    assert refreshes == []
    window.library.rename_firmware(firmware, "renamed here")  # the file changes, but here
    window.library.set_param(firmware, "erase_all", True)
    window.recheck.look_outside()
    assert refreshes == []


def test_a_firmware_file_another_process_created_shows_in_the_sidebar(
    window: EmbrWindow, other: AppContext, refreshes: list[str]
) -> None:
    created = other.firmware.create("from the command line").id
    assert created not in _sidebar_ids(window)
    window.recheck.look_outside()
    assert refreshes[0] == "changed"
    assert created in _sidebar_ids(window)


def _sidebar_texts(window: EmbrWindow) -> set[str]:
    """The labels of the top-level rows (standalone firmware are top-level)."""
    tree = window.sidebar_panel.tree
    found: set[str] = set()
    for index in range(tree.topLevelItemCount()):
        item = tree.topLevelItem(index)
        assert item is not None
        row = tree.itemWidget(item, 0)
        found.update(label.text() for label in row.findChildren(QLabel))
    return found


def test_a_rename_by_another_process_shows_in_the_sidebar_and_the_page(
    window: EmbrWindow, other: AppContext, refreshes: list[str]
) -> None:
    firmware = window.library.create_firmware("fw").id
    window.select_firmware(firmware)
    window.recheck.look_outside()
    refreshes.clear()
    other.firmware.rename(firmware, "renamed by the command line")  # same file names
    window.recheck.look_outside()
    assert refreshes[0] == "changed"
    assert "renamed by the command line" in _sidebar_texts(window)
    assert window.selection == ("firmware", firmware)


def test_a_selection_another_process_deleted_leaves_a_blank_page_and_a_note(
    window: EmbrWindow, other: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    notes: list[tuple[str, str]] = []

    def note(level: str, text: str) -> None:
        notes.append((level, text))

    monkeypatch.setattr(window, "note", note)
    project = window.library.create_project("station").id
    window.select_project(project)
    window.recheck.look_outside()
    other.projects.delete(project, other.firmware)
    window.recheck.look_outside()
    assert window.selection is None
    assert window.pages.currentWidget() is window.empty_view
    assert notes == [("info", "[library] the project shown was deleted by another Embr process")]


def test_nothing_is_rebuilt_during_a_job_and_the_change_waits(
    window: EmbrWindow, other: AppContext, refreshes: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    firmware = window.library.create_firmware("fw").id
    window.select_firmware(firmware)
    window.recheck.look_outside()
    refreshes.clear()
    other.history.add(_record(firmware, "cli"))
    monkeypatch.setattr(window, "busy", lambda: True)
    window.recheck.look_outside()
    assert refreshes == []
    monkeypatch.setattr(window, "busy", lambda: False)
    window.recheck.look_outside()  # found once the job has ended
    assert refreshes[0] == "changed"


def test_activation_looks_outside(
    window: EmbrWindow, other: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    looked: list[None] = []
    monkeypatch.setattr(window.recheck, "look_outside", lambda: looked.append(None))
    monkeypatch.setattr(window, "isActiveWindow", lambda: True)
    window.changeEvent(QEvent(QEvent.Type.ActivationChange))
    assert looked == [None]
