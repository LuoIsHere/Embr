"""File locks: a Windows lock on a file's first byte, released by the OS when the process
ends (also on a crash). The path names what is locked: temp/embr.lock for the single GUI
instance, temp/ports/port-<name>.lock for a serial port (see paths.port_lock_path)."""

import contextlib
import msvcrt
import os
from pathlib import Path
from types import TracebackType


class FileLock:
    """Lock on one file. Only one holder per file at a time, across processes; two Embr
    copies in different folders use different files and do not conflict."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fd: int | None = None

    def acquire(self) -> bool:
        """Take the lock without waiting. False if another process holds it."""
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
