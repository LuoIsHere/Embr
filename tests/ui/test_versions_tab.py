"""The Versions tab of a tracking firmware, driven offscreen on a real window: shown only for
tracking firmware, names, notes and pins saved from the table, Back up this build with the
copy run at once, the dragged column widths kept, and the context menu (save as firmware,
merge, pin, delete). git is never run; dialogs are answered by stand-ins."""

import dataclasses
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QCheckBox, QFileDialog, QLineEdit, QTableWidgetItem

from embr.app import versions as app_versions
from embr.app.merging import MergeOptions
from embr.app.versions import Copied, Prepared
from embr.core.versions import Origin, Version, VersionDraft, VersionEntry, VersionParams
from embr.ui import dialogs
from embr.ui.window import EmbrWindow
from embr.ui.workspace.versions import (
    APP,
    CHANGES,
    COLUMN_WIDTHS,
    FLASHED,
    FRAMEWORK,
    GIT,
    NAME,
    NO_FLASHES,
    NOTE,
    ORIGIN,
    PINNED,
    RUNS_ROLE,
    TARGET,
    VersionsTab,
    changes,
    flashed_tooltip,
    shown_framework,
)
from embr.ui.workspace.view import VERSIONS_TAB

# pyright: reportPrivateUsage=false

SAMPLE = Path(__file__).parents[1] / "fixtures/idf/esp32s3_hello"


@pytest.fixture(autouse=True)
def no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def read_state(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)


@pytest.fixture
def notices(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, list[str]]]:
    shown: list[tuple[str, list[str]]] = []

    def notice(_parent: object, title: str, lines: list[str]) -> None:
        shown.append((title, lines))

    monkeypatch.setattr(dialogs, "notice", notice)
    return shown


def _tracked(window: EmbrWindow, tmp_path: Path) -> tuple[str, Path]:
    shutil.copytree(SAMPLE, tmp_path / "hello")
    build = tmp_path / "hello/build"
    return window.library.import_idf(build).id, build / "hello_esp32s3.bin"


def _rebuilt(window: EmbrWindow, firmware_id: str, app: Path) -> None:
    """A new app image, older than the tracker's settle time (not a build in progress)."""
    data = bytearray(app.read_bytes())
    data[-1] ^= 0xFF
    old = app.stat().st_mtime_ns
    app.write_bytes(bytes(data))
    os.utime(app, ns=(old + 10**9, old + 10**9))
    window.library.tracker.invalidate(firmware_id)


def _backup(window: EmbrWindow, firmware_id: str) -> Version:
    return window.library.versions.backup(firmware_id, origin=Origin.MANUAL)


def _shown(window: EmbrWindow, firmware_id: str) -> VersionsTab:
    window.select_firmware(firmware_id)
    return window.firmware_view.versions


def _edit(tab: VersionsTab, row: int, column: int) -> QLineEdit:
    edit = tab.table.cellWidget(row, column).findChild(QLineEdit)
    assert isinstance(edit, QLineEdit)
    return edit


def _type(edit: QLineEdit, text: str) -> None:
    edit.setText(text)
    edit.editingFinished.emit()


def _item(tab: VersionsTab, row: int, column: int) -> QTableWidgetItem:
    item = tab.table.item(row, column)
    assert item is not None
    return item


def _text(tab: VersionsTab, row: int, column: int) -> str:
    return _item(tab, row, column).text()


def test_a_build_for_another_target_comes_first_in_the_changes(
    window: EmbrWindow, tmp_path: Path
) -> None:
    firmware_id, _ = _tracked(window, tmp_path)
    first = _backup(window, firmware_id)
    draft = VersionDraft(
        firmware_id=firmware_id,
        created_at="2026-12-04T10:00:00",
        origin=Origin.MANUAL,
        digest="other",
        params=dataclasses.replace(first.params, project="blink"),
        entries=(),  # no image: the target is the version's chip
        chip="esp32c3",
    )
    with window.context.database:
        window.context.versions.insert(draft)
    tab = _shown(window, firmware_id)
    assert _text(tab, 0, TARGET) == "ESP32-C3"
    runs = _item(tab, 0, CHANGES).data(RUNS_ROLE)
    assert runs[0] == ("target ESP32-S3 → ESP32-C3", True)
    assert ("project " + f"{first.params.project} → blink", True) in runs
    assert not any(major for text, major in runs if text.endswith(".bin"))
    assert _item(tab, 0, CHANGES).toolTip().splitlines()[0] == runs[0][0]


def test_the_tab_is_shown_for_tracking_firmware_only(window: EmbrWindow, tmp_path: Path) -> None:
    tracked, _ = _tracked(window, tmp_path)
    fixed = window.library.create_firmware("fixed")
    view = window.firmware_view
    tab = view.tab_group.button(VERSIONS_TAB)

    window.select_firmware(tracked)
    assert not tab.isHidden() and tab.text() == "Versions"
    assert not view.entries.backup_button.isHidden()  # next to Merge on the Entries tab
    tab.click()
    assert view.pages.currentIndex() == VERSIONS_TAB
    assert view.versions.empty.text() == "No versions yet."

    window.select_firmware(fixed.id)
    assert tab.isHidden()
    assert view.pages.currentIndex() == 0
    assert view.tab_group.checkedId() == 0
    assert view.entries.backup_button.isHidden()


def test_rows_show_the_versions_newest_first(window: EmbrWindow, tmp_path: Path) -> None:
    firmware_id, app = _tracked(window, tmp_path)
    first = _backup(window, firmware_id)
    _rebuilt(window, firmware_id, app)
    second = _backup(window, firmware_id)

    tab = _shown(window, firmware_id)
    assert [v.id for v in tab.shown] == [second.id, first.id]
    assert [_text(tab, r, 0) for r in (0, 1)] == ["#2", "#1"]
    assert _edit(tab, 0, NAME).text() == second.name
    titles = [tab.table.horizontalHeaderItem(c) for c in (GIT, APP)]
    assert [h.text() for h in titles if h] == ["Git", "PROJECT_VER"]
    assert [h.toolTip() for h in titles if h] == [
        "git describe of the project at backup time",
        "Version written into the firmware (PROJECT_VER)",
    ]
    assert _text(tab, 0, APP) == (second.shown_app_version or "")
    assert _text(tab, 0, ORIGIN) == "manual"
    assert _text(tab, 0, FRAMEWORK) == f"ESP-IDF {second.params.idf_version}"
    assert _text(tab, 0, CHANGES) == "hello_esp32s3.bin"  # only the app changed
    assert _item(tab, 0, CHANGES).data(RUNS_ROLE) == [("hello_esp32s3.bin", False)]
    assert _text(tab, 0, TARGET) == "ESP32-S3"
    assert _text(tab, 1, CHANGES) == ""  # the first version has nothing to compare with
    assert _text(tab, 0, FLASHED) == NO_FLASHES
    assert tab.footer.text().startswith("2 versions · ") and tab.footer.text().endswith(
        " used only by them"
    )


def test_name_note_and_pin_are_saved(window: EmbrWindow, tmp_path: Path) -> None:
    firmware_id, _ = _tracked(window, tmp_path)
    version = _backup(window, firmware_id)
    tab = _shown(window, firmware_id)
    store = window.context.versions

    def stored_name() -> str:
        stored = store.get(version.id)
        assert stored is not None
        return stored.name

    _type(_edit(tab, 0, NAME), "Customer demo")
    assert stored_name() == "Customer demo"
    _type(_edit(tab, 0, NAME), "")
    assert stored_name() == version.name
    assert _edit(tab, 0, NAME).text() == version.name

    _type(_edit(tab, 0, NOTE), " for the customer ")
    pin = tab.table.item(0, PINNED)
    assert pin is not None
    pin.setCheckState(Qt.CheckState.Checked)
    stored = store.get(version.id)
    assert stored is not None
    assert (stored.note, stored.pinned) == ("for the customer", True)


def test_a_locked_firmware_cannot_be_edited(
    window: EmbrWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    firmware_id, _ = _tracked(window, tmp_path)
    _backup(window, firmware_id)

    def locked(_firmware_id: str) -> bool:
        return True

    monkeypatch.setattr(window, "is_locked", locked)
    tab = _shown(window, firmware_id)

    assert _edit(tab, 0, NAME).isReadOnly() and _edit(tab, 0, NOTE).isReadOnly()
    pin = tab.table.item(0, PINNED)
    assert pin is not None and not pin.flags() & Qt.ItemFlag.ItemIsUserCheckable
    assert not window.firmware_view.entries.backup_button.isEnabled()


def _copy_at_once(window: EmbrWindow, before: Callable[[], None] = lambda: None) -> None:
    def start(work: Callable[[], None]) -> None:
        before()
        work()

    window.library_actions.start_thread = start


def test_back_up_this_build(
    window: EmbrWindow,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    notices: list[tuple[str, list[str]]],
) -> None:
    firmware_id, _ = _tracked(window, tmp_path)
    asked: list[str] = []

    def backup_build(_parent: object, name: str) -> str:
        asked.append(name)
        return "first"

    monkeypatch.setattr(dialogs, "backup_build", backup_build)
    _copy_at_once(window)
    tab = _shown(window, firmware_id)
    assert window.firmware_view.entries.backup_button.isEnabled()

    window.firmware_view.entries.backup_button.click()
    (version,) = window.context.versions.for_firmware(firmware_id)
    assert (version.note, version.origin) == ("first", Origin.MANUAL)
    assert asked == [window.library.firmware(firmware_id).name]
    assert [v.id for v in tab.shown] == [version.id]
    assert not window.library.versions.busy(firmware_id)
    assert window.firmware_view.entries.backup_button.text() == "Back up this build…"

    window.firmware_action("backup")  # the same content again
    assert len(asked) == 1  # no note asked for
    assert notices == [
        ("Already backed up", [f"The current build matches version #1 ({version.name})."])
    ]


def test_a_build_changed_during_the_copy_adds_no_version(
    window: EmbrWindow,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    notices: list[tuple[str, list[str]]],
) -> None:
    firmware_id, app = _tracked(window, tmp_path)

    def backup_build(*_args: Any) -> str:
        return ""

    monkeypatch.setattr(dialogs, "backup_build", backup_build)
    _copy_at_once(window, lambda: _rebuilt(window, firmware_id, app))
    tab = _shown(window, firmware_id)

    window.firmware_view.entries.backup_button.click()
    assert window.context.versions.for_firmware(firmware_id) == []
    ((title, lines),) = notices
    assert title == "Not backed up" and "changed while it was being backed up" in lines[0]
    assert not window.library.versions.busy(firmware_id)
    assert tab.shown == []


def test_a_backup_whose_reused_file_is_removed_meanwhile_is_abandoned(
    window: EmbrWindow,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    notices: list[tuple[str, list[str]]],
) -> None:
    firmware_id, app = _tracked(window, tmp_path)
    first = _backup(window, firmware_id)
    _rebuilt(window, firmware_id, app)  # a new app; the other files are reused
    versions = window.library.versions
    copy = versions.copy

    def copy_then_removed(prepared: Prepared) -> Copied:
        copied = copy(prepared)
        reused = next(e.sha256 for e in first.entries if e.sha256 in dict(copied.files))
        # another Embr process deletes it (its own version delete or Clean archive)
        (window.context.paths.archive / f"{reused}.bin").unlink()
        return copied

    monkeypatch.setattr(versions, "copy", copy_then_removed)

    def backup_build(*_args: Any) -> str:
        return ""

    monkeypatch.setattr(dialogs, "backup_build", backup_build)
    _copy_at_once(window)
    _shown(window, firmware_id)

    window.firmware_view.entries.backup_button.click()
    assert [v.id for v in window.context.versions.for_firmware(firmware_id)] == [first.id]
    assert notices == [
        (
            "Not backed up",
            ["A file this backup reuses was removed by another Embr process. Back up again."],
        )
    ]
    assert not versions.busy(firmware_id)


def test_dragged_column_widths_are_kept(window: EmbrWindow, tmp_path: Path) -> None:
    firmware_id, _ = _tracked(window, tmp_path)
    _backup(window, firmware_id)
    window.resize(1800, 800)
    tab = _shown(window, firmware_id)
    view = window.firmware_view
    view.tab_group.button(VERSIONS_TAB).click()
    window.show()
    QApplication.processEvents()
    QApplication.processEvents()
    tab.table.horizontalHeader().resizeSection(NAME, 150)  # as a user dragging the edge
    assert tab.table.columnWidth(NAME) == 150

    assert window.context.settings.get("ui", COLUMN_WIDTHS) == "150,0,0,0,0,0,0,0,0"
    assert VersionsTab(window).columns.chosen == {NAME: 150}


# --- context menu --------------------------------------------------------------------------


def _menu(tab: VersionsTab, row: int = 0) -> dict[str, QAction]:
    _, actions = tab.menu_for(tab.shown[row])
    return actions


def test_the_menu_offers_only_view_and_merge_while_locked(
    window: EmbrWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    firmware_id, _ = _tracked(window, tmp_path)
    _backup(window, firmware_id)
    tab = _shown(window, firmware_id)
    actions = _menu(tab)
    assert [a.text() for n, a in actions.items() if n != "delete"] == [
        "View this version",
        "Save as firmware…",
        "Merge to .bin…",
        "Save ELF as…",
        "Pin",
    ]
    assert {n for n, a in actions.items() if not a.isEnabled()} == {"elf"}  # keeps no ELF

    def locked(_firmware_id: str) -> bool:
        return True

    monkeypatch.setattr(window, "is_locked", locked)
    tab = _shown(window, firmware_id)
    enabled = {n for n, a in _menu(tab).items() if a.isEnabled()}
    assert enabled == {"view", "merge"}


def test_pin_and_unpin(window: EmbrWindow, tmp_path: Path) -> None:
    firmware_id, _ = _tracked(window, tmp_path)
    version = _backup(window, firmware_id)
    tab = _shown(window, firmware_id)

    tab.version_action.emit("pin", version.id)
    stored = window.context.versions.get(version.id)
    assert stored is not None and stored.pinned
    assert _menu(tab)["pin"].text() == "Unpin"
    tab.version_action.emit("pin", version.id)
    stored = window.context.versions.get(version.id)
    assert stored is not None and not stored.pinned


def test_save_as_firmware_starts_from_the_version_name(
    window: EmbrWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    firmware_id, _ = _tracked(window, tmp_path)
    version = _backup(window, firmware_id)
    asked: list[str] = []

    def ask_text(
        _parent: object, _title: str, _caption: str, value: str, *_rest: Any, **_kw: Any
    ) -> str:
        asked.append(value)
        return "kept build"

    monkeypatch.setattr(dialogs, "ask_text", ask_text)
    tab = _shown(window, firmware_id)
    tab.version_action.emit("save", version.id)

    assert asked == [version.name]
    created_id = window.selected_firmware_id()
    assert created_id is not None and created_id != firmware_id
    created = window.library.firmware(created_id)
    assert created.name == "kept build" and created.source.value == "archived"


def test_delete_a_version(
    window: EmbrWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    firmware_id, app = _tracked(window, tmp_path)
    first = _backup(window, firmware_id)
    _rebuilt(window, firmware_id, app)
    second = _backup(window, firmware_id)
    asked: list[list[str]] = []

    def confirm(_parent: object, _title: str, lines: list[str], _ok: str) -> tuple[bool, bool]:
        asked.append(lines)
        return True, False

    monkeypatch.setattr(dialogs, "confirm", confirm)
    tab = _shown(window, firmware_id)
    tab.version_action.emit("delete", first.id)

    app_of_first = next(e for e in first.entries if e.kind == "app")
    (lines,) = asked
    assert lines[0] == f"Delete version <b>#1 {first.name}</b>?"
    assert lines[1].startswith("Archive files used only by this version are deleted, freeing ")
    assert [v.id for v in tab.shown] == [second.id]
    assert not window.context.archive.has(app_of_first.sha256)


def test_deleting_a_firmware_names_its_versions(
    window: EmbrWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    firmware_id, app = _tracked(window, tmp_path)
    _backup(window, firmware_id)
    _rebuilt(window, firmware_id, app)
    _backup(window, firmware_id)
    asked: list[list[str]] = []

    def confirm(_parent: object, _title: str, lines: list[str], _ok: str) -> tuple[bool, bool]:
        asked.append(lines)
        return False, False

    monkeypatch.setattr(dialogs, "confirm", confirm)
    window.select_firmware(firmware_id)
    window.firmware_action("delete")
    assert asked[0][-1] == "Its 2 versions are deleted too."


def test_merge_a_version(
    window: EmbrWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    firmware_id, app = _tracked(window, tmp_path)
    version = _backup(window, firmware_id)
    seen: list[tuple[str, Path, bool]] = []
    output = tmp_path / "out.bin"

    def merge(
        _parent: object, _merger: object, firmware: Any, default: Path, *, as_given: bool = False
    ) -> tuple[Path, MergeOptions]:
        seen.append((firmware.name, default, as_given))
        return output, MergeOptions()

    monkeypatch.setattr(dialogs, "merge", merge)
    tab = _shown(window, firmware_id)
    source_name = window.library.firmware(firmware_id).name
    tab.version_action.emit("merge", version.id)

    ((name, default, as_given),) = seen
    assert name == f"{source_name} {version.name}" and as_given
    assert default == app.parent.resolve() / f"{version.name}_merged.bin"
    assert output.is_file()
    created_id = window.selected_firmware_id()
    assert created_id is not None
    assert window.library.firmware(created_id).name == f"{source_name} {version.name} (merged)"


# --- cell texts ---------------------------------------------------------------------------


def _version(*entries: VersionEntry, **params: Any) -> Version:
    return Version(
        id="v",
        firmware_id="f",
        seq=1,
        name="n",
        created_at="2026-11-29T16:59:02",
        origin=Origin.MANUAL,
        digest="d",
        note="",
        pinned=False,
        app_version=None,
        git_commit=None,
        git_describe=None,
        git_dirty=None,
        chip="esp32s3",
        params=VersionParams(**params),
        build_path="",
        entries=entries,
    )


def _entry(name: str, kind: str, address: int, sha: str) -> VersionEntry:
    return VersionEntry(name, kind, address, sha * 64, 100, True)


def test_framework_text() -> None:
    assert shown_framework(_version(idf_version="v5.5")) == "ESP-IDF v5.5"
    assert shown_framework(_version()) == ""
    arduino = _version(idf_version="v4.4.7-dirty", use_app_version=False, arduino_version="2.0.17")
    assert shown_framework(arduino) == "Arduino 2.0.17 \u00b7 ESP-IDF v4.4.7-dirty"
    assert shown_framework(_version(use_app_version=False)) == "Arduino"


def test_a_renamed_file_shows_old_and_new_names() -> None:
    boot = _entry("bootloader.bin", "bootloader", 0x0, "b")
    before = _version(boot, _entry("env_test.bin", "app", 0x10000, "a"))
    renamed = _version(boot, _entry("embr_renamed.bin", "app", 0x10000, "c"))
    assert changes(renamed, before, {}) == "env_test.bin \u2192 embr_renamed.bin"
    moved = _version(boot, _entry("embr_renamed.bin", "app", 0x20000, "c"))
    assert changes(moved, before, {}) == "embr_renamed.bin, env_test.bin"  # another address


# --- the kept ELF -----------------------------------------------------------------------


def _keep_box(window: EmbrWindow) -> QCheckBox | None:
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)  # the page rebuilt
    boxes = [
        b
        for b in window.firmware_view.params.findChildren(QCheckBox)
        if b.text() == "Keep the ELF file with each version"
    ]
    return boxes[0] if boxes else None


def test_the_keep_elf_switch_is_shown_for_tracking_firmware_only(
    window: EmbrWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    firmware_id, _ = _tracked(window, tmp_path)
    window.select_firmware(firmware_id)
    box = _keep_box(window)
    assert box is not None and box.isEnabled() and not box.isChecked()
    box.setChecked(True)
    assert window.library.firmware(firmware_id).keep_elf
    box = _keep_box(window)
    assert box is not None and box.isChecked()  # shown again after the refresh

    def locked(_firmware_id: str) -> bool:
        return True

    monkeypatch.setattr(window, "is_locked", locked)
    window.firmware_view.params.show_firmware(window.library.firmware(firmware_id))
    box = _keep_box(window)
    assert box is not None and not box.isEnabled()

    fixed = window.library.create_firmware("fixed")
    window.select_firmware(fixed.id)
    assert _keep_box(window) is None


def test_save_elf_as(window: EmbrWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    firmware_id, app = _tracked(window, tmp_path)
    elf = app.with_suffix(".elf")
    elf.write_bytes(b"\x7fELF demo")
    stat = app.stat()
    os.utime(elf, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    window.library.set_keep_elf(firmware_id, True)
    _backup(window, firmware_id)
    tab = _shown(window, firmware_id)
    assert "The ELF file is kept with this version." in _edit(tab, 0, NAME).toolTip()

    def locked(_firmware_id: str) -> bool:
        return True

    monkeypatch.setattr(window, "is_locked", locked)  # saving a copy changes nothing
    assert _menu(_shown(window, firmware_id))["elf"].isEnabled()

    target = tmp_path / "out" / "kept.elf"
    target.parent.mkdir()
    asked: list[str] = []

    def save_name(_parent: object, _title: str, start: str, *_rest: object) -> tuple[str, str]:
        asked.append(start)
        return str(target), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", save_name)
    tab.version_action.emit("elf", tab.shown[0].id)
    assert Path(asked[0]) == elf.parent.resolve() / elf.name  # the build folder, its own name
    assert target.read_bytes() == elf.read_bytes()


def test_the_flashed_tooltip_counts_flashes_not_boards() -> None:
    """The Flashed column counts flashes; a board flashed twice is two flashes, one line
    each."""
    board = "aa:bb:cc:00:00:01"
    twice = flashed_tooltip([(board, "2026-12-01T10:00:00"), (board, "2026-12-02T11:30:00")])
    assert twice.splitlines() == [
        "Flashed 2 times:",
        f"{board} · 2026-12-01 10:00",
        f"{board} · 2026-12-02 11:30",
    ]
    assert flashed_tooltip([(board, "2026-12-01T10:00:00")]).splitlines()[0] == "Flashed once:"
    assert flashed_tooltip([]) == ""
