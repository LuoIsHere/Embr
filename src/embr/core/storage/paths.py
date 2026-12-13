"""Portable data layout: everything Embr writes lives next to Embr.exe."""

import contextlib
import datetime
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AppPaths:
    root: Path

    @property
    def data(self) -> Path:
        return self.root / "data"

    @property
    def projects(self) -> Path:
        return self.data / "projects"

    @property
    def firmwares(self) -> Path:
        return self.data / "firmwares"

    @property
    def archive(self) -> Path:
        return self.data / "archive"

    @property
    def backup(self) -> Path:
        return self.data / "backup"

    @property
    def database(self) -> Path:
        return self.data / "embr.sqlite"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def temp(self) -> Path:
        return self.root / "temp"

    @property
    def lock_file(self) -> Path:
        return self.temp / "embr.lock"

    @property
    def documents_lock(self) -> Path:
        """temp/documents.lock: held while a process writes project or firmware files."""
        return self.temp / "documents.lock"

    @property
    def logs_lock(self) -> Path:
        """temp/logs.lock: held while a command line appends a log segment to its daily
        file (see core.logs)."""
        return self.temp / "logs.lock"

    @property
    def ports(self) -> Path:
        """temp/ports: one lock file per serial port in use (see port_lock_path)."""
        return self.temp / "ports"

    @property
    def settings(self) -> Path:
        return self.root / "settings.ini"


DIR_LOCK = ".lock"
"""Name of the lock file a process keeps locked inside a temp/ folder it uses (for example
temp/cli-<pid>/), so clear_temp() leaves that folder alone."""

_UNSAFE = re.compile(r"[^a-z0-9._-]")


def port_lock_path(paths: AppPaths, device: str) -> Path:
    """temp/ports/port-<device>.lock: the device name lowercased, every character other
    than a-z, 0-9, ".", "_" and "-" replaced by "_" (COM7 -> port-com7.lock,
    rfc2217://host:4000 -> port-rfc2217___host_4000.lock). The fixed prefix keeps the
    name clear of reserved device names: on Windows 10 "com7.lock" opens the port COM7
    itself, not a file."""
    return paths.ports / f"port-{_UNSAFE.sub('_', device.lower())}.lock"


def default_root() -> Path:
    """Folder of Embr.exe when frozen; `<repo>/.run` when running from source."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    # src/embr/core/storage/paths.py -> repository root
    return Path(__file__).resolve().parents[4] / ".run"


def is_writable(root: Path) -> bool:
    """True if files can be created and deleted in `root` (created if missing)."""
    probe = root / f".embr-write-test-{os.getpid()}"
    try:
        root.mkdir(parents=True, exist_ok=True)
        probe.write_bytes(b"")
        probe.unlink()
    except OSError:
        return False
    return True


def folders(paths: AppPaths) -> tuple[Path, ...]:
    """The folders Embr needs, parents first."""
    return (
        paths.data,
        paths.projects,
        paths.firmwares,
        paths.archive,
        paths.backup,
        paths.logs,
        paths.temp,
    )


@dataclass(frozen=True)
class FolderProblem:
    """A folder Embr needs that it cannot use."""

    path: Path
    occupied: bool
    """True: a file (not a folder) has the folder's name. False: the folder cannot be
    listed."""
    detail: str = ""


def folder_problems(paths: AppPaths) -> list[FolderProblem]:
    """Needed folders that are a file, or a folder that cannot be listed. Missing folders
    are not problems (prepare() creates them)."""
    problems: list[FolderProblem] = []
    for folder in folders(paths):
        if folder.exists() and not folder.is_dir():
            problems.append(FolderProblem(folder, occupied=True))
        elif folder.is_dir():
            try:
                next(folder.iterdir(), None)
            except OSError as exc:
                problems.append(FolderProblem(folder, False, exc.strerror or str(exc)))
    return problems


def set_aside(path: Path) -> Path:
    """Rename `path` (a file or folder in the way) to "<name>.<timestamp>" (with a number
    added if that exists) and return the new path. Raises OSError when it cannot be
    renamed."""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    target = path.with_name(f"{path.name}.{stamp}")
    count = 2
    while target.exists():
        target = path.with_name(f"{path.name}.{stamp}-{count}")
        count += 1
    path.rename(target)
    return target


def prepare(paths: AppPaths) -> None:
    """Create data/ (projects, firmwares, archive, backup), logs/ and temp/ if missing,
    and point Python's tempfile module at temp/."""
    for folder in folders(paths):
        folder.mkdir(parents=True, exist_ok=True)
    tempfile.tempdir = str(paths.temp)


_TEMP_VARIABLES = ("TMP", "TEMP")


@contextlib.contextmanager
def cli_temp(paths: AppPaths) -> Generator[Path]:
    """The command line's own temp/cli-<pid>/ for the duration of the block, locked through
    its DIR_LOCK file so that a GUI starting meanwhile (clear_temp) leaves it alone. TMP,
    TEMP and tempfile.tempdir point at it inside the block, so job files and the worker's
    temporary files land there too; afterwards the lock is released, the folder deleted
    and the previous values restored. A folder left by a crash is removed by the next
    clear_temp(), its lock being free by then."""
    # lock.py imports msvcrt at the top; importing it here keeps this module portable
    from embr.core.storage.lock import FileLock

    folder = paths.temp / f"cli-{os.getpid()}"
    lock = FileLock(folder / DIR_LOCK)  # acquire() creates the folder (again) if needed
    if not lock.acquire():
        raise RuntimeError(f"{folder} is in use")
    saved_env = {name: os.environ.get(name) for name in _TEMP_VARIABLES}
    saved_tempdir = tempfile.tempdir
    for name in _TEMP_VARIABLES:
        os.environ[name] = str(folder)
    tempfile.tempdir = str(folder)
    try:
        yield folder
    finally:
        tempfile.tempdir = saved_tempdir
        for name, value in saved_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        lock.release()
        shutil.rmtree(folder, ignore_errors=True)


def clear_temp(paths: AppPaths) -> None:
    """Delete everything in temp/ except what another process still uses: the instance lock
    file, the documents lock file, a folder whose DIR_LOCK file is locked (a running command
    line's temp/cli-<pid>/), and a locked port lock file in temp/ports/ (a job on that
    port). Everything else goes, unlocked leftovers of ended processes included. Never
    touches data/ or logs/."""
    # lock.py imports msvcrt at the top; importing it here keeps this module portable
    from embr.core.storage.lock import is_locked

    if not paths.temp.is_dir():
        return
    for child in paths.temp.iterdir():
        if child in (paths.lock_file, paths.documents_lock):
            continue
        if child == paths.ports and child.is_dir() and not child.is_symlink():
            for port_lock in child.iterdir():
                if not is_locked(port_lock):
                    _remove(port_lock)
        elif child.is_dir() and not child.is_symlink():
            if not is_locked(child / DIR_LOCK):
                shutil.rmtree(child, ignore_errors=True)
        else:
            _remove(child)


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        with contextlib.suppress(OSError):
            path.unlink()
