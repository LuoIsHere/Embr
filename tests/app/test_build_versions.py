"""app/versions: backing up a tracked build as a version, deleting versions and reclaiming the
archive files only they used. git is never run: vcs.read_state is replaced where it matters."""

import datetime
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from app_testkit import (
    Clock,
    FakePio,
    build_files,
    copy_files,
    edit_json,
    fixed_firmware,
    flip_last_byte,
    idf_project,
    move_app,
    pio_build,
    pio_configs,
    pio_project,
    set_target,
    write_newer,
)

from embr.app import versions as app_versions
from embr.app.archiving import Archiver
from embr.app.checklist import CheckState, preflight
from embr.app.chips import firmware_chips
from embr.app.context import AppContext, open_context
from embr.app.flashplan import PlanError
from embr.app.library import Library
from embr.app.operations import JOB_NOTE_SEPARATOR
from embr.app.tracking import SETTLE_SECONDS, BuildChangedError, Tracker
from embr.app.versions import BackupAbandonedError, BuildVersions, Prepared, VersionBusyError
from embr.core.archive import STRAY_AGE, ArchiveFile
from embr.core.firmware.files import archive_ref
from embr.core.firmware.image_header import read_image_header
from embr.core.firmware.kinds import EntryKind
from embr.core.firmware.model import Source
from embr.core.firmware.tracking import BLANK_NAME, ResolveState, digest
from embr.core.history import FlashRecord, Operation, RecordResult
from embr.core.storage.ids import new_id
from embr.core.storage.lock import FileLock
from embr.core.storage.paths import port_lock_path
from embr.core.vcs import GitState
from embr.core.versions import Origin, Version, elf_entry, flash_entries, minute

GIT = GitState(commit="c" * 40, describe="v1.0-2-gccccccc", dirty=False)


@dataclass
class Rig:
    tracker: Tracker
    clock: Clock
    library: Library
    versions: BuildVersions
    firmware_id: str
    build: Path

    @property
    def app(self) -> Path:
        return self.build / "hello_esp32s3.bin"


@pytest.fixture
def no_git(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """vcs.read_state answers None and records the folders it was asked about."""
    asked: list[Path] = []

    def read_state(folder: Path, **kwargs: Any) -> GitState | None:
        asked.append(folder)
        return None

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)
    return asked


def _rig(context: AppContext, tmp_path: Path, name: str = "hello") -> Rig:
    clock = Clock()
    tracker = Tracker(context, clock=clock)
    versions = BuildVersions(context, tracker, clock=clock)
    library = Library(context, tracker, versions)
    build = idf_project("esp32s3_hello", tmp_path / name)
    firmware = library.import_idf(build)
    return Rig(tracker, clock, library, versions, firmware.id, build)


def _backup(rig: Rig, note: str = "") -> Version:
    rig.clock.advance(60)  # a new minute: default names stay apart
    return rig.versions.backup(rig.firmware_id, origin=Origin.MANUAL, note=note)


def _names_count(context: AppContext) -> int:
    return context.database.execute("SELECT COUNT(*) FROM archive_names").fetchone()[0]


# --- what can be backed up -----------------------------------------------------------------


def test_backup_keeps_the_resolved_build(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    status = rig.tracker.check(rig.firmware_id)
    version = _backup(rig, note="first")

    assert (version.seq, version.origin, version.note) == (1, Origin.MANUAL, "first")
    assert version.digest == digest(status.firmware, erase_all=False)
    assert version.chip == status.firmware.chip == "esp32s3"
    assert version.params.idf_version == status.idf_version
    assert version.params.use_app_version
    assert version.build_path == str(rig.build.resolve())
    resolved = status.firmware.entries
    assert [(e.name, e.kind, e.address, e.sha256, e.size, e.enabled) for e in version.entries] == [
        (e.name, e.kind.value, e.address, e.sha256, e.size, e.enabled) for e in resolved
    ]
    for entry in version.entries:  # stored and indexed, without a name record
        assert context.archive.has(entry.sha256)
    assert {f.sha256 for f in context.archive.files()} == {e.sha256 for e in version.entries}
    assert _names_count(context) == 0

    header = read_image_header(rig.app.read_bytes())
    assert header is not None and header.app_version is not None
    assert version.app_version == header.app_version == version.name  # no git: app version
    assert version.params.project == header.project_name == "hello_esp32s3"
    assert version.params.arduino_version is None


def test_unchanged_content_returns_the_latest_version(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    first = _backup(rig)
    assert _backup(rig) == first

    rig.library.set_param(rig.firmware_id, "erase_all", True)  # an option, not content
    rig.tracker.invalidate(rig.firmware_id)
    assert rig.tracker.check(rig.firmware_id).firmware.erase_all
    assert _backup(rig) == first

    flip_last_byte(rig.app)
    assert rig.tracker.check(rig.firmware_id).state is ResolveState.UPDATED
    second = _backup(rig)
    assert second.seq == 2 and second.id != first.id


def test_changed_flash_settings_make_a_new_version(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    first = _backup(rig)
    edit_json(
        rig.build / "flasher_args.json",
        lambda args: args["flash_settings"].update(flash_mode="qio"),
    )
    if rig.tracker.check(rig.firmware_id).state is ResolveState.NEEDS_CONFIRMATION:
        rig.tracker.confirm(rig.firmware_id)
    second = _backup(rig)
    assert second.seq == 2
    assert [e.sha256 for e in second.entries] == [e.sha256 for e in first.entries]
    assert (first.params.flash_mode, second.params.flash_mode) == ("dio", "qio")


def _building(rig: Rig) -> None:
    recent = (rig.clock.now - datetime.timedelta(seconds=SETTLE_SECONDS / 4)).timestamp()
    os.utime(rig.app, (recent, recent))


def _incomplete(rig: Rig) -> None:
    write_newer(rig.build / "flasher_args.json", b"{")


def _switched(rig: Rig) -> None:
    set_target(rig.build, "esp32")


def _unconfirmed(rig: Rig) -> None:
    move_app(rig.build, 0x20000)


@pytest.mark.parametrize(
    ("change", "state"),
    [
        (_building, ResolveState.BUILDING),
        (_incomplete, ResolveState.INCOMPLETE),
        (_switched, ResolveState.TARGET_SWITCHED),
        (_unconfirmed, ResolveState.NEEDS_CONFIRMATION),
    ],
    ids=["building", "incomplete", "target-switched", "needs-confirmation"],
)
def test_builds_that_cannot_be_flashed_are_refused(
    context: AppContext, tmp_path: Path, no_git: list[Path], change: Any, state: ResolveState
) -> None:
    rig = _rig(context, tmp_path)
    change(rig)
    assert rig.tracker.check(rig.firmware_id).state is state
    with pytest.raises(PlanError):
        rig.versions.prepare(rig.firmware_id)
    assert context.versions.for_firmware(rig.firmware_id) == []
    assert not rig.versions.busy(rig.firmware_id)


def test_fixed_firmware_has_no_versions(context: AppContext, tmp_path: Path) -> None:
    rig = _rig(context, tmp_path)
    files = copy_files(build_files("esp32s3_hello"), tmp_path / "files")
    fixed = fixed_firmware(rig.library, files)
    with pytest.raises(PlanError):
        rig.versions.prepare(fixed.id)
    with pytest.raises(KeyError):
        rig.versions.prepare("01JC0000000000000000000000")


# --- the background copy -------------------------------------------------------------------


def test_a_file_changed_during_the_copy_writes_nothing(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    prepared = rig.versions.prepare(rig.firmware_id)
    assert isinstance(prepared, Prepared)
    flip_last_byte(rig.app)
    with pytest.raises(BuildChangedError) as raised:
        rig.versions.copy(prepared)
    assert raised.value.building
    rig.versions.abandon(prepared)
    assert not rig.versions.busy(rig.firmware_id)
    assert context.versions.for_firmware(rig.firmware_id) == []
    assert context.archive.files() == []
    stored = {p.stem for p in context.paths.archive.glob("*.bin")}
    assert prepared.firmware.entries[-1].sha256 not in stored  # the changed app is not kept


def test_a_failing_backup_is_no_longer_in_progress(
    context: AppContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = _rig(context, tmp_path)

    def broken(folder: Path, **kwargs: Any) -> GitState | None:
        raise RuntimeError("git broke")

    monkeypatch.setattr(app_versions.vcs, "read_state", broken)
    with pytest.raises(RuntimeError):
        _backup(rig)
    assert not rig.versions.busy(rig.firmware_id)
    assert context.versions.for_firmware(rig.firmware_id) == []


def test_one_backup_per_firmware_at_a_time(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    prepared = rig.versions.prepare(rig.firmware_id)
    assert isinstance(prepared, Prepared)
    with pytest.raises(VersionBusyError):
        rig.versions.prepare(rig.firmware_id)
    version = rig.versions.commit(prepared, rig.versions.copy(prepared), origin=Origin.AUTO)
    assert version.origin is Origin.AUTO
    assert not rig.versions.busy(rig.firmware_id)
    assert rig.versions.prepare(rig.firmware_id) == version  # same content again


def test_deleting_the_firmware_during_a_backup_writes_nothing(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    prepared = rig.versions.prepare(rig.firmware_id)
    assert isinstance(prepared, Prepared)
    copied = rig.versions.copy(prepared)
    rig.library.delete_firmware(rig.firmware_id)
    with pytest.raises(KeyError):
        rig.versions.commit(prepared, copied, origin=Origin.MANUAL)
    assert context.versions.for_firmware(rig.firmware_id) == []


def test_another_process_deleting_the_firmware_during_a_backup_writes_nothing(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    """This process does not know: the commit finds the firmware file gone under the
    database write lock, and no version without a firmware is left behind."""
    rig = _rig(context, tmp_path)
    prepared = rig.versions.prepare(rig.firmware_id)
    assert isinstance(prepared, Prepared)
    copied = rig.versions.copy(prepared)
    other = open_context(context.paths, cli=True)
    try:
        Library(other, Tracker(other, persist=False)).delete_firmware(rig.firmware_id)
    finally:
        other.close()
    with pytest.raises(KeyError):
        rig.versions.commit(prepared, copied, origin=Origin.MANUAL)
    assert context.versions.for_firmware(rig.firmware_id) == []
    assert rig.versions.in_progress() == set()


# --- git and the app version ---------------------------------------------------------------


def test_idf_git_state_comes_from_the_project_folder(
    context: AppContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = _rig(context, tmp_path)
    project = tmp_path / "hello"
    edit_json(
        rig.build / "project_description.json",
        lambda d: d.update(project_path=str(project)),
    )
    asked: list[Path] = []

    def read_state(folder: Path, **kwargs: Any) -> GitState | None:
        asked.append(folder)
        return GIT

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)
    version = _backup(rig)
    assert asked == [project]
    assert (version.git_commit, version.git_describe, version.git_dirty) == (
        GIT.commit,
        GIT.describe,
        GIT.dirty,
    )
    assert version.name == GIT.describe


def test_idf_without_a_project_path_skips_git(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    edit_json(rig.build / "project_description.json", lambda d: d.pop("project_path"))
    version = _backup(rig)
    assert no_git == []
    assert version.git_commit is None


def _pio(
    context: AppContext, tmp_path: Path, sample: str, *, packages: bool = True
) -> tuple[Rig, Path]:
    root, core = tmp_path / "project", tmp_path / "core"
    pio_project(sample, root, core)
    if not packages:
        shutil.rmtree(core / "packages")
    configs = pio_configs(core, FakePio())
    configs.load(root)
    clock = Clock()
    tracker = Tracker(context, clock=clock, pio=configs)
    versions = BuildVersions(context, tracker, clock=clock)
    library = Library(context, tracker, versions)
    [firmware] = library.import_pio(root, ["esp32-s3-devkitc-1"])
    build = pio_build(root, "esp32-s3-devkitc-1")
    return Rig(tracker, clock, library, versions, firmware.id, build), root


def test_pio_arduino_keeps_but_does_not_use_the_app_version(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig, root = _pio(context, tmp_path, "arduino_esp32s3_otadata")
    version = _backup(rig)
    assert no_git == [root]
    assert not version.params.use_app_version
    assert version.app_version is not None  # the Arduino core's text, kept as read
    assert version.shown_app_version is None
    assert version.name == minute(version.created_at)
    # the descriptor's ESP-IDF version is the core's; the package says which core
    header = read_image_header((rig.build / "firmware.bin").read_bytes())
    assert header is not None and version.params.idf_version == header.idf_ver
    assert version.params.arduino_version == "3.20017.241212+sha.dcc1105b"
    assert version.params.project == f"{root.name} \u00b7 esp32-s3-devkitc-1"


def test_pio_espidf_uses_the_app_version(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig, root = _pio(context, tmp_path, "espidf_esp32s3")
    version = _backup(rig)
    assert no_git == [root]
    assert version.params.use_app_version
    assert version.app_version is not None and version.name == version.app_version
    assert version.params.project == f"{root.name} \u00b7 esp32-s3-devkitc-1"
    assert version.params.idf_version and version.params.arduino_version is None


def test_a_blank_entry_is_kept_as_its_bytes(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig, _ = _pio(context, tmp_path, "arduino_esp32s3_otadata", packages=False)
    status = rig.tracker.check(rig.firmware_id)
    blank = next(e for e in status.firmware.entries if e.name == BLANK_NAME)
    version = _backup(rig)
    kept = next(e for e in version.entries if e.name == BLANK_NAME)
    assert (kept.kind, kept.address, kept.sha256, kept.size) == (
        EntryKind.OTADATA.value,
        blank.address,
        blank.sha256,
        blank.size,
    )
    assert context.archive.path(kept.sha256).read_bytes() == b"\xff" * blank.size
    assert version.digest == digest(status.firmware, erase_all=False)


# --- deleting ------------------------------------------------------------------------------


def _two_versions(rig: Rig) -> tuple[Version, Version]:
    first = _backup(rig)
    flip_last_byte(rig.app)
    second = _backup(rig)
    return first, second


def _app_sha(version: Version) -> str:
    return next(e.sha256 for e in version.entries if e.kind == EntryKind.APP.value)


def test_deleting_a_version_reclaims_only_its_own_files(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    first, second = _two_versions(rig)
    shared = {e.sha256 for e in first.entries} & {e.sha256 for e in second.entries}
    assert shared and _app_sha(first) not in shared
    unrelated = context.archive.add(b"kept for Clean archive", original_name="other.bin")

    assert rig.versions.exclusive_size(rig.firmware_id) == sum(
        {e.sha256: e.size for v in (first, second) for e in v.entries}.values()
    )
    assert rig.versions.freed_by([first.id]) == next(
        e.size for e in first.entries if e.kind == EntryKind.APP.value
    )
    assert rig.versions.freed_by([first.id, second.id, "unknown"]) == sum(
        {e.sha256: e.size for v in (first, second) for e in v.entries}.values()
    )
    rig.versions.delete([first.id])
    assert context.versions.get(first.id) is None
    assert not context.archive.has(_app_sha(first))
    for sha in shared | {_app_sha(second), unrelated.sha256}:
        assert context.archive.has(sha)
    assert {f.sha256 for f in context.archive.files()} == {
        *(e.sha256 for e in second.entries),
        unrelated.sha256,
    }


def test_files_a_firmware_entry_uses_are_not_reclaimed(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    version = _backup(rig)
    app = _app_sha(version)
    holder = context.firmware.create("holder", source=Source.ARCHIVED)
    entry = next(e for e in rig.tracker.check(rig.firmware_id).firmware.entries)
    holder.entries = [entry]
    entry.file = archive_ref(app)
    context.firmware.save(holder)

    assert rig.versions.exclusive_size(rig.firmware_id) == sum(
        e.size for e in version.entries if e.sha256 != app
    )
    rig.versions.delete([version.id])
    assert context.archive.has(app)
    assert {f.sha256 for f in context.archive.files()} == {app}


def test_files_another_firmwares_version_uses_are_not_reclaimed(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    one = _rig(context, tmp_path, "one")
    other = _rig(context, tmp_path, "other")  # the same sample: the same files
    version = _backup(one)
    kept = _backup(other)
    assert one.versions.exclusive_size(one.firmware_id) == 0
    one.versions.delete([version.id])
    for entry in kept.entries:
        assert context.archive.has(entry.sha256)


def test_space_freed_by_deleting_firmware_together(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    one = _rig(context, tmp_path, "one")
    other = _rig(context, tmp_path, "other")  # the same sample: the same files
    version = _backup(one)
    _backup(other)
    every = sum({e.sha256: e.size for e in version.entries}.values())
    assert one.versions.freed_by_deleting([one.firmware_id]) == 0  # the other keeps them
    both = [one.firmware_id, other.firmware_id]
    assert one.versions.freed_by_deleting([*both, "unknown"]) == every > 0
    for firmware_id in both:
        one.library.delete_firmware(firmware_id)
    assert list(context.archive.files()) == []


def test_clean_archive_keeps_version_files(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    version = _backup(rig)
    unrelated = context.archive.add(b"unused", original_name="other.bin")
    archiver = Archiver(context, rig.tracker)

    assert [f.sha256 for f in archiver.unreferenced()] == [unrelated.sha256]
    usage = {u.file.sha256: u.firmware_ids for u in archiver.usage()}
    assert usage[unrelated.sha256] == ()
    for entry in version.entries:
        assert usage[entry.sha256] == (rig.firmware_id,)
    cleaned = archiver.clean([f.sha256 for f in context.archive.files()])
    assert cleaned.deleted == 1
    assert all(context.archive.has(e.sha256) for e in version.entries)


def test_deleting_the_firmware_drops_its_versions(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    first, second = _two_versions(rig)
    rig.library.delete_firmware(rig.firmware_id)
    assert context.versions.for_firmware(rig.firmware_id) == []
    assert context.database.execute("SELECT COUNT(*) FROM version_counters").fetchone()[0] == 0
    assert context.archive.files() == []
    for version in (first, second):
        assert all(not context.archive.has(e.sha256) for e in version.entries)


def test_deleting_a_project_with_its_firmware_drops_their_versions(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    project = rig.library.create_project("p")
    rig.library.move_firmware(rig.firmware_id, project.id)
    version = _backup(rig)

    rig.library.delete_project(project.id)  # the firmware stays, standalone
    assert context.versions.get(version.id) == version
    project = rig.library.create_project("q")
    rig.library.move_firmware(rig.firmware_id, project.id)
    rig.library.delete_project(project.id, delete_firmware=True)
    assert context.versions.get(version.id) is None
    assert context.archive.files() == list[ArchiveFile]()


# --- using a version -----------------------------------------------------------------------


def test_a_version_as_firmware_is_its_build(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    project = rig.library.create_project("p")
    rig.library.move_firmware(rig.firmware_id, project.id, "board")
    version = _backup(rig)
    flip_last_byte(rig.app)  # the build moves on; the version does not
    rig.library.set_param(rig.firmware_id, "erase_all", True)

    shown = rig.versions.as_firmware(version)
    assert (shown.id, shown.name, shown.project_id, shown.device) == (
        rig.firmware_id,
        context.firmware.get(rig.firmware_id).name,
        project.id,
        "board",
    )
    assert (shown.source, shown.read_only, shown.erase_all) == (Source.ARCHIVED, True, True)
    assert digest(shown, erase_all=False) == version.digest
    assert [e.file for e in shown.entries] == [archive_ref(e.sha256) for e in version.entries]
    assert firmware_chips(context, shown) == ("esp32s3",)
    table = next(e for e in shown.entries if e.kind == EntryKind.PARTITION_TABLE)
    assert table.chip == "esp32s3"  # names no chip itself: the version's chip
    items = preflight(context, shown, None, None)
    assert not [i for i in items if i.state == CheckState.REFUSE]
    assert len(context.firmware.all()) == 1  # nothing saved


def test_a_version_saved_as_firmware(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    project = rig.library.create_project("p")
    rig.library.move_firmware(rig.firmware_id, project.id, "board")
    version = _backup(rig)
    names = _names_count(context)

    saved = rig.versions.save_as_firmware(version.id, " demo ")
    again = rig.versions.save_as_firmware(version.id, "demo")
    assert (saved.name, again.name) == ("demo", "demo (2)")
    assert (saved.source, saved.project_id, saved.device) == (Source.ARCHIVED, project.id, "board")
    assert saved.entries == context.firmware.get(saved.id).entries
    assert [e.file for e in saved.entries] == [archive_ref(e.sha256) for e in version.entries]
    shown = rig.versions.as_firmware(version)
    assert (saved.flash, saved.before, saved.after) == (shown.flash, shown.before, shown.after)
    assert saved.entries[0].chip is None  # the bootloader names its chip itself
    assert firmware_chips(context, saved) == ("esp32s3",)
    assert f"version #{version.seq}" in saved.archived_from
    assert version.build_path in saved.archived_from
    assert _names_count(context) == names
    today = rig.clock().date().isoformat()
    source_name = context.firmware.get(rig.firmware_id).name
    assert rig.versions.save_as_firmware(version.id).name == f"{source_name} (archived {today})"

    rig.versions.delete([version.id])  # the saved firmware still uses the files
    assert all(context.archive.has(e.sha256) for e in version.entries)
    with pytest.raises(KeyError):
        rig.versions.save_as_firmware(version.id)


def test_deleting_a_version_during_a_backup_keeps_the_files_it_reuses(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    first = _backup(rig)
    flip_last_byte(rig.app)  # a new app; the bootloader and partition table stay the same
    prepared = rig.versions.prepare(rig.firmware_id)
    assert isinstance(prepared, Prepared)
    copied = rig.versions.copy(prepared)  # reuses the files the first version stored
    rig.versions.delete([first.id])  # while the copy is not recorded yet
    second = rig.versions.commit(prepared, copied, origin=Origin.MANUAL)
    for entry in second.entries:
        assert context.archive.has(entry.sha256)
        assert (context.paths.archive / f"{entry.sha256}.bin").is_file()
    assert rig.versions.in_progress() == set()


@pytest.mark.parametrize("removal", ["delete version", "clean archive"])
def test_a_backup_whose_file_another_process_removed_is_abandoned(
    context: AppContext, tmp_path: Path, no_git: list[Path], removal: str
) -> None:
    """The GUI and the command line each have their own connection and know nothing of the
    other's backups in progress; the database write lock orders removal and commit."""
    rig = _rig(context, tmp_path)
    first = _backup(rig)
    flip_last_byte(rig.app)  # a new app; the bootloader and partition table stay the same
    prepared = rig.versions.prepare(rig.firmware_id)
    assert isinstance(prepared, Prepared)
    copied = rig.versions.copy(prepared)  # reuses the files the first version stored
    other = open_context(context.paths, cli=True)
    try:
        other_versions = BuildVersions(other, Tracker(other, persist=False))
        if removal == "delete version":
            other_versions.delete([first.id])
        else:
            rig.versions.delete([first.id])  # this process keeps the files it reuses...
            shared = [sha for sha, _ in copied.files if context.archive.has(sha)]
            assert shared
            # ...the other process does not know about this backup
            archiver = Archiver(other, Tracker(other, persist=False))
            assert archiver.clean(shared).deleted == len(set(shared))
    finally:
        other.close()

    with pytest.raises(BackupAbandonedError):
        rig.versions.commit(prepared, copied, origin=Origin.MANUAL)
    assert context.versions.for_firmware(rig.firmware_id) == []  # nothing written
    assert rig.versions.in_progress() == set()
    again = _backup(rig)  # backing up again stores the files again
    assert all(context.archive.has(e.sha256) for e in again.entries)


def test_files_a_committed_backup_reuses_stay_when_another_process_deletes(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    first = _backup(rig)
    flip_last_byte(rig.app)
    second = _backup(rig)
    other = open_context(context.paths, cli=True)
    try:
        BuildVersions(other, Tracker(other, persist=False)).delete([first.id])
    finally:
        other.close()
    for entry in second.entries:
        assert (context.paths.archive / f"{entry.sha256}.bin").is_file()


def test_clean_archive_keeps_the_files_of_a_backup_in_progress(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    first = _backup(rig)
    flip_last_byte(rig.app)
    prepared = rig.versions.prepare(rig.firmware_id)
    assert isinstance(prepared, Prepared)
    rig.versions.delete([first.id])  # the old app is reclaimed, the shared files are not
    archiver = Archiver(context, rig.tracker, pending=rig.versions.in_progress)
    assert archiver.unreferenced() == []
    shared = [e.sha256 for e in prepared.firmware.entries if context.archive.has(e.sha256)]
    assert shared and archiver.clean(shared).deleted == 0
    rig.versions.abandon(prepared)
    assert {f.sha256 for f in archiver.unreferenced()} == set(shared)


def test_clean_archive_finds_the_files_a_failed_backup_left(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    """A backup stores its files before it registers them; one that fails in between leaves
    files the index does not list. Clean archive lists and deletes them once STRAY_AGE
    old; newer ones may belong to a backup another process is copying."""
    rig = _rig(context, tmp_path)
    prepared = rig.versions.prepare(rig.firmware_id)
    assert isinstance(prepared, Prepared)
    copied = rig.versions.copy(prepared)
    rig.versions.abandon(prepared)  # as after a failed commit
    stored = {sha for sha, _ in copied.files}
    archiver = Archiver(context, rig.tracker, pending=rig.versions.in_progress)
    assert archiver.unreferenced() == []  # just written
    old = time.time() - STRAY_AGE.total_seconds() - 60
    for sha in stored:
        os.utime(context.archive.path(sha), (old, old))
    assert {f.sha256 for f in archiver.unreferenced()} == stored
    listed = [u for u in archiver.usage() if u.file.sha256 in stored]
    assert len(listed) == len(stored) and all(u.firmware_ids == () for u in listed)
    assert archiver.clean(sorted(stored)).deleted == len(stored)
    assert not any(context.archive.has(sha) for sha in stored)
    assert archiver.unreferenced() == []


# --- the app ELF -------------------------------------------------------------------------


def _with_elf(rig: Rig, image: Path, data: bytes = b"\x7fELF demo") -> Path:
    """Write the ELF the build links `image` from, as old as the image (so the build does
    not look like it is still running), and turn keep_elf on."""
    elf = image.with_suffix(".elf")
    elf.write_bytes(data)
    stat = image.stat()
    os.utime(elf, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    rig.library.set_keep_elf(rig.firmware_id, True)
    return elf


def test_a_kept_elf_is_stored_but_never_flashed(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    plain = rig.tracker.check(rig.firmware_id)
    elf = _with_elf(rig, rig.app)
    version = _backup(rig)

    kept = elf_entry(version)
    assert kept is not None and version.entries[-1] == kept
    assert (kept.name, kept.address, kept.enabled) == ("hello_esp32s3.elf", None, False)
    assert context.archive.path(kept.sha256).read_bytes() == elf.read_bytes()
    assert version.digest == digest(plain.firmware, erase_all=False)  # not part of the content
    assert [e.name for e in flash_entries(version)] == [e.name for e in plain.firmware.entries]
    shown = rig.versions.as_firmware(version)
    assert [e.sha256 for e in shown.entries] == [e.sha256 for e in flash_entries(version)]
    saved = rig.versions.save_as_firmware(version.id)
    assert kept.sha256 not in {e.sha256 for e in saved.entries}

    _with_elf(rig, rig.app, b"\x7fELF other")  # only the ELF changed: no new version
    assert _backup(rig) == version


def test_no_elf_is_kept_when_off_or_missing(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    elf = _with_elf(rig, rig.app)
    rig.library.set_keep_elf(rig.firmware_id, False)
    first = _backup(rig)
    assert elf_entry(first) is None

    rig.library.set_keep_elf(rig.firmware_id, True)
    elf.unlink()
    flip_last_byte(rig.app)
    second = _backup(rig)  # made without it
    assert second.seq == 2 and elf_entry(second) is None


def test_the_elf_of_a_deleted_version_is_reclaimed_and_kept_by_clean_archive(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    _with_elf(rig, rig.app)
    version = _backup(rig)
    kept = elf_entry(version)
    assert kept is not None
    assert rig.versions.exclusive_size(rig.firmware_id) == sum(e.size for e in version.entries)

    archiver = Archiver(context, rig.tracker)
    archiver.clean([f.sha256 for f in context.archive.files()])
    assert context.archive.has(kept.sha256)
    assert rig.versions.freed_by([version.id]) == sum(e.size for e in version.entries)
    rig.versions.delete([version.id])
    assert not context.archive.has(kept.sha256)


def test_pio_keeps_the_elf_next_to_the_app(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig, _ = _pio(context, tmp_path, "espidf_esp32s3")
    _with_elf(rig, rig.build / "firmware.bin")
    kept = elf_entry(_backup(rig))
    assert kept is not None and kept.name == "firmware.elf"


def test_pio_keeps_the_elf_of_a_custom_progname(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    """As measured on espressif32 6.12.0 and read in the pioarduino builder: PROGNAME names
    both <name>.bin and <name>.elf in the env's build folder; the old firmware.bin and
    firmware.elf stay until a clean. The ELF kept is the one of the app image followed."""
    rig, _ = _pio(context, tmp_path, "espidf_esp32s3")
    old = rig.build / "firmware.bin"
    _with_elf(rig, old, b"\x7fELF old")
    data = bytearray(old.read_bytes())
    data[-1] ^= 0xFF
    app = rig.build / "my_app.bin"
    app.write_bytes(bytes(data))
    stamp = old.stat().st_mtime_ns + 5 * 10**9
    os.utime(app, ns=(stamp, stamp))
    _with_elf(rig, app, b"\x7fELF my_app")
    edit_json(  # what pio reports once PROGNAME is set
        rig.build / "idedata.json",
        lambda d: d.update(prog_path=d["prog_path"].replace("firmware.elf", "my_app.elf")),
    )
    rig.tracker.invalidate(rig.firmware_id)

    kept = elf_entry(_backup(rig))
    assert kept is not None and kept.name == "my_app.elf"
    assert context.archive.path(kept.sha256).read_bytes() == b"\x7fELF my_app"


# --- automatic backup ------------------------------------------------------------------


def test_wants_auto(context: AppContext, tmp_path: Path, no_git: list[Path]) -> None:
    rig = _rig(context, tmp_path)
    versions = rig.versions

    def wants() -> bool:
        return versions.wants_auto(rig.tracker.check(rig.firmware_id))

    assert not wants()  # off
    rig.library.set_auto_snapshot(rig.firmware_id, True)
    assert wants()
    prepared = versions.prepare(rig.firmware_id)
    assert isinstance(prepared, Prepared)
    assert not wants()  # a backup of it is in progress
    versions.abandon(prepared)
    _backup(rig)
    assert not wants()  # the latest version has this content
    flip_last_byte(rig.app)
    assert wants()
    _unconfirmed(rig)
    assert not wants()  # not flashable

    fixed = rig.library.create_firmware("fixed")
    assert not versions.wants_auto(rig.tracker.check(fixed.id))


# --- automatic clean-up -------------------------------------------------------------------


def _auto(rig: Rig, origin: Origin = Origin.AUTO) -> Version:
    """A new build backed up as `origin`, with the clean-up afterwards."""
    flip_last_byte(rig.app)
    rig.clock.advance(60)
    version = rig.versions.backup(rig.firmware_id, origin=origin)
    rig.versions.prune(rig.firmware_id)
    return version


def _keep(context: AppContext, count: int) -> None:
    context.settings.set("versions", "keep_auto", str(count))


def _seqs(context: AppContext, rig: Rig) -> list[int]:
    return [v.seq for v in context.versions.for_firmware(rig.firmware_id)]


def test_only_the_latest_automatic_and_cli_versions_are_kept(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    _keep(context, 2)
    manual = _backup(rig)  # #1, never removed by the clean-up
    _auto(rig)  # #2
    _auto(rig, Origin.CLI)  # #3
    assert _seqs(context, rig) == [3, 2, 1]
    _auto(rig)  # #4: #2 goes
    assert _seqs(context, rig) == [4, 3, 1]
    assert rig.versions.prune(rig.firmware_id) == []

    _keep(context, 1)  # read each time
    removed = rig.versions.prune(rig.firmware_id)
    assert [v.seq for v in removed] == [3]
    assert _seqs(context, rig) == [4, manual.seq]


def test_nothing_is_cleaned_up_while_the_firmware_is_flashed(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    """A command line flashing a version beside the window's automatic backup: that
    version has no record yet, so the clean-up waits until the job has ended."""
    rig = _rig(context, tmp_path)
    _keep(context, 1)
    _auto(rig)
    lock = FileLock(port_lock_path(context.paths, "COM7"))
    assert lock.acquire()  # held here, refused to any other FileLock: another process's job
    try:
        lock.write_note(f"{rig.firmware_id}{JOB_NOTE_SEPARATOR}COM7")
        _auto(rig)
        assert _seqs(context, rig) == [2, 1]
    finally:
        lock.release()
    assert [v.seq for v in rig.versions.prune(rig.firmware_id)] == [1]


def _pin(context: AppContext, version: Version) -> None:
    context.versions.set_pinned(version.id, True)


def _rename(context: AppContext, version: Version) -> None:
    context.versions.rename(version.id, "kept by hand")


def _note(context: AppContext, version: Version) -> None:
    context.versions.set_note(version.id, "works with board rev B")


def _flashed(context: AppContext, version: Version) -> None:
    context.history.add(
        FlashRecord(
            id=new_id(),
            operation=Operation.FLASH,
            timestamp="2026-11-26T12:00:00",
            result=RecordResult.OK,
            firmware_id=version.firmware_id,
            mac="aa:bb:cc:dd:ee:ff",
            version_id=version.id,
        )
    )


@pytest.mark.parametrize("exempt", [_pin, _rename, _note, _flashed])
def test_exempt_versions_are_kept_and_take_no_place(
    context: AppContext, tmp_path: Path, no_git: list[Path], exempt: Any
) -> None:
    rig = _rig(context, tmp_path)
    _keep(context, 1)
    first = _auto(rig)
    exempt(context, first)
    second = _auto(rig)
    assert _seqs(context, rig) == [second.seq, first.seq]  # #1 does not count
    third = _auto(rig)
    assert _seqs(context, rig) == [third.seq, first.seq]


def test_the_clean_up_reclaims_only_files_no_one_else_uses(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    _keep(context, 1)
    first = _auto(rig)
    app = next(e for e in first.entries if e.name == rig.app.name)
    shared = [e.sha256 for e in first.entries if e.name != rig.app.name]
    _auto(rig)
    assert not context.archive.has(app.sha256)  # only #1 used this app image
    assert all(context.archive.has(sha) for sha in shared)  # #2 uses the rest


# --- Clean versions... -----------------------------------------------------------------


def test_clean_candidates(context: AppContext, tmp_path: Path, no_git: list[Path]) -> None:
    rig = _rig(context, tmp_path)
    first = _backup(rig)  # manual: Clean versions... may remove any version
    second = _auto(rig)
    context.versions.set_pinned(second.id, True)
    third = _auto(rig)
    fourth = _auto(rig)

    removed, pinned = rig.versions.clean_candidates(rig.firmware_id, keep_latest=1)
    assert ([v.id for v in removed], [v.id for v in pinned]) == (
        [third.id, first.id],
        [second.id],
    )
    assert rig.versions.clean_candidates(rig.firmware_id, keep_latest=10) == ([], [])
    day = fourth.created_at[:10]
    assert rig.versions.clean_candidates(rig.firmware_id, before=day) == ([], [])
    later = (datetime.date.fromisoformat(day) + datetime.timedelta(days=1)).isoformat()
    removed, pinned = rig.versions.clean_candidates(rig.firmware_id, before=later)
    assert [v.id for v in removed] == [fourth.id, third.id, first.id]
    with pytest.raises(ValueError):
        rig.versions.clean_candidates(rig.firmware_id)


def test_set_keep_auto_is_saved_within_its_bounds(
    context: AppContext, tmp_path: Path, no_git: list[Path]
) -> None:
    rig = _rig(context, tmp_path)
    rig.versions.set_keep_auto(500)
    assert rig.versions.keep_auto() == 200
    rig.versions.set_keep_auto(0)
    assert rig.versions.keep_auto() == 1
    assert "keep_auto = 1" in context.paths.settings.read_text(encoding="utf-8")
