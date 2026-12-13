"""A short or narrow window: the log gives up its height before the workspace does, the
hint above Flash names the checks that refuse when they may be scrolled out of sight, and
the firmware's own tags give way to a "+N" tag before any tag is cut."""

import datetime
import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QLabel

from embr.app import versions as app_versions
from embr.core.flasher.checks import SecurityState
from embr.core.flasher.protocol import InfoEvent
from embr.core.serial import ConnectionType, PortInfo
from embr.ui.adapters import settings as ui_settings
from embr.ui.log_panel import LOG_HEIGHT, WORKSPACE_ROOM
from embr.ui.window import EmbrWindow

SAMPLE = Path(__file__).parents[1] / "fixtures/idf/esp32s3_hello"
UART = PortInfo(
    "COM7", 0x10C4, 0xEA60, "0001", "USB to UART bridge", ConnectionType.UART_BRIDGE, None
)


@pytest.fixture(autouse=True)
def no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def read_state(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)


def _settle() -> None:
    for _ in range(3):
        QCoreApplication.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)


def _hello(
    window: EmbrWindow, tmp_path: Path, tags: list[str] | None = None, name: str = "hello"
) -> str:
    shutil.copytree(SAMPLE, tmp_path / "hello")
    firmware = window.library.import_idf(tmp_path / "hello/build", name=name).id
    if tags:
        window.library.set_param(firmware, "tags", tags)
    window.select_firmware(firmware)
    return firmware


def test_the_log_gives_way_in_a_short_window_and_comes_back(window: EmbrWindow) -> None:
    split = window.center_split
    window.show()
    window.resize(1200, 900)
    _settle()
    assert split.sizes()[1] == LOG_HEIGHT[1]
    window.setMinimumSize(0, 0)  # as on a small screen at 150 %
    window.resize(1200, 512)
    _settle()
    workspace, log = split.sizes()
    assert log == LOG_HEIGHT[0] or workspace == WORKSPACE_ROOM
    assert log < LOG_HEIGHT[1] and workspace >= WORKSPACE_ROOM - LOG_HEIGHT[0]
    assert split.wanted_sizes()[1] == LOG_HEIGHT[1]  # kept in the settings as given
    window.resize(1200, 900)
    _settle()
    assert split.sizes()[1] == LOG_HEIGHT[1]


def test_a_dragged_log_height_is_the_one_kept(window: EmbrWindow) -> None:
    split = window.center_split
    window.show()
    window.resize(1200, 900)
    _settle()
    total = sum(split.sizes())
    split.moveSplitter(total - 300, 1)  # as a drag of the handle does
    _settle()
    assert split.log_wanted == split.sizes()[1]
    wanted = split.log_wanted
    window.close()
    saved = ui_settings.load_ints(window.context.settings, "log")
    assert saved is not None and saved[1] == wanted


def test_the_hint_above_flash_names_the_checks_that_refuse(
    window: EmbrWindow, tmp_path: Path
) -> None:
    _hello(window, tmp_path)
    connection = window.connection
    connection.set_ports((UART,))
    combo = connection.port
    combo.setCurrentIndex(next(i for i in range(combo.count()) if combo.itemData(i) == 0))
    window.right_panel.port_changed()
    security = SecurityState(secure_download_mode=False, flash_encryption=False, secure_boot=False)
    board = InfoEvent(
        chip="esp32",  # the firmware is for an esp32s3
        revision="v3.0",
        major=3,
        minor=0,
        mac="aa:bb:cc:00:00:01",
        flash_size="4MB",
        security=security,
        in_download_mode=False,
    )
    window.memory.record(UART, board, datetime.datetime(2026, 1, 1, 12, 0))
    window.right_panel.refresh()
    assert not connection.flash.isEnabled()
    assert connection.hint.text().startswith("Flashing is refused by the checks above: ")
    assert "Chip" in connection.hint.text()
    assert connection.hint.property("hint") == "warn"

    fitting = InfoEvent(
        chip="esp32s3",
        revision="v0.2",
        major=0,
        minor=2,
        mac="aa:bb:cc:00:00:01",
        flash_size="2MB",
        security=security,
        in_download_mode=False,
    )
    window.memory.record(UART, fitting, datetime.datetime(2026, 1, 1, 12, 1))
    window.right_panel.refresh()
    assert connection.flash.isEnabled()
    assert connection.hint.text() == ""


def test_own_tags_give_way_to_a_more_tag_before_any_tag_is_cut(
    window: EmbrWindow, tmp_path: Path
) -> None:
    tags = ["release", "bench", "production", "nightly", "lab"]
    _hello(window, tmp_path, tags, name="hello_esp32s3_main_controller")
    header = window.header
    window.show()
    window.resize(1600, 900)
    _settle()
    more = header._more  # pyright: ignore[reportPrivateUsage]
    own = header._own_tags  # pyright: ignore[reportPrivateUsage]
    assert more is not None and not more.isVisibleTo(window)
    assert all(t.isVisibleTo(window) for t in own)
    window.setMinimumSize(0, 0)
    window.resize(906, 600)
    _settle()
    hidden = [t.text() for t in own if not t.isVisibleTo(window)]
    assert hidden and hidden == tags[-len(hidden) :]
    assert more.isVisibleTo(window) and more.text() == f"+{len(hidden)}"
    assert more.toolTip() == ", ".join(hidden)
    for index in range(header.row.count()):
        item = header.row.itemAt(index)
        shown = item.widget() if item is not None else None
        if isinstance(shown, QLabel) and shown.isVisibleTo(window) and shown.property("tag"):
            assert shown.width() >= shown.sizeHint().width(), shown.text()  # none is cut
