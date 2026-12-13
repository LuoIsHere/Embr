"""Archive use cases: archive a version of a firmware,
archive a single entry, clean unreferenced archive files.
"""

import dataclasses
import datetime
from collections.abc import Callable
from pathlib import Path

from embr.app.chips import firmware_mcus, image_chip
from embr.app.context import AppContext
from embr.app.flashplan import PlanError
from embr.app.tracking import Tracker
from embr.core.archive import ArchiveFile
from embr.core.firmware.files import FileState, archive_ref, archived_sha, entry_state, local_file
from embr.core.firmware.model import Entry, Firmware, Source
from embr.core.firmware.store import default_name_archived
from embr.core.storage.ids import new_id
from embr.core.storage.names import check_name, clean_name


@dataclasses.dataclass(frozen=True)
class ArchiveUsage:
    file: ArchiveFile
    firmware_ids: tuple[str, ...]
    """Ids of the firmware whose entries refer to the file, ordered by firmware name;
    empty when nothing refers to it (Clean archive deletes exactly those)."""


@dataclasses.dataclass(frozen=True)
class Cleaned:
    deleted: int
    in_use: int
    """Files that could not be removed; they stay in the archive and its index."""


def firmware_references(context: AppContext) -> set[str]:
    """sha256 of every archive file a firmware entry refers to (versions not included)."""
    return {
        sha
        for f in context.firmware.all()
        for e in f.entries
        if (sha := archived_sha(e)) is not None
    }


class Archiver:
    def __init__(
        self,
        context: AppContext,
        tracker: Tracker,
        clock: Callable[[], datetime.datetime] = datetime.datetime.now,
        pending: Callable[[], set[str]] = set,
    ) -> None:
        """`pending`: sha256 of the files backups in progress use
        (versions.BuildVersions.in_progress); they count as referenced."""
        self._ctx = context
        self._tracker = tracker
        self._clock = clock
        self._pending = pending

    def preview(self, firmware_id: str) -> list[Entry]:
        """Entries an archived version would contain (the current resolution for tracking
        firmware: derived entries with overrides; enabled or not).
        PlanError when the firmware is not flashable (missing, incomplete, target switched,
        needs confirmation, a file changed)."""
        status = self._tracker.check(firmware_id)
        if not status.state.flashable:
            reasons = status.problems or tuple(c.message for c in status.changes[:3])
            raise PlanError(f"{status.firmware.name} cannot be archived now: " + "; ".join(reasons))
        return [dataclasses.replace(e) for e in status.firmware.entries]

    def archive_version(self, firmware_id: str, *, name: str = "", notes: str = "") -> Firmware:
        """New ARCHIVED firmware in the source's project and group: every "path:" entry
        copied into the archive and referenced as "archive:<sha256>" (blank entries stay
        blank), addresses, enabled states and notes kept, chip, flash, reset and erase_all
        copied, archived_from describing the source (name, time, build directory). Default
        name: store.default_name_archived(); made unique. The source firmware is unchanged.
        PlanError as in preview()."""
        entries = self.preview(firmware_id)
        resolved = self._tracker.check(firmware_id).firmware
        now = self._clock()
        archived = [self._archived_copy(e, resolved.name) for e in entries]
        created = self._ctx.firmware.create(
            check_name(name.strip())
            or clean_name(default_name_archived(resolved.name, now.date())),
            source=Source.ARCHIVED,
            project_id=resolved.project_id,
            device=resolved.device,
            before=resolved.before,
            after=resolved.after,
            erase_all=resolved.erase_all,
        )
        created.flash = dataclasses.replace(resolved.flash)
        created.tags = list(resolved.tags)
        created.notes = notes
        origin = f"{resolved.name}, archived {now.isoformat(timespec='seconds')}"
        if resolved.build_ref is not None:
            origin += f", from {resolved.build_ref.path}"
        created.archived_from = origin
        mcus = firmware_mcus(self._ctx, resolved)
        line = mcus[0].line if len(mcus) == 1 else ""
        for entry in archived:  # a tracking firmware's chip stays with files that name none
            if entry.chip is None and image_chip(self._ctx, entry) is None:
                entry.chip = resolved.chip
                entry.chip_line = line
        created.entries = archived
        self._ctx.firmware.save(created)
        return created

    def archive_entry(self, firmware_id: str, entry_id: str) -> Entry:
        """Copy one "path:" entry of a fixed firmware into the archive and point the
        entry at it; the name stays, the note is kept. ValueError for derived entries and
        entries already archived; PlanError when its file is missing or changed."""
        firmware = self._ctx.firmware.get(firmware_id)
        stored = [] if firmware.source.tracking else firmware.entries
        entry = next((e for e in stored if e.id == entry_id), None)
        if entry is None:
            raise ValueError(f"{firmware.name}: this entry comes from the build output")
        source = local_file(entry)
        if source is None:
            raise ValueError(f"{entry.name} is not a file on disk")
        if entry_state(entry, self._ctx.paths.archive, self._ctx.files) != FileState.OK:
            raise PlanError(f"{entry.name}: file missing or changed since it was recorded")
        record = self._ctx.archive.add(
            source,
            original_name=entry.name,
            original_path=str(source),
            note=entry.note,
            source_firmware=firmware.name,
        )
        changed = f"{entry.name} changed while it was being archived"
        if record.sha256 != entry.sha256:  # changed between the check and the copy
            raise PlanError(changed)

        def point(latest: Firmware) -> Entry:  # the copy took a while: on the latest file
            found = next((e for e in latest.entries if e.id == entry_id), None)
            if found is None or found.sha256 != record.sha256:
                raise PlanError(changed)
            found.file = archive_ref(record.sha256)
            return found

        pointed = self._ctx.firmware.update(firmware_id, point)
        self._tracker.invalidate(firmware_id)
        return pointed

    def usage(self) -> list[ArchiveUsage]:
        """Every indexed archive file with the firmware referring to it, in the archive
        index order, then the strays (Archive.strays), which nothing refers to: what the
        Clean archive dialog shows before deleting anything. A file a build version uses
        counts as used by the firmware the version belongs to."""
        users: dict[str, list[Firmware]] = {}
        for firmware in self._ctx.firmware.all():
            shas = {sha for e in firmware.entries if (sha := archived_sha(e)) is not None}
            shas |= {
                e.sha256 for v in self._ctx.versions.for_firmware(firmware.id) for e in v.entries
            }
            for sha in shas:
                users.setdefault(sha, []).append(firmware)
        return [
            ArchiveUsage(
                f,
                tuple(fw.id for fw in sorted(users.get(f.sha256, []), key=lambda fw: fw.name)),
            )
            for f in self._ctx.archive.files()
        ] + [ArchiveUsage(f, ()) for f in self._ctx.archive.strays()]

    def unreferenced(self) -> list[ArchiveFile]:
        """Archive files no firmware and no build version refers to, the strays included
        (not those of a backup in progress here)."""
        referenced = self._referenced()
        strays = [f for f in self._ctx.archive.strays() if f.sha256 not in referenced]
        return self._ctx.archive.unreferenced(referenced) + strays

    def clean(self, sha256s: list[str]) -> Cleaned:
        """Delete the given archive files; hashes still referenced are skipped. A file that
        cannot be removed (in use) stays indexed, so the next Clean archive lists it again."""
        referenced: set[str] = set()

        def keep() -> set[str]:  # worked out inside the archive's write transaction
            referenced.update(self._referenced())
            return referenced

        in_use = self._ctx.archive.delete(sha256s, keep=keep)
        wanted = set(sha256s) - referenced
        return Cleaned(deleted=len(wanted) - len(in_use), in_use=len(in_use))

    def _referenced(self) -> set[str]:
        return firmware_references(self._ctx) | self._ctx.versions.referenced() | self._pending()

    def _archived_copy(self, entry: Entry, source_name: str) -> Entry:
        copy = dataclasses.replace(entry, id=new_id())
        if (source := local_file(entry)) is not None:
            path = str(source)
            record = self._ctx.archive.add(
                Path(path),
                original_name=entry.name,
                original_path=path,
                note=entry.note,
                source_firmware=source_name,
            )
            if record.sha256 != entry.sha256:
                raise PlanError(f"{entry.name} changed while it was being archived")
            copy.file = archive_ref(record.sha256)
        return copy
