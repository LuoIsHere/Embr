"""Daily log files logs/YYYY-MM-DD.log (logs/YYYY-MM-DD.cli.log for the command line, so
the GUI and the command line never append to the same file), and per-board files
logs/boards/<mac>.log.

Every operation writes one segment that starts with a header line carrying the record id
(or, for identify, an id of its own), so a record can be traced to its log. Flash, erase
and read_flash segments are also appended to the board's own file once the job knows the
board's MAC. Segments are appended, never rewritten; nothing is deleted automatically.

The window writes each line as it comes. Command lines may run at once (one per board) and
share their daily file, so a LogBook given a lock file keeps each segment in memory and
appends it whole when it closes, holding that lock: a segment is always one block of lines,
which is how the window finds it (from its header to the next one). A command line killed
before its job ends leaves no segment, and no record either.
"""

import datetime
from collections.abc import Callable
from pathlib import Path
from types import TracebackType

from embr.core.history import normalize_mac

HEADER_PREFIX = "=== "
BOARDS_FOLDER = "boards"
"""Subfolder of logs/ with one file per board."""


def log_file_name(day: datetime.date, suffix: str = "") -> str:
    """File name for a day, e.g. "2026-10-29.log", or "2026-10-29.cli.log" with suffix
    "cli"."""
    return f"{day.isoformat()}.{suffix}.log" if suffix else f"{day.isoformat()}.log"


def header_line(
    segment_id: str,
    operation: str,
    start: datetime.datetime,
    *,
    port: str,
    project_name: str,
    firmware_name: str,
) -> str:
    """One line, no newline: HEADER_PREFIX, the id, the operation (identify / flash / erase /
    read_flash), the start time to the second, then port, project and firmware names
    (empty ones shown as "-"). Line breaks inside names are replaced by spaces."""
    fields = [
        f"{HEADER_PREFIX}{segment_id}",
        operation,
        start.strftime("%Y-%m-%d %H:%M:%S"),
        f"port {_one_line(port)}",
        f"project {_one_line(project_name)}",
        f"firmware {_one_line(firmware_name)}",
    ]
    return " | ".join(fields)


def board_log_name(mac: str) -> str:
    """File name for a board: the MAC in lower case with "-" between bytes, e.g.
    "aa-bb-cc-dd-ee-ff.log" (":" is not allowed in Windows file names). Accepts the forms
    history.normalize_mac() accepts; ValueError otherwise."""
    return normalize_mac(mac).replace(":", "-") + ".log"


LOCK_TIMEOUT = 5.0
"""Seconds a closing segment waits for the log lock before it appends anyway: a whole
segment late beside another is better than none."""


class LogSegment:
    """An open segment. Without a lock each write() is appended and flushed, so a crash
    keeps everything written; with one (see the module notes) the lines are appended
    together by close()."""

    file_name: str
    """Name of the file the segment lives in (the day it started)."""
    path: Path

    def __init__(self, path: Path, lock: Path | None = None) -> None:
        self.path = path
        self.file_name = path.name
        self._lines: list[str] = []
        self._lock = lock
        self._closed = False
        self._file = None if lock is not None else path.open("a", encoding="utf-8", newline="\n")

    @property
    def lines(self) -> list[str]:
        """Every line written to the segment so far, header first."""
        return list(self._lines)

    def write(self, text: str) -> None:
        """Append `text` as one or more lines (a newline is added; embedded newlines start
        new lines)."""
        lines = text.splitlines() or [""]
        self._lines += lines
        if self._file is not None:
            self._file.write("".join(f"{line}\n" for line in lines))
            self._file.flush()

    def close(self) -> None:
        """Safe to call twice."""
        if self._closed:
            return
        self._closed = True
        if self._file is not None:
            self._file.close()
            return
        assert self._lock is not None
        # lock.py imports msvcrt at the top; importing it here keeps this module portable
        from embr.core.storage.lock import FileLock

        lock = FileLock(self._lock)
        lock.acquire(LOCK_TIMEOUT)
        try:
            with self.path.open("a", encoding="utf-8", newline="\n") as file:
                file.write("".join(f"{line}\n" for line in self._lines))
        finally:
            lock.release()

    def __enter__(self) -> "LogSegment":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


class LogBook:
    """The logs/ folder. UTF-8, "\\n" line endings, appended across operations and runs."""

    def __init__(
        self,
        directory: Path,
        clock: Callable[[], datetime.datetime] = datetime.datetime.now,
        *,
        suffix: str = "",
        lock: Path | None = None,
    ) -> None:
        """`clock` is replaceable for tests (local time). `suffix` goes into the daily file
        names (see log_file_name); board files have none. With `lock`, a file lock shared
        by the processes writing the same daily files, each segment is appended whole when
        it closes (see the module notes)."""
        self.directory = directory
        self._clock = clock
        self._suffix = suffix
        self._lock = lock

    def open_segment(
        self,
        segment_id: str,
        operation: str,
        *,
        port: str,
        project_name: str = "",
        firmware_name: str = "",
    ) -> LogSegment:
        """Start a segment in today's file (created if missing) and write its header. The
        whole segment stays in this file even if the operation runs past midnight."""
        start = self._clock()
        self.directory.mkdir(parents=True, exist_ok=True)
        segment = LogSegment(self.directory / log_file_name(start.date(), self._suffix), self._lock)
        header = header_line(
            segment_id,
            operation,
            start,
            port=port,
            project_name=project_name,
            firmware_name=firmware_name,
        )
        segment.write(header)
        return segment

    def board_log_path(self, mac: str) -> Path:
        """logs/boards/<board_log_name(mac)> (whether or not it exists)."""
        return self.directory / BOARDS_FOLDER / board_log_name(mac)

    def copy_to_board(self, segment: LogSegment, mac: str) -> Path:
        """Append the segment's lines (as written so far, header first) to the board's file,
        creating the folder and file when missing. Returns the file path."""
        path = self.board_log_path(mac)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as file:
            file.write("".join(f"{line}\n" for line in segment.lines))
        return path

    def find_segment(self, file_name: str, segment_id: str) -> int | None:
        """0-based line number of the segment's header in `file_name`, or None if the file
        or the segment is missing."""
        path = self.directory / file_name
        if not path.is_file():
            return None
        prefix = f"{HEADER_PREFIX}{segment_id} "
        with path.open(encoding="utf-8", errors="replace") as file:
            for number, line in enumerate(file):
                if line.startswith(prefix):
                    return number
        return None


def _one_line(text: str) -> str:
    return " ".join(text.splitlines()) or "-"
