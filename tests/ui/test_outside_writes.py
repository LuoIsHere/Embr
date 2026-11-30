"""What another Embr process (the command line) writes shows up without selecting the
firmware again: records and versions through the database's data_version, new firmware
files through the file names, on activation and at every refresh round."""

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QPushButton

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


def test_a_firmware_file_another_process_created_shows_in_the_sidebar(
    window: EmbrWindow, other: AppContext, refreshes: list[str]
) -> None:
    created = other.firmware.create("from the command line").id
    assert created not in _sidebar_ids(window)
    window.recheck.look_outside()
    assert refreshes == ["tree"]  # only the sidebar
    assert created in _sidebar_ids(window)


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
