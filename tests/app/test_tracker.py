"""app/tracking: when sources are read again, auto-follow, BUILDING and the flash-time check. The
tracker clock is injected; build files are written an hour in the past, so only files touched on
purpose look recent."""

import datetime
import hashlib
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest
from app_testkit import (
    Clock,
    build_files,
    copy_files,
    fixed_firmware,
    flip_last_byte,
    idf_project,
    link_build,
    make_newer,
    move_app,
)

from embr.app.archiving import Archiver
from embr.app.context import AppContext
from embr.app.flashplan import PlanError
from embr.app.library import Library
from embr.app.tracking import SETTLE_SECONDS, BuildChangedError, Tracker
from embr.core.firmware.filecache import FileCache
from embr.core.firmware.model import Firmware
from embr.core.firmware.store import FirmwareStore
from embr.core.firmware.tracking import EntryMark, ResolveState, digest
from embr.core.storage.documents import DocumentsLock
from embr.i18n import Language, current, set_language, tr

APP = "app:hello_esp32s3.bin"


@dataclass
class Rig:
    tracker: Tracker
    cache: FileCache
    clock: Clock
    library: Library
    firmware_id: str
    build: Path

    @property
    def app(self) -> Path:
        return self.build / "hello_esp32s3.bin"


def _rig(context: AppContext, tmp_path: Path) -> Rig:
    clock, cache = Clock(), FileCache()
    tracker = Tracker(context, cache=cache, clock=clock)
    library = Library(context, tracker)
    build = idf_project("esp32s3_hello", tmp_path / "hello")
    firmware = library.import_idf(build)
    return Rig(tracker, cache, clock, library, firmware.id, build)


def test_unchanged_sources_return_the_cached_status(context: AppContext, tmp_path: Path) -> None:
    rig = _rig(context, tmp_path)
    first = rig.tracker.check(rig.firmware_id)
    assert first.state is ResolveState.OK
    hashed = rig.cache.hashed

    rig.clock.advance(10)
    assert rig.tracker.check(rig.firmware_id) == first  # same checked_at: nothing resolved
    assert rig.tracker.cached(rig.firmware_id) == first
    assert rig.cache.hashed == hashed

    rig.tracker.invalidate(rig.firmware_id)
    again = rig.tracker.check(rig.firmware_id)
    assert (again.state, again.checked_at) == (ResolveState.OK, rig.clock.now)
    assert rig.cache.hashed == hashed  # resolved again, but no file was hashed again


def test_content_change_is_followed_and_saved(context: AppContext, tmp_path: Path) -> None:
    rig = _rig(context, tmp_path)
    first = rig.tracker.check(rig.firmware_id)
    saved = context.firmware.get(rig.firmware_id).last_resolved

    flip_last_byte(rig.app)
    rig.clock.advance(10)
    status = rig.tracker.check(rig.firmware_id)

    assert (status.state, status.updated_at) == (ResolveState.UPDATED, rig.clock.now)
    assert status.marks[APP] is EntryMark.CHANGED
    assert status.digest != first.digest
    assert context.firmware.get(rig.firmware_id).last_resolved != saved
    rig.tracker.mark_seen(rig.firmware_id)
    cached = rig.tracker.cached(rig.firmware_id)
    assert cached is not None and cached.updated_at is None


def test_accepting_a_build_keeps_a_rename_made_meanwhile(
    context: AppContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another process (its own lock handle) renames the firmware while the build is being
    read: the accepted build is saved on top of that rename, not over it."""
    rig = _rig(context, tmp_path)
    rig.tracker.check(rig.firmware_id)
    before = context.firmware.get(rig.firmware_id).last_resolved
    other = FirmwareStore(
        context.paths.firmwares, context.paths.backup, DocumentsLock(context.paths.documents_lock)
    )
    evaluate = rig.tracker._evaluate  # pyright: ignore[reportPrivateUsage]

    def renamed_meanwhile(firmware: Firmware, now: datetime.datetime) -> object:
        found = evaluate(firmware, now)
        other.rename(rig.firmware_id, "renamed elsewhere")
        return found

    monkeypatch.setattr(rig.tracker, "_evaluate", renamed_meanwhile)
    flip_last_byte(rig.app)
    rig.clock.advance(10)
    assert rig.tracker.check(rig.firmware_id).state is ResolveState.UPDATED
    saved = context.firmware.get(rig.firmware_id)
    assert saved.name == "renamed elsewhere"
    assert saved.last_resolved != before


def test_recently_written_file_means_building(context: AppContext, tmp_path: Path) -> None:
    rig = _rig(context, tmp_path)
    shown = rig.tracker.check(rig.firmware_id).digest
    recent = (rig.clock.now - datetime.timedelta(seconds=SETTLE_SECONDS / 4)).timestamp()
    os.utime(rig.app, (recent, recent))

    status = rig.tracker.check(rig.firmware_id)
    assert status.state is ResolveState.BUILDING
    with pytest.raises(BuildChangedError) as raised:
        rig.tracker.verify_for_flash(rig.firmware_id, shown)
    assert raised.value.building
    language = current()
    set_language(Language.ZH_CN)
    try:
        (problem,) = status.problems
        assert problem == "The build output changed moments ago; waiting for it to settle."
        assert tr(problem) == "构建产物刚刚有变化，正在等待写入完成。"  # noqa: RUF001
    finally:
        set_language(language)

    rig.clock.advance(SETTLE_SECONDS + 1)  # BUILDING was not cached
    assert rig.tracker.check(rig.firmware_id).state is ResolveState.OK


def test_libraries_newer_than_the_app_mean_building(context: AppContext, tmp_path: Path) -> None:
    """New libraries compiled, app not linked yet: the flash files have been unchanged for
    longer than SETTLE_SECONDS, but the build is still running and nothing old is accepted
    with something new."""
    rig = _rig(context, tmp_path)
    linked = link_build(rig.build)
    assert rig.tracker.check(rig.firmware_id).state is ResolveState.OK
    shown = rig.tracker.check(rig.firmware_id).digest

    make_newer(linked.library, than=linked.image)
    status = rig.tracker.check(rig.firmware_id)
    assert status.state is ResolveState.BUILDING
    (problem,) = status.problems
    assert problem.startswith(f"{linked.image.name} is older than the files it is built from.")
    with pytest.raises(BuildChangedError) as raised:
        rig.tracker.verify_for_flash(rig.firmware_id, shown)
    assert raised.value.building
    language = current()
    set_language(Language.ZH_CN)
    try:
        assert tr(problem) == (
            f"{linked.image.name} 比生成它的文件旧。如果当前没有在构建，可能是上次构建被中断，"  # noqa: RUF001
            "或这些文件在构建后被改动；请重新构建工程。"  # noqa: RUF001
        )
    finally:
        set_language(language)

    make_newer(linked.elf, than=linked.library)  # linked; the same image written again
    make_newer(linked.image, than=linked.elf)
    assert rig.tracker.check(rig.firmware_id).state is ResolveState.OK


def test_confirm_accepts_a_structural_change(context: AppContext, tmp_path: Path) -> None:
    rig = _rig(context, tmp_path)
    rig.tracker.check(rig.firmware_id)
    with pytest.raises(ValueError):
        rig.tracker.confirm(rig.firmware_id)

    move_app(rig.build, 0x20000)
    assert rig.tracker.check(rig.firmware_id).state is ResolveState.NEEDS_CONFIRMATION
    confirmed = rig.tracker.confirm(rig.firmware_id)
    assert confirmed.state is ResolveState.OK
    app = next(e for e in confirmed.firmware.entries if e.id == APP)
    assert app.address == 0x20000


def test_missing_build_and_change_directory(context: AppContext, tmp_path: Path) -> None:
    rig = _rig(context, tmp_path)
    rig.tracker.check(rig.firmware_id)
    shutil.rmtree(rig.build)
    assert rig.tracker.check(rig.firmware_id).state is ResolveState.MISSING

    moved = idf_project("esp32s3_hello", tmp_path / "moved")
    assert rig.tracker.set_build_dir(rig.firmware_id, moved).state is ResolveState.OK
    build_ref = context.firmware.get(rig.firmware_id).build_ref
    assert build_ref is not None and Path(build_ref.path).resolve() == moved.resolve()

    fixed = rig.library.create_firmware("fixed")
    with pytest.raises(ValueError):
        rig.tracker.set_build_dir(fixed.id, moved)


def test_verify_for_flash_refuses_a_changed_build(context: AppContext, tmp_path: Path) -> None:
    rig = _rig(context, tmp_path)
    shown = rig.tracker.check(rig.firmware_id).digest
    assert digest(rig.tracker.verify_for_flash(rig.firmware_id, shown)) == shown

    flip_last_byte(rig.app)  # followed automatically, but not what the UI showed
    with pytest.raises(BuildChangedError) as raised:
        rig.tracker.verify_for_flash(rig.firmware_id, shown)
    assert not raised.value.building
    assert raised.value.status.state is ResolveState.UPDATED
    assert raised.value.status.digest != shown
    assert digest(rig.tracker.verify_for_flash(rig.firmware_id, raised.value.status.digest)) == (
        raised.value.status.digest
    )


def test_verify_for_flash_refuses_a_build_needing_confirmation(
    context: AppContext, tmp_path: Path
) -> None:
    rig = _rig(context, tmp_path)
    move_app(rig.build, 0x20000)
    with pytest.raises(PlanError) as raised:
        rig.tracker.verify_for_flash(rig.firmware_id, None)
    assert not isinstance(raised.value, BuildChangedError)


def test_fixed_firmware_with_a_changed_file_needs_confirmation(
    context: AppContext, tmp_path: Path
) -> None:
    clock = Clock()
    tracker = Tracker(context, clock=clock)
    library = Library(context, tracker)
    files = copy_files(build_files("esp32s3_hello"), tmp_path / "files")
    firmware = fixed_firmware(library, files)
    assert tracker.check(firmware.id).state is ResolveState.OK

    app = files[2]
    flip_last_byte(app)
    clock.advance(10)
    assert tracker.check(firmware.id).state is ResolveState.NEEDS_CONFIRMATION
    assert tracker.confirm(firmware.id).state is ResolveState.OK
    sha = hashlib.sha256(app.read_bytes()).hexdigest()
    assert sha in {e.sha256 for e in context.firmware.get(firmware.id).entries}


def test_a_file_changed_right_after_it_was_hashed_is_checked_again(
    context: AppContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock, cache = Clock(), FileCache()
    tracker = Tracker(context, cache=cache, clock=clock)
    library = Library(context, tracker)
    files = copy_files(build_files("esp32s3_hello"), tmp_path / "files")
    firmware = fixed_firmware(library, files)
    assert tracker.check(firmware.id).state is ResolveState.OK
    app = files[2]
    real = cache.digest
    pending = [app]

    def digest_then_changed(path: Path) -> tuple[str, int]:
        found = real(path)
        if path.name == app.name and pending:
            flip_last_byte(pending.pop())  # changed between the hash and the stat
        return found

    monkeypatch.setattr(cache, "digest", digest_then_changed)
    tracker.invalidate(firmware.id)
    assert tracker.check(firmware.id).state is ResolveState.OK  # hashed before the change
    clock.advance(10)
    assert tracker.check(firmware.id).state is ResolveState.NEEDS_CONFIRMATION


# ---- what the workspace shows follows the stored firmware ----------------------------------


def test_a_rename_reaches_the_status_and_the_flash_check(
    context: AppContext, tmp_path: Path
) -> None:
    rig = _rig(context, tmp_path)
    shown = digest(rig.tracker.check(rig.firmware_id).firmware)

    rig.library.rename_firmware(rig.firmware_id, "renamed")

    assert rig.tracker.check(rig.firmware_id).firmware.name == "renamed"
    # the flash job is the same, so a digest shown before the rename still starts it
    assert rig.tracker.verify_for_flash(rig.firmware_id, shown).name == "renamed"


def test_a_move_reaches_the_status(context: AppContext, tmp_path: Path) -> None:
    rig = _rig(context, tmp_path)
    project = rig.library.create_project("P")
    assert rig.tracker.check(rig.firmware_id).firmware.project_id is None

    rig.library.move_firmware(rig.firmware_id, project.id, "G")

    shown = rig.tracker.check(rig.firmware_id).firmware
    assert (shown.project_id, shown.device) == (project.id, "G")


def test_group_changes_reach_the_status(context: AppContext, tmp_path: Path) -> None:
    rig = _rig(context, tmp_path)
    project = rig.library.create_project("P")
    rig.library.move_firmware(rig.firmware_id, project.id, "G")
    assert rig.tracker.check(rig.firmware_id).firmware.device == "G"

    rig.library.rename_group(project.id, "G", "H")
    assert rig.tracker.check(rig.firmware_id).firmware.device == "H"

    rig.library.remove_group(project.id, "H")
    assert rig.tracker.check(rig.firmware_id).firmware.device == ""


def test_deleting_the_project_reaches_the_status(context: AppContext, tmp_path: Path) -> None:
    rig = _rig(context, tmp_path)
    project = rig.library.create_project("P")
    rig.library.move_firmware(rig.firmware_id, project.id)
    assert rig.tracker.check(rig.firmware_id).firmware.project_id == project.id

    rig.library.delete_project(project.id)

    assert rig.tracker.check(rig.firmware_id).firmware.project_id is None


def test_a_rename_of_a_fixed_firmware_reaches_the_status(
    context: AppContext, tmp_path: Path
) -> None:
    tracker = Tracker(context, clock=Clock())
    library = Library(context, tracker)
    firmware = fixed_firmware(library, copy_files(build_files("esp32s3_hello"), tmp_path / "f"))
    assert tracker.check(firmware.id).firmware.name == firmware.name

    library.rename_firmware(firmware.id, "renamed")

    assert tracker.check(firmware.id).firmware.name == "renamed"


# --- when the firmware's files were last updated ------------------------------------------


def _set_mtime(path: Path, moment: datetime.datetime) -> None:
    os.utime(path, (moment.timestamp(), moment.timestamp()))


def test_files_updated_is_the_newest_entry_file(context: AppContext, tmp_path: Path) -> None:
    rig = _rig(context, tmp_path)
    old = rig.clock.now - datetime.timedelta(hours=2)
    for file in rig.build.rglob("*.bin"):
        _set_mtime(file, old)
    newest = rig.clock.now - datetime.timedelta(hours=1)
    _set_mtime(rig.app, newest)

    assert rig.tracker.check(rig.firmware_id).files_updated == newest


def test_files_updated_ignores_inputs_that_are_no_entries(
    context: AppContext, tmp_path: Path
) -> None:
    rig = _rig(context, tmp_path)
    old = rig.clock.now - datetime.timedelta(hours=2)
    for file in rig.build.rglob("*.bin"):
        _set_mtime(file, old)
    before = rig.tracker.check(rig.firmware_id).files_updated

    _set_mtime(rig.build / "flasher_args.json", rig.clock.now - datetime.timedelta(hours=1))
    rig.tracker.invalidate(rig.firmware_id)

    assert before == old
    assert rig.tracker.check(rig.firmware_id).files_updated == old


def test_files_updated_is_none_without_outside_files(context: AppContext, tmp_path: Path) -> None:
    rig = _rig(context, tmp_path)
    archived = Archiver(context, rig.tracker).archive_version(rig.firmware_id)
    empty = rig.library.create_firmware("empty")

    assert rig.tracker.check(archived.id).files_updated is None
    assert rig.tracker.check(empty.id).files_updated is None


def test_a_tracker_that_does_not_persist_leaves_the_firmware_file(
    context: AppContext, tmp_path: Path
) -> None:
    rig = _rig(context, tmp_path)
    first = rig.tracker.check(rig.firmware_id)
    toml = context.paths.firmwares / f"{rig.firmware_id}.toml"
    before = toml.read_bytes()
    cli = Tracker(context, cache=FileCache(), clock=rig.clock, persist=False)

    flip_last_byte(rig.app)
    rig.clock.advance(10)
    status = cli.check(rig.firmware_id)

    assert status.state is ResolveState.UPDATED
    assert status.digest != first.digest
    assert toml.read_bytes() == before  # accepted in this process only
    flashed = cli.verify_for_flash(rig.firmware_id, None)
    assert digest(flashed) == status.digest  # the new build is what gets flashed
    with pytest.raises(RuntimeError):
        cli.confirm(rig.firmware_id)
    with pytest.raises(RuntimeError):
        cli.set_build_dir(rig.firmware_id, rig.build)
    assert toml.read_bytes() == before
    # the GUI's own tracker still accepts and saves the same build, as without the CLI
    assert rig.tracker.check(rig.firmware_id).state is ResolveState.UPDATED
    assert toml.read_bytes() != before
