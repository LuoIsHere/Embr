"""File locks: a Windows lock on a file's first byte, released by the OS when the process
ends (also on a crash). The path names what is locked: temp/embr.lock for the single GUI
instance, temp/ports/port-<name>.lock for a serial port (see paths.port_lock_path),
temp/documents.lock while project or firmware files are written (documents.DocumentsLock),
temp/logs.lock while a command line appends a log segment (core.logs)."""

import contextlib
import msvcrt
import os
import time
from pathlib import Path
from types import TracebackType

RETRY = 0.05
"""Seconds between tries of a waiting acquire()."""
NOTE_OFFSET = 1
"""Where a lock file's note starts: after the locked first byte."""


class FileLock:
    """Lock on one file. Only one holder per file at a time, across processes; two Embr
    copies in different folders use different files and do not conflict."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fd: int | None = None

    def acquire(self, timeout: float = 0) -> bool:
        """Take the lock, trying again every RETRY seconds for up to `timeout` seconds
        (0: no waiting). False if another holder still has it then."""
        deadline = time.monotonic() + timeout
        while not self._try():
            if time.monotonic() >= deadline:
                return False
            time.sleep(RETRY)
        return True

    def _try(self) -> bool:
        if self._fd is not None:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT)
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            os.close(fd)
            return False
        self._fd = fd
        return True

    def release(self) -> None:
        """Release the lock if held. Safe to call twice."""
        if self._fd is None:
            return
        try:
            os.lseek(self._fd, 0, os.SEEK_SET)
            with contextlib.suppress(OSError):
                msvcrt.locking(self._fd, msvcrt.LK_UNLCK, 1)
        finally:
            os.close(self._fd)
            self._fd = None

    def write_note(self, text: str) -> None:
        """Leave `text` in the lock file for other processes to read (read_note()); the
        holder only. It goes after the locked first byte, which other processes cannot
        read."""
        assert self._fd is not None, "write_note() needs the lock"
        data = text.encode("utf-8")
        os.lseek(self._fd, NOTE_OFFSET, os.SEEK_SET)
        os.write(self._fd, data)
        os.ftruncate(self._fd, NOTE_OFFSET + len(data))

    @property
    def held(self) -> bool:
        return self._fd is not None

    def __enter__(self) -> bool:
        return self.acquire()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.release()


def is_locked(path: Path) -> bool:
    """True when another holder (any process, or another FileLock in this one) has the lock
    on the existing file `path`. Tried without waiting and released at once; a missing file
    is not locked and is not created."""
    if not path.is_file():
        return False
    probe = FileLock(path)
    if not probe.acquire():
        return True
    probe.release()
    return False


def read_note(path: Path) -> str:
    """The note the holder of the lock on `path` left (FileLock.write_note()); "" when
    there is none or the file cannot be read. A note stays after the lock is released:
    check is_locked() to know whether it is current."""
    try:
        with path.open("rb") as file:
            file.seek(NOTE_OFFSET)
            return file.read().decode("utf-8", "replace")
    except OSError:
        return ""
