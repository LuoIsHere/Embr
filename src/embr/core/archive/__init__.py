"""Content-addressed archive: data/archive/<sha256>.bin plus
an index in embr.sqlite (archive_files: one row per content; archive_names: one row per
time something was archived under a name). A file stored for a record that keeps its own
name (store() then register()) has no archive_names row. Files are copied, never moved; the
source is never modified. Nothing is deleted except by delete() ("Clean archive"), which
also takes the strays(): files stored by a backup that never registered them.
"""

import datetime
import hashlib
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from embr.core.storage.atomic import write_whole
from embr.core.storage.database import write_transaction
from embr.core.storage.ids import new_id

STRAY_AGE = datetime.timedelta(hours=1)
"""How long an unindexed archive file is left alone before strays() lists it. A backup
stores its files and registers them when it commits, seconds later; a backup of another
process copying now is not known here, so a newer file may still be registered."""

_HEX = frozenset("0123456789abcdef")


@dataclass(frozen=True)
class ArchiveFile:
    sha256: str
    size: int
    first_archived: str
    """ISO 8601 local time with seconds."""


@dataclass(frozen=True)
class ArchiveName:
    id: str
    sha256: str
    original_name: str
    original_path: str
    note: str
    archived_at: str
    source_firmware: str
    """Name of the firmware it was archived from ("" when unknown)."""


class Archive:
    def __init__(
        self,
        directory: Path,
        connection: sqlite3.Connection,
        clock: Callable[[], datetime.datetime] = datetime.datetime.now,
    ) -> None:
        self.directory = directory
        self._db = connection
        self._clock = clock

    def path(self, sha256: str) -> Path:
        """directory/<sha256>.bin (whether or not it exists)."""
        return self.directory / f"{sha256}.bin"

    def add(
        self,
        source: Path | bytes,
        *,
        original_name: str,
        original_path: str = "",
        note: str = "",
        source_firmware: str = "",
    ) -> ArchiveName:
        """Copy the content into the archive (written to a temporary name, then renamed, so
        a crash never leaves a partial <sha256>.bin) unless that content is already stored
        intact (a stored file whose content no longer matches its hash is replaced), and add
        a name record. Returns the name record; its sha256 is the hash of what was stored.
        Raises OSError when the source cannot be read."""
        sha, size = self.store(source)
        stamp = self._clock().isoformat(timespec="seconds")
        name = ArchiveName(
            id=new_id(),
            sha256=sha,
            original_name=original_name,
            original_path=original_path,
            note=note,
            archived_at=stamp,
            source_firmware=source_firmware,
        )
        with self._db:
            self._insert_file(sha, size, stamp)
            self._db.execute(
                "INSERT INTO archive_names (id, sha256, original_name, original_path, note,"
                " archived_at, source_firmware) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    name.id,
                    sha,
                    original_name,
                    original_path,
                    note,
                    stamp,
                    source_firmware,
                ),
            )
        return name

    def store(self, source: Path | bytes) -> tuple[str, int]:
        """Copy the content into the archive folder unless it is already stored intact, the
        same way as add(), and return its (sha256, size). Touches no database row, so it may
        run on a background thread; the file stays unindexed until register() is called.
        Raises OSError when the source cannot be read or the file cannot be written."""
        data = source if isinstance(source, bytes) else source.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        target = self.path(sha)
        if not _holds(target, sha):  # missing, or damaged since: written again
            write_whole(target, data)
        return sha, len(data)

    def register(self, sha256: str, size: int) -> None:
        """Index a file written by store(), without a name record (whoever stores it keeps
        the name). Does not commit: the caller wraps it in `with connection:` together with
        the rows that refer to the file, so either all of them are written or none. A file
        already indexed keeps its first_archived time."""
        self._insert_file(sha256, size, self._clock().isoformat(timespec="seconds"))

    def _insert_file(self, sha256: str, size: int, stamp: str) -> None:
        self._db.execute(
            "INSERT OR IGNORE INTO archive_files (sha256, size, first_archived) VALUES (?, ?, ?)",
            (sha256, size, stamp),
        )

    def has(self, sha256: str) -> bool:
        """The file exists in the archive folder."""
        return self.path(sha256).is_file()

    def files(self) -> list[ArchiveFile]:
        """Every indexed file, oldest first."""
        rows = self._db.execute(
            "SELECT sha256, size, first_archived FROM archive_files ORDER BY first_archived, rowid"
        )
        return [ArchiveFile(r[0], int(r[1]), r[2]) for r in rows]

    def names(self, sha256: str) -> list[ArchiveName]:
        """Name records of a content, oldest first."""
        rows = self._db.execute(
            "SELECT id, sha256, original_name, original_path, note, archived_at,"
            " source_firmware FROM archive_names WHERE sha256 = ? ORDER BY archived_at, rowid",
            (sha256,),
        )
        return [ArchiveName(*(str(v or "") for v in r)) for r in rows]

    def strays(self, age: datetime.timedelta = STRAY_AGE) -> list[ArchiveFile]:
        """Files in the archive folder that the index does not list and that were not
        written within `age`, oldest first: left by a backup that failed or was given up
        after storing them (a later backup of the same content reuses them). Their
        first_archived is the file's modification time. delete() removes them."""
        if not self.directory.is_dir():
            return []
        indexed = {str(r[0]) for r in self._db.execute("SELECT sha256 FROM archive_files")}
        limit = (self._clock() - age).timestamp()
        found: list[ArchiveFile] = []
        for path in self.directory.glob("*.bin"):
            sha = path.stem
            if len(sha) != 64 or not _HEX.issuperset(sha) or sha in indexed:
                continue
            try:
                info = path.stat()
            except OSError:  # removed meanwhile
                continue
            if info.st_mtime > limit:
                continue
            written = datetime.datetime.fromtimestamp(info.st_mtime)
            found.append(ArchiveFile(sha, info.st_size, written.isoformat(timespec="seconds")))
        return sorted(found, key=lambda f: (f.first_archived, f.sha256))

    def unreferenced(self, referenced: Iterable[str]) -> list[ArchiveFile]:
        """Indexed files whose sha256 is not in `referenced`."""
        keep = set(referenced)
        return [f for f in self.files() if f.sha256 not in keep]

    def delete(self, sha256s: Iterable[str], *, keep: Callable[[], set[str]] = set) -> list[str]:
        """Remove each file, then its index rows (file and names); a file already gone only
        loses its rows. A file that cannot be removed (in use by another program, no
        permission) keeps its rows, so it is listed again next time. Returns the hashes
        whose file could not be removed. Unknown hashes are ignored.
        `keep` gives the hashes still referred to; it is called, and the files removed, in
        one write transaction (storage.database.write_transaction), so another Embr
        process cannot start referring to a file between the check and its removal (a
        backup there checks its files in the same kind of transaction). Those hashes are
        skipped and not reported."""
        in_use: list[str] = []
        with write_transaction(self._db):
            kept = keep()
            for sha in sorted(set(sha256s) - kept):
                try:
                    self.path(sha).unlink(missing_ok=True)
                except OSError:
                    in_use.append(sha)
                    continue
                self._db.execute("DELETE FROM archive_names WHERE sha256 = ?", (sha,))
                self._db.execute("DELETE FROM archive_files WHERE sha256 = ?", (sha,))
        return in_use


def _holds(path: Path, sha256: str) -> bool:
    """`path` exists and its content hashes to `sha256`."""
    digest = hashlib.sha256()
    try:
        with path.open("rb") as f:
            while chunk := f.read(1 << 20):
                digest.update(chunk)
    except OSError:  # missing or unreadable: written again
        return False
    return digest.hexdigest() == sha256
