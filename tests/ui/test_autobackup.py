"""ui/window/autobackup: a version of every new build the window checks, for tracking
firmware with automatic backup on."""

import json
import os
import shutil
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from embr.app import versions as app_versions
from embr.core.firmware.tracking import ResolveState
from embr.core.versions import Origin
from embr.i18n import Language, set_language, tr
from embr.ui import dialogs
from embr.ui.window import EmbrWindow
from embr.ui.workspace.entries import AUTO_IS_ON, AUTO_TIP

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


def _app_moved(window: EmbrWindow, firmware_id: str, build: Path) -> None:
    """The build puts the app at 0x20000 instead of 0x10000, a change the user confirms;
    flasher_args.json is dated as a finished build, not one in progress."""
    args_file = build / "flasher_args.json"
    args = json.loads(args_file.read_text(encoding="utf-8"))
    args["flash_files"]["0x20000"] = args["flash_files"].pop("0x10000")
    args["app"]["offset"] = "0x20000"
    old = args_file.stat().st_mtime_ns
    args_file.write_text(json.dumps(args), encoding="utf-8")
    os.utime(args_file, ns=(old + 10**9, old + 10**9))
    window.library.tracker.invalidate(firmware_id)


def test_a_build_that_needs_confirming_is_backed_up_once_confirmed(
    window: EmbrWindow, tmp_path: Path
) -> None:
    firmware_id, app = _tracked(window, tmp_path)
    _copy_at_once(window)
    window.select_firmware(firmware_id)
    _settle()
    assert _origins(window, firmware_id) == [Origin.AUTO]

    _app_moved(window, firmware_id, app.parent)
    window.recheck.check_selected()
    _settle()
    status = window.library.tracker.check(firmware_id)
    assert status.state is ResolveState.NEEDS_CONFIRMATION
    assert _origins(window, firmware_id) == [Origin.AUTO]  # not flashable: no backup yet

    banner = window.firmware_view.banner
    assert banner.isVisibleTo(window) and banner.mode == "confirm"
    banner.action.click()
    _settle()
    confirmed = window.library.tracker.check(firmware_id)
    assert confirmed.state.flashable
    assert _origins(window, firmware_id) == [Origin.AUTO, Origin.AUTO]
    assert not window.library.versions.wants_auto(confirmed)  # the new version is this build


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


# --- the Auto switch beside Back up this build ---------------------------------------------


def test_the_auto_switch(
    window: EmbrWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    firmware_id, _ = _tracked(window, tmp_path)
    window.library.set_auto_snapshot(firmware_id, False)
    _copy_at_once(window)
    window.select_firmware(firmware_id)
    entries = window.firmware_view.entries
    switch, manual = entries.auto_button, entries.backup_button
    assert switch.isVisibleTo(window) and switch.isEnabled() and not switch.isChecked()
    assert manual.isEnabled()

    switch.click()  # on: saved, and the build checked now is backed up
    _settle()
    assert window.library.firmware(firmware_id).auto_snapshot
    assert _origins(window, firmware_id) == [Origin.AUTO]
    assert switch.isChecked() and not manual.isEnabled()
    assert manual.toolTip() == "Automatic backup is on"
    assert switch.toolTip().startswith("Back up every new build Embr checks.")

    def locked(_firmware_id: str) -> bool:
        return True

    def unlocked(_firmware_id: str) -> bool:
        return False

    monkeypatch.setattr(window, "is_locked", locked)
    window.changed()
    assert not switch.isEnabled() and switch.isChecked()
    monkeypatch.setattr(window, "is_locked", unlocked)
    window.changed()

    switch.click()  # off again
    assert not window.library.firmware(firmware_id).auto_snapshot
    assert manual.isEnabled() and not switch.isChecked()

    fixed = window.library.create_firmware("fixed")
    window.select_firmware(fixed.id)
    assert not switch.isVisibleTo(window) and not manual.isVisibleTo(window)


def test_auto_texts_in_chinese() -> None:
    set_language(Language.ZH_CN)
    try:
        assert tr(AUTO_IS_ON) == "已开启自动备份"
        assert tr(AUTO_TIP).startswith("备份 Embr 检查到的每个新构建。")
    finally:
        set_language(Language.ENGLISH)


def test_the_clean_up_after_an_automatic_backup_is_logged(
    window: EmbrWindow, tmp_path: Path
) -> None:
    firmware_id, app = _tracked(window, tmp_path)
    window.context.settings.set("versions", "keep_auto", "1")
    _copy_at_once(window)
    window.select_firmware(firmware_id)
    _settle()
    _rebuilt(window, firmware_id, app)
    window.recheck.check_selected()
    _settle()
    assert [v.seq for v in window.context.versions.for_firmware(firmware_id)] == [2]
    assert "1 older automatic version removed" in _log(window)
