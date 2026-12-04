"""embr-cli: the command line of Embr, for scripts and agents, beside the GUI.

It works on the same data folder as the GUI (the Embr folder it belongs to) through the
same app layer, so checks, refusals and the equivalent esptool command are the GUI's. It
never takes the GUI's instance lock and never writes what the GUI keeps in memory (see
session). Importing it does not load PySide6.
"""

import argparse
import contextlib
import ctypes
import io
import sys
import traceback
from collections.abc import Sequence
from typing import NoReturn

from embr.cli import (
    board,
    entries,
    firmware,
    imports,
    info,
    merge,
    projects,
    query,
    records,
    skill,
    snapshot,
)
from embr.cli.output import CliError, Output
from embr.core.storage.documents import DocumentsBusyError
from embr.worker_entry import run_worker

PROG = "embr-cli"


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        """A usage error becomes CliError, so --json still prints one JSON object."""
        raise CliError("usage", f"{message} (see {PROG} --help)", status="usage")


class _TopParser(_Parser):
    def format_help(self) -> str:
        """embr-cli --help (not a command's): the banner first."""
        return f"{info.banner()}\n\n{super().format_help()}"


VERSION_OPTIONS = ("-V", "--version")
"""embr-cli -V and --version: the `version` command. After a command name, --version is
that command's own option (flash --version N)."""


def build_parser() -> argparse.ArgumentParser:
    common = _Parser(add_help=False)
    common.add_argument("--json", action="store_true", help="print one JSON object on stdout")
    parser = _TopParser(
        prog=PROG,
        description="Embr from the command line: query firmware, identify, flash and back up.",
        parents=[common],
    )
    parser.add_argument(  # listed for --help; main() runs `version` for it
        *VERSION_OPTIONS, action="store_true", help="the same as the version command"
    )
    commands = parser.add_subparsers(dest="command", metavar="COMMAND", parser_class=_Parser)
    commands.required = True

    def command(name: str, summary: str) -> argparse.ArgumentParser:
        return commands.add_parser(name, parents=[common], help=summary, description=summary)

    info.add(command)
    query.add(command)
    board.add(command)
    snapshot.add(command)
    records.add(command)
    merge.add(command)
    imports.add(command)
    projects.add(command)
    firmware.add(command)
    entries.add(command)
    skill.add(command)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["--worker"]:  # a job started by this executable (runner.worker_command)
        return run_worker()
    _utf8_streams()
    if not args:  # someone trying it out: what it is and what it does
        print(build_parser().format_help(), end="")
        if own_console():  # opened by a double-click: the window would close at once
            print("\nPress Enter to close.", end="", flush=True)
            with contextlib.suppress(EOFError, KeyboardInterrupt):
                input()
        return 0
    args = _version_command(args)
    out = Output(as_json="--json" in args)
    try:
        options = build_parser().parse_args(args)
        return options.run(options, out)
    except CliError as error:
        return out.error(error)
    except KeyboardInterrupt:
        return out.error(CliError("cancelled", "Cancelled.", status="cancelled"))
    except DocumentsBusyError as exc:  # the window kept the files locked: no bug
        return out.error(CliError("failed", str(exc)))
    except Exception as exc:  # reported like any failure, with the trace for a bug report
        traceback.print_exc(file=sys.stderr)
        return out.error(CliError("failed", f"Internal error: {exc!r}"))


def own_console() -> bool:
    """The console window was made for this process alone, as Windows does when the
    executable is double-clicked; then it closes as soon as the process ends. False in a
    terminal (the shell shares the console), without a console, when input does not come
    from the keyboard, and off Windows."""
    if sys.platform != "win32" or not sys.stdin.isatty():
        return False
    processes = (ctypes.c_uint32 * 2)()
    count = ctypes.WinDLL("kernel32").GetConsoleProcessList(processes, len(processes))
    return count == 1


def _version_command(args: list[str]) -> list[str]:
    """`args` with a leading -V or --version (after any --json) read as `version`."""
    first = next((i for i, a in enumerate(args) if a != "--json"), None)
    if first is not None and args[first] in VERSION_OPTIONS:
        return [*args[:first], "version", *args[first + 1 :]]
    return args


def _utf8_streams() -> None:
    """Names may be in any language; redirected output would otherwise use the ANSI code
    page. Importing esptool wraps sys.stdout and sys.stderr (colorama), so the streams
    underneath are set too."""
    for stream in (sys.stdout, sys.stderr, sys.__stdout__, sys.__stderr__):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
