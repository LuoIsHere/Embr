"""Build versions of tracking firmware: back up the current build, delete versions,
reclaim the archive files only versions used, and turn a version back into a firmware
object (to flash or merge it) or into a new archived firmware.

A backup runs in three steps so that copying large images can leave the GUI thread:
prepare() and commit() run on the thread that owns the database, copy() only touches
files and may run anywhere. Every prepare() that returns Prepared must be followed by
commit() or abandon(). backup() runs all three in a row (no GUI thread to keep free).
A firmware has at most one backup in progress.

ELF: with the firmware's keep_elf on, the app ELF of the build is stored too and kept as
an entry of kind ELF_KIND after the flash entries. It is not part of the digest, so a build
that differs only in its ELF is no new version; it is never flashed, merged or saved as a
firmware entry. A missing or unreadable ELF is skipped and the version made without it.

Automatic clean-up: after every version created, prune() keeps the latest keep_auto
automatic and CLI versions of the firmware that are not exempt (pinned, renamed, with a
note, or flashed) and deletes the older ones; exempt and manual versions never count
and are never deleted by it.

Files: a version's files are stored with Archive.store()/register(), without a name record.
Deleting versions removes exactly the files that only they used: files still referred to by
a firmware entry or another version stay, and no other unreferenced file is touched (that
is Clean archive's job). Files of a backup in progress count as referred to (see
in_progress()): its copy may reuse a stored file before commit() records it.
"""

import datetime
import hashlib
import shutil
from collections.abc import Callable, Iterable
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

from embr.app.archiving import firmware_references
from embr.app.chips import Mcu, firmware_mcus, image_chip
from embr.app.context import AppContext
from embr.app.flashplan import PlanError
from embr.app.operations import firmware_in_jobs
from embr.app.tracking import STATE_TEXT, BuildChangedError, Tracker, TrackStatus
from embr.core import vcs
from embr.core.firmware.files import (
    archive_ref,
    archived_sha,
    entry_file,
    is_blank,
    local_file,
    path_key,
)
from embr.core.firmware.image_header import read_image_header
from embr.core.firmware.import_idf import IdfBuildError, read_build
from embr.core.firmware.import_pio import EnvRef, Framework, arduino_version, framework_of
from embr.core.firmware.kinds import EntryKind
from embr.core.firmware.model import AddressSource, Entry, Firmware, FlashParams, Source
from embr.core.firmware.store import default_name_archived
from embr.core.firmware.tracking import digest
from embr.core.storage.database import write_transaction
from embr.core.storage.ids import new_id
from embr.core.storage.names import check_name, clean_name
from embr.core.vcs import GitState
from embr.core.versions import (
    ELF_KIND,
    KEEP_AUTO_KEY,
    KEEP_AUTO_MAX,
    KEEP_AUTO_MIN,
    VERSIONS_SECTION,
    Origin,
    Version,
    VersionDraft,
    VersionEntry,
    VersionParams,
    elf_entry,
    flash_entries,
    is_renamed,
    keep_auto,
)
from embr.i18n import LIST_SEPARATOR, N_


class VersionBusyError(PlanError):
    """A backup of the same firmware is already in progress."""


ABANDONED = N_("A file this backup reuses was removed by another Embr process. Back up again.")


class BackupAbandonedError(RuntimeError):
    """commit() found a copied file missing from the archive: another Embr process deleted
    it (deleting versions, a firmware, or Clean archive) after copy() reused it. Nothing
    was written; backing up again stores it again."""

    def __init__(self) -> None:
        super().__init__(ABANDONED)


@dataclass(frozen=True)
class Prepared:
    """What prepare() captured on the database thread for copy() and commit()."""

    firmware: Firmware
    """Deep copy of the resolved firmware the backup is made of."""
    digest: str
    """digest(firmware, erase_all=False)."""
    status: TrackStatus
    sources: tuple[Path | None, ...]
    """File of each entry of `firmware`, in order; None for a blank entry."""
    project_dir: Path | None
    """Folder whose git state is recorded; None when unknown."""
    use_app_version: bool
    project: str | None
    """PlatformIO: the project folder and env (see _pio_project); None for ESP-IDF, whose
    project name copy() reads from the app image."""
    arduino_package: Path | None
    """Framework package of a PlatformIO Arduino build, else None."""
    elf: Path | None = None
    """The app ELF to keep (keep_elf on and its path known), else None."""


@dataclass(frozen=True)
class Copied:
    """What copy() stored and read; no database row is written yet."""

    files: tuple[tuple[str, int], ...]
    """(sha256, size) of each entry, in the order of Prepared.firmware.entries."""
    app_version: str | None
    idf_version: str | None
    """From the app image."""
    project_name: str | None
    """From the app image."""
    arduino_version: str | None
    git: GitState | None
    elf: tuple[str, int] | None = None
    """(sha256, size) of the stored app ELF; None when not kept or not readable."""


class BuildVersions:
    def __init__(
        self,
        context: AppContext,
        tracker: Tracker,
        clock: Callable[[], datetime.datetime] = datetime.datetime.now,
    ) -> None:
        self._ctx = context
        self._tracker = tracker
        self._clock = clock
        self._running: dict[str, Prepared] = {}

    # ---- backing up ---------------------------------------------------------------------

    def prepare(self, firmware_id: str) -> Prepared | Version:
        """Check the firmware and capture its current build. Returns the latest version
        when its content (digest without the erase option) is the same: nothing to back
        up. PlanError when the firmware does not follow a build or its state is not OK or
        UPDATED; VersionBusyError while a backup of it is in progress; KeyError for an
        unknown firmware."""
        status = self._tracker.check(firmware_id)
        firmware = deepcopy(status.firmware)
        if not firmware.source.tracking:
            raise PlanError(N_(f"{firmware.name} does not follow a build; it has no versions."))
        if not status.state.flashable:
            reasons = status.problems or tuple(c.message for c in status.changes[:3])
            why = STATE_TEXT[status.state]
            details = LIST_SEPARATOR.join(reasons)
            raise PlanError(N_(f"{firmware.name}: {why}. {details}"))
        content = digest(firmware, erase_all=False)
        latest = self._ctx.versions.latest(firmware_id)
        if latest is not None and latest.digest == content:
            return latest
        if firmware_id in self._running:
            raise VersionBusyError(N_(f"{firmware.name}: a backup is already in progress."))
        archive_dir = self._ctx.paths.archive
        prepared = Prepared(
            firmware=firmware,
            digest=content,
            status=status,
            sources=tuple(
                None if is_blank(e) else entry_file(e, archive_dir) for e in firmware.entries
            ),
            project_dir=self._project_dir(firmware),
            use_app_version=self._uses_app_version(firmware),
            project=_pio_project(firmware),
            arduino_package=(
                None
                if self._uses_app_version(firmware)
                else self._tracker.framework_package(firmware_id)
            ),
            elf=self._elf(firmware) if self._ctx.firmware.get(firmware_id).keep_elf else None,
        )
        self._running[firmware_id] = prepared
        return prepared

    def copy(self, prepared: Prepared) -> Copied:
        """Store every entry's file in the archive (a blank entry as its 0xFF bytes), read
        the app version and query git. No database access; may run on any thread.
        BuildChangedError when a file no longer has the content prepare() saw (the build
        is running again) or cannot be read."""
        files: list[tuple[str, int]] = []
        header = None
        for entry, source in zip(prepared.firmware.entries, prepared.sources, strict=True):
            try:
                data = b"\xff" * entry.size if source is None else source.read_bytes()
            except OSError:  # gone or unreadable: the build output is being rewritten
                data = None
            # compared before storing, so a newer build leaves no unindexed file behind
            if data is None or hashlib.sha256(data).hexdigest() != entry.sha256:
                raise BuildChangedError(
                    N_(
                        f"{entry.name} changed while it was being backed up; "
                        "try again when the build has finished."
                    ),
                    prepared.status,
                    building=True,
                )
            files.append(self._ctx.archive.store(data))
            if header is None and entry.kind == EntryKind.APP and entry.enabled:
                header = read_image_header(data)
        git = vcs.read_state(prepared.project_dir) if prepared.project_dir is not None else None
        elf = None
        if prepared.elf is not None:
            try:
                elf = self._ctx.archive.store(prepared.elf.read_bytes())
            except OSError:  # missing or unreadable: the version is made without it
                elf = None
        package = prepared.arduino_package
        return Copied(
            tuple(files),
            app_version=header.app_version if header is not None else None,
            idf_version=header.idf_ver if header is not None else None,
            project_name=header.project_name if header is not None else None,
            arduino_version=arduino_version(package) if package is not None else None,
            git=git,
            elf=elf,
        )

    def commit(
        self, prepared: Prepared, copied: Copied, *, origin: Origin, note: str = ""
    ) -> Version:
        """Index the stored files and write the version, in one transaction; the backup is
        no longer in progress afterwards, whatever happens. KeyError when the firmware was
        deleted while the files were copied, here or by another process (nothing is
        written). The transaction takes the write lock first; when the latest version has
        the same content by then (backed up by another process meanwhile) it is returned
        and nothing is written. Otherwise it
        checks that every copied file is still in the archive
        with its size: another process deletes unreferenced files under the same lock
        (core.archive.Archive.delete), so either it removed one before (this backup raises
        BackupAbandonedError, nothing written) or it sees this version's references."""
        firmware = prepared.firmware
        try:
            if self._running.get(firmware.id) is not prepared:
                raise KeyError(firmware.id)
            draft = VersionDraft(
                firmware_id=firmware.id,
                created_at=self._clock().isoformat(timespec="seconds"),
                origin=origin,
                digest=prepared.digest,
                params=VersionParams(
                    flash_mode=firmware.flash.mode,
                    flash_freq=firmware.flash.freq,
                    flash_size=firmware.flash.size,
                    before=firmware.before,
                    after=firmware.after,
                    stub=firmware.stub,
                    idf_version=prepared.status.idf_version or copied.idf_version,
                    use_app_version=prepared.use_app_version,
                    project=prepared.project or copied.project_name,
                    arduino_version=copied.arduino_version,
                ),
                entries=tuple(
                    _version_entry(e, sha, size)
                    for e, (sha, size) in zip(firmware.entries, copied.files, strict=True)
                )
                + _elf_entry(prepared.elf, copied.elf),
                chip=firmware.chip,
                app_version=copied.app_version,
                git_commit=copied.git.commit if copied.git is not None else None,
                git_describe=copied.git.describe if copied.git is not None else None,
                git_dirty=copied.git.dirty if copied.git is not None else None,
                build_path=firmware.build_ref.path if firmware.build_ref is not None else "",
                note=note.strip(),  # as VersionStore.set_note
            )
            files = dict(copied.files)
            if copied.elf is not None:
                files.setdefault(*copied.elf)
            with write_transaction(self._ctx.database):
                # deleting a firmware removes its file before its versions, which waits for
                # this lock: a file still there now means its versions are deleted after
                # this one is written, never before
                if not self._ctx.firmware.exists(firmware.id):
                    raise KeyError(firmware.id)
                # prepare() compared without the lock: another process (a build hook's
                # snapshot beside the window's automatic backup) may have backed up the
                # same content since; one version per content
                latest = self._ctx.versions.latest(firmware.id)
                if latest is not None and latest.digest == prepared.digest:
                    return latest
                if not all(self._stored(sha, size) for sha, size in files.items()):
                    raise BackupAbandonedError()
                for sha, size in files.items():
                    self._ctx.archive.register(sha, size)
                return self._ctx.versions.insert(draft)
        finally:
            self.abandon(prepared)

    def _stored(self, sha256: str, size: int) -> bool:
        try:
            return self._ctx.archive.path(sha256).stat().st_size == size
        except OSError:
            return False

    def in_progress(self) -> set[str]:
        """sha256 of every file the backups in progress use, from prepare() on, so deleting
        versions or cleaning the archive keeps a stored file such a backup reuses until
        commit() refers to it."""
        return {e.sha256 for p in self._running.values() for e in p.firmware.entries}

    def abandon(self, prepared: Prepared) -> None:
        """The backup failed or is not wanted; files already stored stay in the archive
        folder and are reused by the next backup of the same content (Clean archive lists
        them after core.archive.STRAY_AGE)."""
        if self._running.get(prepared.firmware.id) is prepared:
            del self._running[prepared.firmware.id]

    def backup(self, firmware_id: str, *, origin: Origin, note: str = "") -> Version:
        """prepare(), copy() and commit() in a row on the calling thread. Returns the
        latest version unchanged when the content is the same; errors as in those steps."""
        prepared = self.prepare(firmware_id)
        if isinstance(prepared, Version):
            return prepared
        try:
            copied = self.copy(prepared)
        except BaseException:
            self.abandon(prepared)
            raise
        return self.commit(prepared, copied, origin=origin, note=note)

    def wants_auto(self, status: TrackStatus) -> bool:
        """The checked build should be backed up automatically: a tracking firmware with
        auto_snapshot on, not read-only, a flashable state, no backup of it in progress,
        and content (digest without the erase option) different from the latest version.
        Whether a job holds the firmware is the caller's to judge."""
        firmware_id = status.firmware_id
        try:
            stored = self._ctx.firmware.get(firmware_id)
        except KeyError:
            return False
        if not stored.source.tracking or not stored.auto_snapshot or stored.read_only:
            return False
        if not status.state.flashable or firmware_id in self._running:
            return False
        latest = self._ctx.versions.latest(firmware_id)
        return latest is None or latest.digest != digest(status.firmware, erase_all=False)

    def busy(self, firmware_id: str) -> bool:
        """A backup of the firmware is in progress."""
        return firmware_id in self._running

    # ---- deleting -----------------------------------------------------------------------

    def delete(self, version_ids: Iterable[str]) -> None:
        """Delete the versions (unknown ids are ignored) and the archive files only they
        used."""
        with self._ctx.database:
            used = self._ctx.versions.delete(version_ids)
        self._reclaim(used)

    def prune(self, firmware_id: str) -> list[Version]:
        """The automatic clean-up, run after a version of the firmware was created: of its
        automatic and CLI versions that are not pinned, renamed, noted or flashed, all but
        the latest keep_auto (settings.ini [versions]) are deleted as delete() deletes.
        Nothing is deleted while an Embr process (the window or a command line) flashes the
        firmware: the version it flashes has no record yet and could be the one removed.
        Returns the deleted versions, newest first."""
        if firmware_id in firmware_in_jobs(self._ctx.paths):
            return []
        store = self._ctx.versions
        flashed = store.flash_counts(firmware_id)
        removable = [
            v
            for v in store.for_firmware(firmware_id)  # newest first
            if v.origin in (Origin.AUTO, Origin.CLI)
            and not v.pinned
            and not v.note
            and not is_renamed(v)
            and v.id not in flashed
        ]
        older = removable[keep_auto(self._ctx.settings) :]
        if older:
            self.delete(v.id for v in older)
        return older

    def keep_auto(self) -> int:
        """How many automatic and CLI versions prune() keeps (core.versions.keep_auto)."""
        return keep_auto(self._ctx.settings)

    def set_keep_auto(self, count: int) -> None:
        """Store the number prune() keeps, moved into KEEP_AUTO_MIN..KEEP_AUTO_MAX, in
        settings.ini. Existing versions are left until the next version is created."""
        value = min(max(count, KEEP_AUTO_MIN), KEEP_AUTO_MAX)
        self._ctx.settings.set(VERSIONS_SECTION, KEEP_AUTO_KEY, str(value))
        self._ctx.settings.save()

    def clean_candidates(
        self, firmware_id: str, *, keep_latest: int | None = None, before: str | None = None
    ) -> tuple[list[Version], list[Version]]:
        """What Clean versions... would delete, whatever made the versions: all but the
        latest `keep_latest` versions, or those created before the date `before`
        ("YYYY-MM-DD"); exactly one of the two. Returns (versions to delete, pinned versions
        the filter matches but that are kept), both newest first."""
        if (keep_latest is None) == (before is None):
            raise ValueError("give keep_latest or before")
        versions = self._ctx.versions.for_firmware(firmware_id)  # newest first
        if keep_latest is not None:
            matched = versions[max(keep_latest, 0) :]
        else:
            matched = [v for v in versions if v.created_at[:10] < (before or "")]
        return [v for v in matched if not v.pinned], [v for v in matched if v.pinned]

    def forget_firmware(self, firmware_id: str) -> None:
        """The firmware was deleted: drop all its versions and its number counter, and the
        archive files only they used. A backup in progress for it writes nothing."""
        self._running.pop(firmware_id, None)
        with self._ctx.database:
            used = self._ctx.versions.delete_firmware(firmware_id)
        self._reclaim(used)

    def exclusive_size(self, firmware_id: str) -> int:
        """Bytes deleting all versions of the firmware would free: the files its versions
        use that no firmware entry and no version of another firmware refers to."""
        sizes = {
            e.sha256: e.size
            for v in self._ctx.versions.for_firmware(firmware_id)
            for e in v.entries
        }
        kept = firmware_references(self._ctx) | self._ctx.versions.referenced(besides=firmware_id)
        return sum(size for sha, size in sizes.items() if sha not in kept)

    def freed_by_deleting(self, firmware_ids: Iterable[str]) -> int:
        """Bytes deleting all of these firmware would free: the files their versions use
        that no other firmware's entry or version refers to (forget_firmware() for each)."""
        gone = set(firmware_ids)
        sizes = {
            e.sha256: e.size
            for firmware_id in gone
            for v in self._ctx.versions.for_firmware(firmware_id)
            for e in v.entries
        }
        others = [f for f in self._ctx.firmware.all() if f.id not in gone]
        kept = {sha for f in others for e in f.entries if (sha := archived_sha(e)) is not None}
        kept |= {
            e.sha256
            for f in others
            for v in self._ctx.versions.for_firmware(f.id)
            for e in v.entries
        }
        return sum(size for sha, size in sizes.items() if sha not in kept)

    def freed_by(self, version_ids: Iterable[str]) -> int:
        """Bytes delete(version_ids) would free: the files of those versions that no
        firmware entry and no other version refers to."""
        wanted = set(version_ids)
        chosen = [v for i in wanted if (v := self._ctx.versions.get(i)) is not None]
        sizes = {e.sha256: e.size for v in chosen for e in v.entries}
        kept = firmware_references(self._ctx)
        for firmware_id in {v.firmware_id for v in chosen}:
            kept |= self._ctx.versions.referenced(besides=firmware_id)
            kept |= {
                e.sha256
                for v in self._ctx.versions.for_firmware(firmware_id)
                if v.id not in wanted
                for e in v.entries
            }
        return sum(size for sha, size in sizes.items() if sha not in kept)

    def _reclaim(self, used: set[str]) -> None:
        def kept() -> set[str]:  # worked out inside the archive's write transaction
            return (
                firmware_references(self._ctx)
                | self._ctx.versions.referenced()
                | self.in_progress()
            )

        self._ctx.archive.delete(used, keep=kept)

    # ---- using a version ------------------------------------------------------------------

    def targets(self, version: Version) -> tuple[str, ...]:
        """What the version is built for, as the UI shows it ("ESP32-S3", "ESP32-P4 v3"):
        the chips and revision lines of its images (headers cached by content hash), or the
        version's chip; () when neither is known."""
        probe = Firmware("", "", None, "", Source.ARCHIVED, entries=self._entries(version))
        found = tuple(m.label for m in firmware_mcus(self._ctx, probe))
        if not found and version.chip:  # no entry to carry it
            return (Mcu(version.chip).label,)
        return found

    def as_firmware(self, version: Version) -> Firmware:
        """A firmware object of the version for flashing and merging, never saved
        (read_only). Id, name, project and group are the source firmware's, so the job lock
        and the record point at it; erase_all is the source's current setting (a flash
        option, not part of the version). Chip, flash settings, reset modes and stub come
        from the version, so digest(..., erase_all=False) equals version.digest. Entries
        refer to the archived files; an entry whose file names no chip gets the version's
        chip, as an archived copy of the build does. KeyError when the source is gone."""
        source = self._ctx.firmware.get(version.firmware_id)
        params = version.params
        return Firmware(
            id=source.id,
            name=source.name,
            project_id=source.project_id,
            device=source.device,
            source=Source.ARCHIVED,
            chip=version.chip,
            flash=FlashParams(params.flash_mode, params.flash_freq, params.flash_size),
            before=params.before,
            after=params.after,
            erase_all=source.erase_all,
            stub=params.stub,
            entries=self._entries(version),
            read_only=True,
        )

    def save_as_firmware(self, version_id: str, name: str = "") -> Firmware:
        """New ARCHIVED firmware with the version's entries, in the source's project and
        group: the same archive files (no file is copied, no name record written), chip,
        flash settings and reset modes of the version, erase_all and tags of the source,
        archived_from naming the source, the version number and the build folder. Default
        name: store.default_name_archived() with today's date; made unique. KeyError for
        an unknown version."""
        version = self._ctx.versions.get(version_id)
        if version is None:
            raise KeyError(version_id)
        shown = self.as_firmware(version)
        source = self._ctx.firmware.get(version.firmware_id)
        created = self._ctx.firmware.create(
            check_name(name.strip())
            or clean_name(default_name_archived(source.name, self._clock().date())),
            source=Source.ARCHIVED,
            project_id=source.project_id,
            device=source.device,
            before=shown.before,
            after=shown.after,
            erase_all=source.erase_all,
        )
        created.flash = shown.flash
        created.tags = list(source.tags)
        origin = f"{source.name} version #{version.seq}, archived {version.created_at}"
        if version.build_path:
            origin += f", from {version.build_path}"
        created.archived_from = origin
        created.entries = shown.entries
        self._ctx.firmware.save(created)
        return created

    def save_elf(self, version: Version, destination: Path) -> None:
        """Copy the app ELF kept with the version to `destination`. LookupError when the
        version keeps none; OSError when the archive file is missing or the copy fails."""
        kept = elf_entry(version)
        if kept is None:
            raise LookupError(f"version #{version.seq} keeps no ELF file")
        shutil.copyfile(self._ctx.archive.path(kept.sha256), destination)

    def _entries(self, version: Version) -> list[Entry]:
        entries = [
            Entry(
                id=new_id(),
                name=e.name,
                file=archive_ref(e.sha256),
                sha256=e.sha256,
                size=e.size,
                kind=EntryKind(e.kind),
                address=e.address,
                auto_address=e.address,
                address_source=AddressSource.AUTO,
                enabled=e.enabled,
                note=e.note,
            )
            for e in flash_entries(version)
        ]
        if version.chip:
            probe = Firmware("", "", None, "", Source.ARCHIVED, entries=entries)
            mcus = firmware_mcus(self._ctx, probe)  # the image chips: none chosen by hand yet
            line = mcus[0].line if len(mcus) == 1 else ""
            for entry in entries:
                if image_chip(self._ctx, entry) is None:
                    entry.chip = version.chip
                    entry.chip_line = line
        return entries

    # ---- build facts --------------------------------------------------------------------

    @staticmethod
    def _project_dir(firmware: Firmware) -> Path | None:
        """ESP-IDF: project_description.json's project_path; PlatformIO: the project root."""
        ref = firmware.build_ref
        if ref is None:
            return None
        if firmware.source == Source.PIO_BUILD:
            return Path(ref.path)
        try:
            return read_build(Path(ref.path)).project_path
        except IdfBuildError:
            return None

    @staticmethod
    def _elf(firmware: Firmware) -> Path | None:
        """The app ELF of the build: ESP-IDF from project_description.json (the link whose
        image is the app's file), PlatformIO the ".elf" next to the app's file with the
        same stem. None when there is no enabled app entry or no link names it; whether
        the file exists is left to copy()."""
        app = next((e for e in firmware.entries if e.kind == EntryKind.APP and e.enabled), None)
        image = local_file(app) if app is not None else None
        if image is None:
            return None
        if firmware.source == Source.PIO_BUILD:
            return image.with_suffix(".elf")
        ref = firmware.build_ref
        if firmware.source != Source.IDF_BUILD or ref is None:
            return None
        try:
            links = read_build(Path(ref.path)).links
        except IdfBuildError:
            return None
        key = path_key(image)
        return next((link.elf for link in links if path_key(link.image) == key), None)

    def _uses_app_version(self, firmware: Firmware) -> bool:
        """False for a PlatformIO Arduino build: its app descriptor carries the Arduino
        core's version. The framework is decided as the resolve decides it (framework_of:
        the env's configured framework, else whether the build has flasher_args.json)."""
        ref = firmware.build_ref
        if firmware.source != Source.PIO_BUILD or ref is None or not ref.env:
            return True
        env = EnvRef(Path(ref.path), ref.env)
        return framework_of(env.build_dir, self._tracker.pio.env(env)) != Framework.ARDUINO


def _pio_project(firmware: Firmware) -> str | None:
    ref = firmware.build_ref
    if firmware.source != Source.PIO_BUILD or ref is None or not ref.env:
        return None
    return f"{Path(ref.path).name} · {ref.env}"


def _elf_entry(path: Path | None, stored: tuple[str, int] | None) -> tuple[VersionEntry, ...]:
    if path is None or stored is None:
        return ()
    sha256, size = stored
    return (VersionEntry(path.name, ELF_KIND, None, sha256, size, enabled=False),)


def _version_entry(entry: Entry, sha256: str, size: int) -> VersionEntry:
    return VersionEntry(
        name=entry.name,
        kind=entry.kind.value,
        address=entry.address,
        sha256=sha256,
        size=size,
        enabled=entry.enabled,
        note=entry.note,
    )
