"""Everything a running Embr works on, opened from the portable data folder."""

import sqlite3
from dataclasses import dataclass, field

from embr.core.archive import Archive
from embr.core.firmware.filecache import FileCache
from embr.core.firmware.store import FirmwareStore
from embr.core.history import History
from embr.core.logs import LogBook
from embr.core.project import ProjectStore
from embr.core.storage.database import open_database
from embr.core.storage.documents import DocumentsLock
from embr.core.storage.paths import AppPaths
from embr.core.storage.settings import Settings
from embr.core.versions import VersionStore


@dataclass
class AppContext:
    paths: AppPaths
    projects: ProjectStore
    firmware: FirmwareStore
    database: sqlite3.Connection
    history: History
    logs: LogBook
    settings: Settings
    archive: Archive
    versions: VersionStore
    files: FileCache = field(default_factory=FileCache)
    """Hashes (and small contents) of entry and build files, shared by the tracker, the
    checklist and image headers; a file is read again only after its size or modification
    time changed."""

    def close(self) -> None:
        """Save the settings (unless opened read-only) and close the database (closed also
        when saving fails)."""
        try:
            if not self.settings.read_only:
                self.settings.save()
        finally:
            self.database.close()


def open_context(paths: AppPaths, *, cli: bool = False) -> AppContext:
    """Open the data under `paths` (storage.paths.prepare() has run): the database is
    migrated (storage.database.NewerSchemaError propagates), settings.ini is read.
    cli=True, for the command line running beside the GUI: the database is not migrated
    (storage.database.SchemaMismatchError when its version differs), settings.ini is
    read-only, and the daily log files are YYYY-MM-DD.cli.log, each segment appended whole
    (core.logs)."""
    database = open_database(paths.database, paths.backup, migrate=not cli)
    documents = DocumentsLock(paths.documents_lock)
    return AppContext(
        paths=paths,
        projects=ProjectStore(paths.projects, paths.backup, documents),
        firmware=FirmwareStore(paths.firmwares, paths.backup, documents),
        database=database,
        history=History(database),
        logs=LogBook(paths.logs, suffix="cli", lock=paths.logs_lock)
        if cli
        else LogBook(paths.logs),
        settings=Settings(paths.settings, paths.backup, read_only=cli),
        archive=Archive(paths.archive, database),
        versions=VersionStore(database),
    )
