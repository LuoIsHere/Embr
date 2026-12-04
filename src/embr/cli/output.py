"""What the command line prints. Text for people by default; with --json one object on
stdout, {"status", "data", "error"}, whose status matches the exit code. Progress goes to
stderr (text lines, or with --json the worker's events as they come). The wording is
English; names and notes the user wrote are printed as they are."""

import argparse
import json
import sys
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path, PurePath
from typing import Any, TextIO

AddCommand = Callable[[str, str], argparse.ArgumentParser]
"""Adds a command (name, one-line help) and returns its parser; each command module's add()
takes one."""

EXIT_CODES = {"ok": 0, "failed": 1, "usage": 2, "refused": 3, "cancelled": 4}
"""status -> exit code."""


class CliError(Exception):
    """A command that did not do what was asked. `code` is the stable error.code, `status`
    one of EXIT_CODES (it gives the exit code), `extra` more fields of the error object."""

    def __init__(self, code: str, message: str, *, status: str = "failed", **extra: Any) -> None:
        super().__init__(message)
        assert status in EXIT_CODES and status != "ok"
        self.code = code
        self.message = message
        self.status = status
        self.extra = extra


def posix(path: str | PurePath) -> str:
    """A path as printed: forward slashes on every system."""
    return Path(path).as_posix() if str(path) else ""


def _intermixed(base: type[argparse.ArgumentParser]) -> type[argparse.ArgumentParser]:
    """`base` parsing its arguments as parse_intermixed_args() does: options first, then the
    positionals in order. Needed when a positional is optional (nargs="?") and others
    follow it: the plain parser gives the optional one nothing as soon as an option comes
    between positionals (`build-version note FW 1 --json TEXT` would leave TEXT over)."""

    class Intermixed(base):
        _parsing = False

        def parse_known_args(self, *args: Any, **kwargs: Any) -> Any:
            if self._parsing:  # parse_known_intermixed_args() may come back here
                return super().parse_known_args(*args, **kwargs)
            self._parsing = True
            try:
                return self.parse_known_intermixed_args(*args, **kwargs)
            finally:
                self._parsing = False

    return Intermixed


def actions(parser: argparse.ArgumentParser, *, intermixed: bool = False) -> AddCommand:
    """Second-level commands of `parser` (project rename, firmware move, ...): returns the
    AddCommand that adds one. Each takes --json, as every command does. `intermixed`: they
    parse as _intermixed() describes."""
    base = type(parser)
    sub = parser.add_subparsers(
        dest="action", metavar="ACTION", parser_class=_intermixed(base) if intermixed else base
    )
    sub.required = True
    common = type(parser)(add_help=False)
    common.add_argument("--json", action="store_true", help="print one JSON object on stdout")

    def add(name: str, summary: str) -> argparse.ArgumentParser:
        return sub.add_parser(name, parents=[common], help=summary, description=summary)

    return add


def add_deleting(parser: argparse.ArgumentParser) -> None:
    """--yes and --dry-run of a command that deletes (confirmed())."""
    parser.add_argument("--yes", action="store_true", help="confirm (required unless --dry-run)")
    parser.add_argument("--dry-run", action="store_true", help="show what would go; change nothing")


def confirmed(options: argparse.Namespace) -> None:
    """CliError usage for a deleting command without --yes or --dry-run."""
    if not options.yes and not options.dry_run:
        raise CliError(
            "usage", "This deletes; add --yes (or --dry-run to see what would go).", status="usage"
        )


def count(n: int, noun: str) -> str:
    """ "1 version", "3 versions"; "firmware" has no plural."""
    return f"{n} {noun}" if n == 1 or noun == "firmware" else f"{n} {noun}s"


def size_text(size: int) -> str:
    """1310720 -> "1.25 MB", 8192 -> "8 KB", 512 -> "512 B" (binary units, as the window
    writes sizes)."""
    for unit, factor in (("MB", 1024 * 1024), ("KB", 1024)):
        if size >= factor:
            value = f"{size / factor:.2f}".rstrip("0").rstrip(".")
            return f"{value} {unit}"
    return f"{size} B"


def display_width(text: str) -> int:
    """Columns `text` takes in a terminal: wide East Asian characters count two."""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def table(headers: Sequence[str], rows: Sequence[Sequence[str | None]]) -> str:
    """A plain aligned table: the header, a line of dashes, the rows; two spaces between
    columns, "-" for an empty cell, nothing cut short, no trailing spaces."""
    cells = [list(headers)] + [[c if c else "-" for c in row] for row in rows]
    widths = [max(display_width(row[i]) for row in cells) for i in range(len(headers))]
    cells.insert(1, ["-" * w for w in widths])
    lines: list[str] = []
    for row in cells:
        padded = [c + " " * (w - display_width(c)) for c, w in zip(row, widths, strict=True)]
        lines.append("  ".join(padded).rstrip())
    return "\n".join(lines)


def fields(pairs: Sequence[tuple[str, str]]) -> str:
    """Label and value lines, the values lined up after the longest label."""
    width = max((len(label) for label, _ in pairs), default=0)
    return "\n".join(f"{label.ljust(width)}  {value}".rstrip() for label, value in pairs)


class Output:
    def __init__(self, as_json: bool, out: TextIO | None = None, err: TextIO | None = None) -> None:
        self.as_json = as_json
        self._out = out or sys.stdout
        self._err = err or sys.stderr

    def raw(self, text: str) -> int:
        """The command succeeded and its output is a document (skill show): `text` as it is,
        with or without --json."""
        self._out.write(text)
        self._out.flush()
        return EXIT_CODES["ok"]

    def result(self, data: Mapping[str, Any], text: str) -> int:
        """The command succeeded: `data` with --json, else `text` (nothing when empty)."""
        if self.as_json:
            self._json({"status": "ok", "data": dict(data), "error": None})
        elif text:
            print(text, file=self._out, flush=True)
        return EXIT_CODES["ok"]

    def error(self, error: CliError) -> int:
        """The command ended without doing what was asked: the error object with --json,
        else "error: <message>" on stderr (stdout stays empty)."""
        if self.as_json:
            body = {"code": error.code, "message": error.message, **error.extra}
            self._json({"status": error.status, "data": None, "error": body})
        else:
            print(f"error: {error.message}", file=self._err, flush=True)
        return EXIT_CODES[error.status]

    def progress(self, line: str) -> None:
        """One progress line on stderr (text mode only)."""
        if not self.as_json:
            print(line, file=self._err, flush=True)

    def event(self, encoded: str) -> None:
        """One worker event, as encoded by the worker protocol, on stderr (--json only)."""
        if self.as_json:
            print(encoded, file=self._err, flush=True)

    def _json(self, value: Mapping[str, Any]) -> None:
        print(json.dumps(value, ensure_ascii=False), file=self._out, flush=True)
