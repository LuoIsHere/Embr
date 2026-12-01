"""The Versions tab's clean-up rule, Clean versions..., the version count and space at the
bottom, and the number of automatic versions kept (Settings)."""

import os
import shutil
from collections.abc import Callable
from datetime import date
from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog, QLabel, QRadioButton, QSpinBox, QTableWidget

from embr.app import versions as app_versions
from embr.core.versions import Origin, Version
from embr.i18n import Language, set_language
from embr.ui import dialogs
from embr.ui.dialogs import CleanChoices
from embr.ui.dialogs.base import Dialog
from embr.ui.window import EmbrWindow

# pyright: reportPrivateUsage=false

SAMPLE = Path(__file__).parents[1] / "fixtures/idf/esp32s3_hello"
TODAY = date(2026, 12, 1)


@pytest.fixture(autouse=True)
def no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def read_state(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)


def _versions(window: EmbrWindow, tmp_path: Path, count: int) -> tuple[str, list[Version]]:
    """A tracked build with `count` versions (a new app image each), oldest first."""
    shutil.copytree(SAMPLE, tmp_path / "hello")
    build = tmp_path / "hello/build"
    firmware_id = window.library.import_idf(build).id
    app = build / "hello_esp32s3.bin"
    made: list[Version] = []
    for _ in range(count):
        data = bytearray(app.read_bytes())
        data[-1] ^= 0xFF
        old = app.stat().st_mtime_ns
        app.write_bytes(bytes(data))
        os.utime(app, ns=(old + 10**9, old + 10**9))  # not a build still being written
        window.library.tracker.invalidate(firmware_id)
        made.append(window.library.versions.backup(firmware_id, origin=Origin.AUTO))
    return firmware_id, made


def _shown_dialog(monkeypatch: pytest.MonkeyPatch, act: Callable[[Dialog], bool]) -> None:
    """Dialog.exec() runs `act` on the dialog instead; True accepts."""

    def run(self: Dialog) -> int:
        accepted = act(self)
        return QDialog.DialogCode.Accepted.value if accepted else QDialog.DialogCode.Rejected.value

    monkeypatch.setattr(Dialog, "exec", run)


def _texts(dialog: Dialog) -> list[str]:
    return [w.text() for w in dialog.findChildren(QLabel) if w.isVisibleTo(dialog) and w.text()]


def _cell(table: QTableWidget, row: int, column: int) -> str:
    item = table.item(row, column)
    assert item is not None
    return item.text()


def _choices(window: EmbrWindow, firmware_id: str) -> CleanChoices:
    versions = window.library.versions

    def candidates(keep: int | None, before: str | None) -> tuple[list[Version], list[Version]]:
        return versions.clean_candidates(firmware_id, keep_latest=keep, before=before)

    return CleanChoices(
        keep_auto=2,
        flashed=set(),
        candidates=candidates,
        freed_by=versions.freed_by,
    )


def test_the_rule_and_the_totals(window: EmbrWindow, tmp_path: Path) -> None:
    firmware_id, _ = _versions(window, tmp_path, 2)
    window.select_firmware(firmware_id)
    tab = window.firmware_view.versions
    assert tab.rules.text().startswith(
        "Automatic and CLI backups are kept up to the latest 20; older ones are removed"
    )
    assert tab.clean_button.isEnabled()
    assert tab.footer.text().startswith("2 versions · ")
    assert tab.footer.text().endswith(" used only by them")

    window.library.versions.set_keep_auto(5)
    window.changed()
    assert "kept up to the latest 5;" in tab.rules.text()


def test_the_clean_button_needs_versions_and_an_unlocked_firmware(
    window: EmbrWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    firmware_id, _ = _versions(window, tmp_path, 0)
    window.select_firmware(firmware_id)
    tab = window.firmware_view.versions
    assert not tab.clean_button.isEnabled()
    window.library.versions.backup(firmware_id, origin=Origin.MANUAL)

    def locked(_firmware_id: str) -> bool:
        return True

    monkeypatch.setattr(window, "is_locked", locked)
    window.changed()
    assert not tab.clean_button.isEnabled()


def test_the_dialog_lists_what_each_filter_removes(
    window: EmbrWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    firmware_id, made = _versions(window, tmp_path, 4)
    window.context.versions.set_pinned(made[0].id, True)
    window.context.versions.set_note(made[1].id, "keep")
    seen: dict[str, list[str]] = {}
    states: dict[str, bool] = {}

    def act(dialog: Dialog) -> bool:
        table = dialog.findChild(QTableWidget)
        assert table is not None
        seen["keep"] = [_cell(table, r, 0) for r in range(table.rowCount())]
        seen["marks"] = [_cell(table, 0, 4)]
        seen["texts"] = _texts(dialog)
        seen["ok"] = [dialog.ok.text()]
        dialog.findChildren(QSpinBox)[0].setValue(4)  # keeps them all
        seen["empty"] = _texts(dialog)
        states["enabled"] = dialog.ok.isEnabled()
        dialog.findChildren(QRadioButton)[1].setChecked(True)  # older than 30 days ago: none
        states["older"] = table.isVisibleTo(dialog)
        dialog.findChildren(QSpinBox)[0].setValue(1)
        dialog.findChildren(QRadioButton)[0].setChecked(True)
        return True

    _shown_dialog(monkeypatch, act)
    chosen = dialogs.clean_versions(window, _choices(window, firmware_id), TODAY)
    assert seen["keep"] == ["#2"]  # latest 2 kept (#4, #3); #1 pinned
    assert seen["marks"] == ["note"]
    texts = seen["texts"]
    assert any(t.startswith("1 version, ") and t.endswith(" freed") for t in texts)
    assert "1 pinned version is kept; unpin it first to remove it." in texts
    assert seen["ok"] == ["Remove 1 version"]
    assert "No versions match." in seen["empty"]
    assert states == {"enabled": False, "older": False}
    assert chosen == [made[2].id, made[1].id]  # the latest 1 kept, #1 pinned


def test_the_dialog_in_chinese(
    window: EmbrWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    firmware_id, _ = _versions(window, tmp_path, 3)
    seen: list[str] = []

    def act(dialog: Dialog) -> bool:
        seen.extend(b.text() for b in dialog.findChildren(QRadioButton))
        seen.extend(_texts(dialog))
        seen.append(dialog.ok.text())
        return False

    _shown_dialog(monkeypatch, act)
    set_language(Language.ZH_CN)
    try:
        assert dialogs.clean_versions(window, _choices(window, firmware_id), TODAY) == []
    finally:
        set_language(Language.ENGLISH)
    assert seen[:2] == ["保留最近", "早于"]
    assert "个" in seen  # after the number box
    assert any(t.startswith("1 个版本，可回收 ") for t in seen)  # noqa: RUF001
    assert seen[-1] == "删除 1 个版本"


def test_cleaning_removes_the_chosen_versions(
    window: EmbrWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    firmware_id, made = _versions(window, tmp_path, 3)
    window.select_firmware(firmware_id)
    asked: list[CleanChoices] = []

    def clean_versions(_parent: object, choices: CleanChoices, _today: date) -> list[str]:
        asked.append(choices)
        return [made[0].id, made[1].id]

    monkeypatch.setattr(dialogs, "clean_versions", clean_versions)
    window.firmware_view.versions.clean_button.click()
    assert asked[0].keep_auto == 20
    assert [v.id for v in window.context.versions.for_firmware(firmware_id)] == [made[2].id]
    assert "2 versions removed" in window.log_panel.log.toPlainText()
    assert [v.id for v in window.firmware_view.versions.shown] == [made[2].id]


def test_the_number_kept_is_set_in_settings(
    window: EmbrWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    def act(dialog: Dialog) -> bool:
        box = dialog.findChild(QSpinBox)
        assert box is not None
        assert (box.value(), box.minimum(), box.maximum()) == (20, 1, 200)
        box.setValue(7)
        return True

    _shown_dialog(monkeypatch, act)
    dialogs.settings(window, window.context.paths, window.library)
    assert window.library.versions.keep_auto() == 7
    assert "keep_auto = 7" in window.context.paths.settings.read_text(encoding="utf-8")
