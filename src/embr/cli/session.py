"""Opening the data folder for one command, beside a GUI that may be running: the folders
are made if missing, the command's temporary files go to its own locked temp/cli-<pid>/,
and the data is opened for the command line (storage.paths.cli_temp, open_context(cli=True):
no migration, settings.ini read-only, logs/YYYY-MM-DD.cli.log)."""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass

from embr.app.context import AppContext, open_context
from embr.app.library import Library
from embr.app.tracking import Tracker
from embr.app.versions import BuildVersions
from embr.cli.output import CliError, posix
from embr.core.storage import paths as storage_paths
from embr.core.storage.database import DamagedDatabaseError, SchemaMismatchError
from embr.core.storage.paths import AppPaths, cli_temp, is_writable, prepare


@dataclass(frozen=True)
class Data:
    """The data of one command: the tracker never writes firmware files (persist=False)."""

    context: AppContext
    tracker: Tracker
    library: Library
    versions: BuildVersions


def data_paths() -> AppPaths:
    """The Embr folder this command line belongs to (next to the executable when frozen)."""
    return AppPaths(storage_paths.default_root())


@contextmanager
def data(paths: AppPaths | None = None) -> Generator[Data]:
    """opened() with the tracker, library and build versions the commands use."""
    with opened(paths or data_paths()) as context:
        tracker = Tracker(context, persist=False)
        versions = BuildVersions(context, tracker)
        yield Data(context, tracker, Library(context, tracker, versions), versions)


@contextmanager
def opened(paths: AppPaths) -> Generator[AppContext]:
    """The data of `paths`, open for one command. CliError (version_mismatch) when the
    database has another version than this Embr: it is never migrated from here."""
    root = posix(paths.root)
    if not is_writable(paths.root):
        raise CliError("failed", f"The Embr folder is not writable: {root}")
    prepare(paths)
    with cli_temp(paths):
        try:
            context = open_context(paths, cli=True)
        except SchemaMismatchError as exc:
            raise _mismatch(root, exc.found, exc.expected) from exc
        except DamagedDatabaseError as exc:
            raise CliError(
                "failed",
                f"The records database cannot be read ({exc}). Open Embr (the window) from "
                f"{root} to repair it.",
            ) from exc
        try:
            yield context
        finally:
            context.close()


def _mismatch(root: str, found: int, expected: int) -> CliError:
    if found < expected:
        message = (
            f"The data in {root} has database version {found}; this embr-cli uses {expected}. "
            "Open Embr (the window) from this folder once to upgrade the data, then run the "
            "command again."
        )
    else:
        message = (
            f"The data in {root} was written by a newer Embr (database version {found}; "
            f"this embr-cli uses {expected}). Use the embr-cli of that Embr."
        )
    return CliError("version_mismatch", message, found=found, expected=expected)
