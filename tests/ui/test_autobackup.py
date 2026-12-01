"""ui/window/autobackup: a version of every new build the window checks, for tracking
firmware with automatic backup on."""

import os
import shutil
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from embr.app import versions as app_versions
from embr.core.versions import Origin
from embr.ui import dialogs
from embr.ui.window import EmbrWindow

# pyright: reportPrivateUsage=false

SAMPLE = Path(__file__).parents[1] / "fixtures/idf/esp32s3_hello"


@pytest.fixture(autouse=True)
def no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def read_state(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)


@pytest.fixture(autouse=True)
def no_dialogs(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    shown: list[str] = []

    def notice(_parent: object, title: str, _lines: list[str]) -> None:
        shown.append(title)

    monkeypatch.setattr(dialogs, "notice", notice)
    return shown


def _tracked(window: EmbrWindow, tmp_path: Path, name: str = "hello") -> tuple[str, Path]:
    shutil.copytree(SAMPLE, tmp_path / name)
    build = tmp_path / name / "build"
    firmware_id = window.library.import_idf(build).id
    window.library.set_auto_snapshot(firmware_id, True)
    return firmware_id, build / "hello_esp32s3.bin"


def _copy_at_once(window: EmbrWindow, before: Callable[[], None] = lambda: None) -> None:
    def start(work: Callable[[], None]) -> None:
        before()
        work()

    window.autobackup.start_thread = start


def _rebuilt(window: EmbrWindow, firmware_id: str, app: Path) -> None:
    """A new app image, older than the tracker's settle time (not a build in progress)."""
    data = bytearray(app.read_bytes())
    data[-1] ^= 0xFF
    old = app.stat().st_mtime_ns
    app.write_bytes(bytes(data))
    os.utime(app, ns=(old + 10**9, old + 10**9))
    window.library.tracker.invalidate(firmware_id)


def _settle() -> None:
    """Let the pass that starts the backups run."""
    QApplication.processEvents()
    QApplication.processEvents()


def _origins(window: EmbrWindow, firmware_id: str) -> list[Origin]:
    return [v.origin for v in window.context.versions.for_firmware(firmware_id)]


def _log(window: EmbrWindow) -> str:
    return window.log_panel.log.toPlainText()


def test_a_checked_new_build_is_backed_up_once(window: EmbrWindow, tmp_path: Path) -> None:
    firmware_id, app = _tracked(window, tmp_path)
    _copy_at_once(window)
    window.select_firmware(firmware_id)
    _settle()
    assert _origins(window, firmware_id) == [Origin.AUTO]
    assert "backed up automatically as #1" in _log(window)
    assert [v.origin for v in window.firmware_view.versions.shown] == [Origin.AUTO]

    window.changed()  # the same build checked again
    _settle()
    assert len(_origins(window, firmware_id)) == 1

    _rebuilt(window, firmware_id, app)
    window.recheck.check_selected()
    _settle()
    assert _origins(window, firmware_id) == [Origin.AUTO, Origin.AUTO]


def test_nothing_is_backed_up_when_off_during_a_job_or_unflashable(
    window: EmbrWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    firmware_id, app = _tracked(window, tmp_path)
    _copy_at_once(window)
    window.library.set_auto_snapshot(firmware_id, False)
    window.select_firmware(firmware_id)
    _settle()
    assert _origins(window, firmware_id) == []

    window.library.set_auto_snapshot(firmware_id, True)
    monkeypatch.setattr(window, "busy", lambda: True)
    window.changed()
    _settle()
    assert _origins(window, firmware_id) == []  # the next check after the job does it

    monkeypatch.setattr(window, "busy", lambda: False)
    recent = time.time()  # written just now: the build is still settling
    os.utime(app, (recent, recent))
    window.library.tracker.invalidate(firmware_id)
    window.changed()
    _settle()
    assert _origins(window, firmware_id) == []


def test_a_round_backs_up_firmware_that_is_not_selected(window: EmbrWindow, tmp_path: Path) -> None:
    firmware_id, _ = _tracked(window, tmp_path)
    _copy_at_once(window)
    assert window.selected_firmware_id() is None
    window.recheck._check_in_round(firmware_id)
    _settle()
    assert _origins(window, firmware_id) == [Origin.AUTO]


def test_a_failed_automatic_backup_is_one_log_line(
    window: EmbrWindow, tmp_path: Path, no_dialogs: list[str]
) -> None:
    firmware_id, app = _tracked(window, tmp_path)
    window.library.set_auto_snapshot(firmware_id, False)
    window.select_firmware(firmware_id)
    _copy_at_once(window, lambda: _rebuilt(window, firmware_id, app))
    window.library.set_auto_snapshot(firmware_id, True)
    window.changed()
    _settle()
    assert _origins(window, firmware_id) == []
    assert "automatic backup skipped" in _log(window)
    assert no_dialogs == []
    assert not window.library.versions.busy(firmware_id)
