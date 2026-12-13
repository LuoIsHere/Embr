"""The command line's organizing commands while the window is open on the same data folder:
each change shows in the sidebar or on the page at the next look outside, and what the
window itself changed in between is kept (both write through the documents lock). The
command line runs in this process here; its stores are its own, so for the window its
writes are another process's."""

import shutil
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from PySide6.QtWidgets import QLabel, QTreeWidgetItem

from embr import cli
from embr.app import versions as app_versions
from embr.core.serial import ConnectionType, PortInfo
from embr.core.storage import paths as storage_paths
from embr.core.versions import Origin
from embr.ui.window import EmbrWindow

SAMPLE = Path(__file__).parents[1] / "fixtures/idf/esp32s3_hello"
APP = "hello_esp32s3.bin"


@pytest.fixture(autouse=True)
def no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def read_state(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)


@pytest.fixture
def command(
    window: EmbrWindow, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Iterator[Callable[..., None]]:
    """Runs embr-cli on the window's data folder; fails on any exit code but 0."""
    monkeypatch.setattr(storage_paths, "default_root", lambda: window.context.paths.root)

    def run(*args: str) -> None:
        code = cli.main(list(args))
        captured = capsys.readouterr()
        assert code == 0, (args, captured.out, captured.err)

    yield run


def _texts(window: EmbrWindow) -> set[str]:
    """The labels of every sidebar row."""
    tree = window.sidebar_panel.tree
    found: set[str] = set()

    def visit(item: QTreeWidgetItem) -> None:
        row = tree.itemWidget(item, 0)
        found.update(label.text() for label in row.findChildren(QLabel))
        for index in range(item.childCount()):
            child = item.child(index)
            if child is not None:
                visit(child)

    for index in range(tree.topLevelItemCount()):
        top = tree.topLevelItem(index)
        assert top is not None
        visit(top)
    return found


def test_organizing_from_the_command_line_beside_the_window(
    window: EmbrWindow, command: Callable[..., None], tmp_path: Path
) -> None:
    shutil.copytree(SAMPLE, tmp_path / "hello")
    library = window.library
    station = library.create_project("Station").id
    library.add_group(station, "board")
    firmware = library.import_idf(
        tmp_path / "hello/build", name="hello", project_id=station, device="board"
    ).id
    library.versions.backup(firmware, origin=Origin.MANUAL)
    window.select_firmware(firmware)
    window.recheck.look_outside()

    def looked() -> None:
        window.recheck.look_outside()
        assert window.selection == ("firmware", firmware)

    command("project", "rename", "Station", "Lab")
    looked()
    assert "Lab" in _texts(window) and "Station" not in _texts(window)

    library.set_param(firmware, "erase_all", True)  # the window's own change
    command("firmware", "notes", firmware, "from the command line")
    looked()
    shown = library.firmware(firmware)
    assert (shown.notes, shown.erase_all) == ("from the command line", True)

    command("firmware", "rename", firmware, "S3 main")
    command("group", "rename", "Lab", "board", "s3")
    command("firmware", "tags", firmware, "--set", "bench")
    looked()
    assert {"S3 main", "s3"} <= _texts(window)
    assert library.firmware(firmware).tags == ["bench"]

    command("build-version", "pin", firmware, "1")
    command("build-version", "rename", firmware, "1", "release")
    looked()
    (version,) = window.firmware_view.versions.shown
    assert (version.pinned, version.name) == (True, "release")

    library.set_param(firmware, "notes", "from the window")
    command("entry", "disable", firmware, APP)
    looked()
    page = window.firmware_view.entries._firmware  # pyright: ignore[reportPrivateUsage]
    assert page is not None
    assert {e.name: e.enabled for e in page.entries}[APP] is False  # the page was rebuilt
    assert library.firmware(firmware).notes == "from the window"

    command("firmware", "move", firmware, "--standalone")
    command("group", "remove", "Lab", "s3", "--yes")
    looked()
    assert library.firmware(firmware).project_id is None
    assert "s3" not in _texts(window)

    command("firmware", "delete", firmware, "--yes")
    command("project", "delete", "Lab", "--yes")
    window.recheck.look_outside()
    assert window.selection is None
    assert "Lab" not in _texts(window) and "S3 main" not in _texts(window)


def test_using_a_firmware_the_command_line_deleted_before_the_window_looked(
    window: EmbrWindow, command: Callable[..., None], tmp_path: Path
) -> None:
    """Between two looks outside, the page still shows a firmware the command line deleted:
    Flash and the firmware menu look outside then (the log says why, the page goes blank)
    instead of failing."""
    shutil.copytree(SAMPLE, tmp_path / "hello")
    firmware = window.library.import_idf(tmp_path / "hello/build", name="hello").id
    window.select_firmware(firmware)
    window.recheck.look_outside()
    port = PortInfo(
        "COM7", 0x10C4, 0xEA60, "0001", "USB to UART bridge", ConnectionType.UART_BRIDGE, None
    )
    window.connection.set_ports((port,))
    combo = window.connection.port
    combo.setCurrentIndex(next(i for i in range(combo.count()) if combo.itemData(i) == 0))
    assert window.connection.selected_port() == port
    command("firmware", "delete", firmware, "--yes")
    assert window.selection == ("firmware", firmware)  # not looked yet
    window.jobs.flash_or_cancel()
    assert window.selection is None
    assert not window.ops.busy

    again = window.library.import_idf(tmp_path / "hello/build", name="hello").id
    window.select_firmware(again)
    window.recheck.look_outside()
    command("firmware", "delete", again, "--yes")
    window.library_actions.firmware_action("duplicate")
    assert window.selection is None
