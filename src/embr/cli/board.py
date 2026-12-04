"""`identify`, `flash`, `erase` and `read`: jobs on a board, through the same Operations as
the GUI (port lock, checks, records with origin "cli", logs/YYYY-MM-DD.cli.log). Worker
events come on a background thread; a queue hands them to this thread, as Qt does in the
GUI. Ctrl+C cancels the job and waits for it to end, so the port and its lock are
released."""

import argparse
import queue
import signal
from collections.abc import Callable
from types import FrameType
from typing import Any

from embr.app.flashplan import PlanError, plan_chip
from embr.app.identify import IdentifyMemory
from embr.app.operations import JobOutcome, JobProgress, Operations, PortBusyError
from embr.cli import session
from embr.cli.output import AddCommand, CliError, Output, fields, posix
from embr.cli.select import (
    Placement,
    add_flash_options,
    address_arg,
    firmware_path,
    flash_target,
    output_file,
    place,
    port_of,
)
from embr.core.flasher.checks import CheckLevel
from embr.core.flasher.protocol import (
    CheckEvent,
    Event,
    InfoEvent,
    LogEvent,
    LogLevel,
    encode_event,
)
from embr.core.history import FlashRecord, RecordResult
from embr.core.serial import PortInfo, default_baud

PUMP_WAIT_S = 0.2
"""Longest wait for a worker event; Ctrl+C is noticed between waits."""


def add(command: AddCommand) -> None:
    identify = command("identify", "connect to the board and read its chip, MAC and flash size")
    identify.add_argument("--port", required=True, metavar="PORT", help="serial port, e.g. COM7")
    identify.set_defaults(run=run_identify)
    flash = command("flash", "flash the current build of a firmware, or a stored version")
    add_flash_options(flash)
    flash.set_defaults(run=run_flash)
    erase = command("erase", "erase the whole flash of a board (both --all and --yes needed)")
    erase.add_argument("--port", required=True, metavar="PORT", help="serial port, e.g. COM7")
    erase.add_argument("--all", required=True, action="store_true", help="the whole flash")
    erase.add_argument(
        "--yes", required=True, action="store_true", help="confirm: everything on it is lost"
    )
    erase.set_defaults(run=run_erase)
    read = command("read", "read a board's flash into a file (and optionally the library)")
    read.add_argument("--port", required=True, metavar="PORT", help="serial port, e.g. COM7")
    span = read.add_mutually_exclusive_group(required=True)
    span.add_argument("--all", action="store_true", help="the whole flash")
    span.add_argument("--address", type=address_arg, metavar="A", help="start address")
    read.add_argument(
        "--size", type=address_arg, metavar="S", help="bytes to read (with --address)"
    )
    read.add_argument("-o", "--output", required=True, metavar="FILE", help="the file to write")
    read.add_argument("--force", action="store_true", help="replace an existing FILE")
    read.add_argument("--baud", type=int, metavar="B", help="baud rate (UART bridges only)")
    read.add_argument(
        "--import",
        dest="import_",
        action="store_true",
        help="also add the content to the library as a fixed firmware",
    )
    read.add_argument(
        "--project", metavar="P", help="with --import: project (name or ID; made if missing)"
    )
    read.add_argument("--group", metavar="G", help="with --import: group (made if missing)")
    read.set_defaults(run=run_read)


class Job:
    """Runs one job of `ops` and waits for it here; collects what the output needs."""

    def __init__(self, out: Output, verb: str = "write") -> None:
        self._out = out
        self._verb = verb
        """How progress lines are labelled: [write], [read]."""
        self._calls: queue.Queue[Callable[[], None]] = queue.Queue()
        self.info: InfoEvent | None = None
        self.refusals: list[dict[str, str]] = []
        self.outcome: JobOutcome | None = None
        self._shown_percent = -10

    def dispatch(self, call: Callable[[], None]) -> None:
        """Operations' Dispatch: called on the worker's thread."""
        self._calls.put(call)

    # Listener
    def on_event(self, event: Event) -> None:
        self._out.event(encode_event(event))
        if isinstance(event, InfoEvent):
            self.info = event
        elif isinstance(event, CheckEvent):
            if event.level == CheckLevel.REFUSE:
                self.refusals.append({"name": event.name, "message": event.message})
            self._out.progress(f"[check] {event.level.value}: {event.message}")
        elif isinstance(event, LogEvent) and event.level in (LogLevel.WARNING, LogLevel.ERROR):
            self._out.progress(f"[{event.level.value}] {event.text}")

    def on_progress(self, progress: JobProgress) -> None:
        if progress.percent >= self._shown_percent + 10 or progress.percent == 100:
            self._shown_percent = progress.percent
            self._out.progress(
                f"[{self._verb}] 0x{progress.address:x} {progress.name} {progress.percent}%"
            )

    def on_finished(self, outcome: JobOutcome) -> None:
        self.outcome = outcome

    def wait(self, ops: Operations) -> JobOutcome:
        """Handle the job's events until it ends. Ctrl+C only asks for a cancel, taken up
        between events (an event is never cut off half way, so the record is written and the
        port lock released); the job then ends as cancelled."""
        asked: list[bool] = []

        def ask(_signum: int, _frame: FrameType | None) -> None:
            asked.append(True)

        previous = signal.signal(signal.SIGINT, ask)
        try:
            cancelled = False
            while self.outcome is None:
                if asked and not cancelled:
                    cancelled = True
                    self._out.progress("[cancel] stopping the job...")
                    ops.cancel()
                try:
                    call = self._calls.get(timeout=PUMP_WAIT_S)
                except queue.Empty:
                    continue
                call()
        finally:
            signal.signal(signal.SIGINT, previous)
        return self.outcome


def _operations(data: session.Data, job: Job, memory: IdentifyMemory) -> Operations:
    return Operations(data.context, memory, job.dispatch, tracker=data.tracker, origin="cli")


def _started(start: Callable[[], None], port: PortInfo) -> None:
    try:
        start()
    except PortBusyError as exc:
        raise CliError(
            "port_busy",
            f"{port.device} is in use by another Embr process (the window or another "
            "embr-cli). Try again when it has finished.",
        ) from exc
    except PlanError as exc:
        raise CliError("not_flashable", str(exc), status="refused", state=None) from exc


def _record_fields(outcome: JobOutcome) -> dict[str, Any]:
    """The record of a job, for the output and for the error of a job that failed."""
    if not outcome.record_id:
        return {}
    return {"record_id": outcome.record_id, "log_file": f"logs/{outcome.log_file}"}


def _board_text(record: FlashRecord) -> str:
    """ "esp32s3 v0.2, aa:bb:cc:dd:ee:ff", as far as the record knows the board."""
    chip = f"{record.chip_detected or ''} {record.chip_revision or ''}".strip()
    return ", ".join(x for x in (chip, record.mac or "") if x)


def _ended(job: Job, outcome: JobOutcome, record: dict[str, Any]) -> None:
    """CliError for a job that did not end OK (the record, if any, in `record`)."""
    if outcome.result == RecordResult.OK:
        return
    if outcome.result == RecordResult.CANCELLED:
        raise CliError(
            "cancelled", "Cancelled; the flash may be incomplete.", status="cancelled", **record
        )
    if outcome.result == RecordResult.REFUSED:
        raise CliError("refused", outcome.message, status="refused", checks=job.refusals, **record)
    raise CliError("failed", outcome.message, **record)


def _info_json(port: PortInfo, info: InfoEvent) -> dict[str, Any]:
    return {
        "port": port.device,
        "connection": port.connection.value,
        "chip": info.chip,
        "revision": info.revision,
        "mac": info.mac,
        "flash_size": info.flash_size,
        "security": {
            "secure_boot": info.security.secure_boot,
            "flash_encryption": info.security.flash_encryption,
            "secure_download_mode": info.security.secure_download_mode,
        },
        "in_download_mode": info.in_download_mode,
    }


def _identify(data: session.Data, out: Output, memory: IdentifyMemory, port: PortInfo) -> Job:
    job = Job(out)
    ops = _operations(data, job, memory)
    _started(lambda: ops.identify(port, job), port)
    out.progress(f"[identify] {port.device}")
    _ended(job, job.wait(ops), {})
    if job.info is None:
        raise CliError("failed", f"{port.device}: the board did not answer.")
    return job


def run_identify(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        port = port_of(options.port)
        job = _identify(data, out, IdentifyMemory(), port)
        info = job.info
        assert info is not None
        security = info.security

        def on(flag: bool) -> str:
            return "on" if flag else "off"

        text = fields(
            [
                ("Port", f"{port.device} ({port.connection.value})"),
                ("Chip", f"{info.chip} {info.revision}"),
                ("MAC", info.mac),
                ("Flash", info.flash_size or "-"),
                (
                    "Security",
                    f"secure boot {on(security.secure_boot)}, flash encryption "
                    f"{on(security.flash_encryption)}, secure download mode "
                    f"{on(security.secure_download_mode)}",
                ),
            ]
        )
        return out.result(_info_json(port, info), text)


def run_flash(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        firmware, version, _status = flash_target(options, data)
        port = port_of(options.port)
        baud = options.baud or default_baud(data.context.settings, port)
        memory = IdentifyMemory()
        if plan_chip(data.context, firmware, None) is None:  # several chips: ask the board
            _identify(data, out, memory, port)
        job = Job(out)
        ops = _operations(data, job, memory)
        version_id = version.id if version is not None else None
        _started(lambda: ops.flash_firmware(firmware, port, baud, job, version_id=version_id), port)
        out.progress(f"[flash] {firmware.name} to {port.device}")
        outcome = job.wait(ops)
        record = _record_fields(outcome)
        _ended(job, outcome, record)
        assert outcome.record_id is not None
        stored = data.context.history.get(outcome.record_id)
        name = firmware_path(data.library, firmware)
        result = {
            **record,
            "firmware_id": firmware.id,
            "firmware": name,
            "version": version.seq if version is not None else None,
            "git_commit": version.git_commit if version is not None else None,
            "port": port.device,
            "chip": stored.chip_detected,
            "revision": stored.chip_revision,
            "mac": stored.mac,
            "baud": stored.baud,
            "erase_all": firmware.erase_all,
            "duration_ms": stored.duration_ms,
            "command": stored.command,
            "entries": [
                {
                    "address": e.address,
                    "name": e.name,
                    "size": e.size,
                    "sha256": e.sha256,
                    "skipped": e.skipped,
                }
                for e in stored.entries
            ],
        }
        which = f"{firmware.name} #{version.seq}" if version is not None else firmware.name
        text = (
            f"Flashed {which} to {port.device} ({_board_text(stored)}) in "
            f"{stored.duration_ms / 1000:.1f} s\n"
            f"Record {outcome.record_id} in logs/{outcome.log_file}"
        )
        return out.result(result, text)


def run_erase(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        port = port_of(options.port)
        job = Job(out)
        ops = _operations(data, job, IdentifyMemory())
        _started(lambda: ops.erase(port, job), port)
        out.progress(f"[erase] the whole flash of {port.device}")
        outcome = job.wait(ops)
        record = _record_fields(outcome)
        _ended(job, outcome, record)
        assert outcome.record_id is not None
        stored = data.context.history.get(outcome.record_id)
        result = {
            **record,
            "port": port.device,
            "chip": stored.chip_detected,
            "revision": stored.chip_revision,
            "mac": stored.mac,
            "duration_ms": stored.duration_ms,
            "command": stored.command,
        }
        text = (
            f"Erased the flash of {port.device} ({_board_text(stored)}) in "
            f"{stored.duration_ms / 1000:.1f} s\n"
            f"Record {outcome.record_id} in logs/{outcome.log_file}"
        )
        return out.result(result, text)


def run_read(options: argparse.Namespace, out: Output) -> int:
    if options.all and options.size is not None:
        raise CliError("usage", "--size goes with --address, not --all.", status="usage")
    if options.address is not None and not options.size:
        raise CliError("usage", "--address needs --size (bytes, 1 or more).", status="usage")
    if not options.import_ and (options.project or options.group):
        raise CliError("usage", "--project and --group go with --import.", status="usage")
    output = output_file(options.output, options.force)
    address: int = options.address if options.address is not None else 0  # --all: 0x0
    with session.data() as data:
        port = port_of(options.port)
        baud = options.baud or default_baud(data.context.settings, port)
        placement = place(data, options.project, options.group) if options.import_ else Placement()
        job = Job(out, verb="read")
        ops = _operations(data, job, IdentifyMemory())
        try:
            _started(
                lambda: ops.read_flash(
                    port,
                    baud,
                    job,
                    address=address,
                    size=options.size,
                    project_id=placement.project_id,
                    device=placement.group,
                    output=output,
                    import_firmware=options.import_,
                ),
                port,
            )
            out.progress(f"[read] {port.device} into {posix(output)}")
            outcome = job.wait(ops)
            record = _record_fields(outcome)
            _ended(job, outcome, record)
        except BaseException:
            placement.undo(data.library)  # nothing was imported into them
            raise
        assert outcome.record_id is not None
        stored = data.context.history.get(outcome.record_id)
        (entry,) = stored.entries
        imported = None
        if outcome.firmware_id is not None:
            dump = data.library.firmware(outcome.firmware_id)
            imported = {"id": dump.id, "path": firmware_path(data.library, dump)}
        result = {
            **record,
            "port": port.device,
            "chip": stored.chip_detected,
            "revision": stored.chip_revision,
            "mac": stored.mac,
            "address": entry.address,
            "size": entry.size,
            "sha256": entry.sha256,
            "output": posix(output),
            "duration_ms": stored.duration_ms,
            "command": stored.command,
            "firmware": imported,
            "created": placement.created,
        }
        lines = [
            f"Read 0x{entry.address:x}-0x{entry.address + entry.size:x} of {port.device} "
            f"({_board_text(stored)}) into {posix(output)} ({entry.size:,} bytes) in "
            f"{stored.duration_ms / 1000:.1f} s",
            f"Record {outcome.record_id} in logs/{outcome.log_file}",
        ]
        if imported is not None:
            lines.append(f"Imported as {imported['path']} ({imported['id']})")
        if placement.created:
            lines.append("Created " + ", ".join(placement.created))
        return out.result(result, "\n".join(lines))
