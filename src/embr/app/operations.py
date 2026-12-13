"""Identify, flash, erase and read_flash jobs: one worker process each, a log segment each,
a record for every flash, erase and read_flash. When a flash,
erase or read_flash job got the board's MAC (InfoEvent), its finished segment is also
appended to logs/boards/<mac>.log; identify segments and jobs without a MAC stay in the
daily log only.

Worker events arrive on a background thread. Operations hands each one to `dispatch`,
which must run it on the thread that owns Operations (the Qt adapter queues it to the main
thread; tests run it at once). Everything else - log writes, the record, listener calls -
happens there, so the sqlite connection is only used from one thread.
"""

import contextlib
import datetime
import hashlib
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Protocol

import esptool

from embr.app.chips import board_revision, for_chip
from embr.app.context import AppContext
from embr.app.flashplan import PlanError, assemble_plan, plan_chip
from embr.app.identify import IdentifyMemory
from embr.app.tracking import Tracker
from embr.core.firmware.files import FileState, archive_ref, entry_state
from embr.core.firmware.kinds import EntryKind
from embr.core.firmware.model import AddressSource, Entry, Firmware
from embr.core.firmware.tracking import digest
from embr.core.flasher import runner
from embr.core.flasher.checks import CheckLevel
from embr.core.flasher.plan import (
    ErasePlan,
    FlashPlan,
    ReadPlan,
    build_erase_plan,
    build_identify_plan,
    build_read_plan,
    command_line,
)
from embr.core.flasher.protocol import (
    CheckEvent,
    EntryEvent,
    EntryStatus,
    ErrorEvent,
    Event,
    InfoEvent,
    LogEvent,
    LogLevel,
    ProgressEvent,
    ResultEvent,
    Task,
)
from embr.core.flasher.runner import JobHandle
from embr.core.history import FlashRecord, Operation, RecordEntry, RecordResult, result_from_event
from embr.core.logs import LogSegment
from embr.core.serial import PortInfo, baud_adjustable, remember_baud
from embr.core.storage.atomic import write_whole
from embr.core.storage.ids import new_id
from embr.core.storage.lock import FileLock, is_locked, read_note
from embr.core.storage.paths import AppPaths, port_lock_path

SAVE_FAILED = "could not save to"
"""Start of JobOutcome.message when a finished read could not be written to its file."""
Dispatch = Callable[[Callable[[], None]], None]
StartJob = Callable[[Task, Callable[[Event], None]], JobHandle]


class JobKind(StrEnum):
    IDENTIFY = "identify"
    FLASH = "flash"
    ERASE = "erase"
    READ_FLASH = "read_flash"


class BusyError(RuntimeError):
    """A job is already running; one board, one job at a time."""


class PortBusyError(BusyError):
    """Another Embr process (the GUI or the command line, same Embr folder) runs a job on
    this serial port: its port lock (storage.paths.port_lock_path) is held. Raised before
    anything starts: no worker, no log segment, no record."""

    def __init__(self, device: str) -> None:
        super().__init__(f"{device} is in use by another Embr process")
        self.device = device


JOB_NOTE_SEPARATOR = "\t"
"""Between the firmware id and the port in a port lock's note."""


def same_as_latest_version(context: AppContext, firmware: Firmware) -> str | None:
    """Id of the firmware's latest build version when `firmware` (a resolved current build)
    has its content, compared as backups compare it (digest without the erase option);
    None otherwise and for a firmware that keeps no versions."""
    if not firmware.source.tracking:
        return None
    latest = context.versions.latest(firmware.id)
    if latest is None or latest.digest != digest(firmware, erase_all=False):
        return None
    return latest.id


def firmware_in_jobs(paths: AppPaths) -> dict[str, str]:
    """Firmware being flashed by any Embr process of this folder (this one included):
    firmware id -> port, from the held port locks (Operations._open_job())."""
    found: dict[str, str] = {}
    if not paths.ports.is_dir():
        return found
    for lock in paths.ports.glob("port-*.lock"):
        firmware_id, _, device = read_note(lock).partition(JOB_NOTE_SEPARATOR)
        if firmware_id and is_locked(lock):
            found[firmware_id] = device
    return found


@dataclass(frozen=True)
class JobProgress:
    entry_index: int
    entry_count: int
    address: int
    name: str
    """Entry being written."""
    percent: int
    """Whole job, 0-100: finished entries plus the fraction of the current one."""


@dataclass(frozen=True)
class JobOutcome:
    kind: JobKind
    result: RecordResult
    message: str
    record_id: str | None
    """The record; None for identify (not recorded)."""
    log_file: str
    segment_id: str
    """Header id of the job's log segment (the record id for flash)."""
    native_usb: bool
    """The port was USB-Serial/JTAG or USB-OTG: the UI shows the manual reset hint."""
    firmware_id: str | None = None
    """read_flash that ended OK with import: the dump firmware created from it."""
    saved_to: str = ""
    """read_flash that ended OK: the file the content was written to."""
    problems: tuple[str, ...] = ()
    """Steps after the board was done that failed (saving the record or the settings,
    keeping a read, the board log), each "<step>: <reason>". The result stays what the
    board did, except a read whose content could not be kept (FAILED)."""


class Listener(Protocol):
    def on_event(self, event: Event) -> None:
        """Every worker event, in order (for the log panel and the checklist)."""
        ...

    def on_progress(self, progress: JobProgress) -> None: ...

    def on_finished(self, outcome: JobOutcome) -> None:
        """Called exactly once per job, after the log segment is closed and the record is
        saved."""
        ...


@dataclass
class _Job:
    kind: JobKind
    listener: Listener
    port: PortInfo
    segment: LogSegment
    segment_id: str
    start: datetime.datetime
    port_lock: FileLock
    """Held from before the log segment opens until the job ends, however it ends."""
    firmware: Firmware | None = None
    plan: FlashPlan | None = None
    version_id: str | None = None
    """Flash of a build version: its id, for the record."""
    other: ErasePlan | ReadPlan | None = None
    """The plan of an erase or read_flash job."""
    target: tuple[str | None, str] = (None, "")
    """Project and group for the dump firmware of a read_flash job."""
    output: Path | None = None
    """read_flash: the file chosen in the dialog."""
    import_firmware: bool = True
    """read_flash: also archive the content and create a dump firmware."""
    handle: JobHandle | None = None
    info: InfoEvent | None = None
    kinds: dict[tuple[int, str], str] = field(default_factory=lambda: dict[tuple[int, str], str]())
    skipped: set[int] = field(default_factory=lambda: set[int]())
    refusals: list[str] = field(default_factory=lambda: list[str]())
    cancel_requested: bool = False
    finished: bool = False


class Operations:
    """Identify, flash, erase and read jobs, one at a time. Each job holds the port lock of
    its serial port from start to end, so another Embr process (the GUI or the command
    line) cannot run a job on the same port meanwhile: every job start raises
    PortBusyError, a BusyError, when that lock is taken."""

    def __init__(
        self,
        context: AppContext,
        identify_memory: IdentifyMemory,
        dispatch: Dispatch,
        *,
        start_job: StartJob | None = None,
        clock: Callable[[], datetime.datetime] = datetime.datetime.now,
        tracker: Tracker | None = None,
        origin: str = "gui",
    ) -> None:
        """`start_job` defaults to core.flasher.runner.start; tests pass a fake. `tracker`
        is shared with the Library and the UI; None creates one. `origin` ("gui" or "cli")
        is written to every record; with "cli" a job never remembers the baud, because the
        command line must not save settings.ini (the GUI saves the whole file and would
        overwrite it, or be overwritten)."""
        self._ctx = context
        self._tracker = tracker or Tracker(context)
        self._memory = identify_memory
        self._dispatch = dispatch
        self._start_job: StartJob = start_job or runner.start
        self._clock = clock
        self._origin = origin
        self._job: _Job | None = None

    @property
    def busy(self) -> bool:
        return self._job is not None

    @property
    def running_firmware_id(self) -> str | None:
        """Firmware being flashed (locked for editing in the UI), else None."""
        job = self._job
        return job.firmware.id if job is not None and job.firmware is not None else None

    def identify(self, port: PortInfo, listener: Listener) -> None:
        """Start an identify job. Its log segment gets an id of its own; no record is
        written. The InfoEvent updates identify_memory. BusyError while a job runs."""
        self._ensure_idle()
        segment_id = new_id()
        start = self._clock()
        lock, segment = self._open_job(port, segment_id, JobKind.IDENTIFY)
        job = _Job(JobKind.IDENTIFY, listener, port, segment, segment_id, start, lock)
        self._run(job, build_identify_plan(port.device, port.connection))

    def flash(
        self,
        firmware_id: str,
        port: PortInfo,
        baud: int | None,
        listener: Listener,
        *,
        shown_digest: str | None = None,
    ) -> None:
        """Start a flash job. Before starting: Tracker.verify_for_flash(firmware_id,
        shown_digest) (app.tracking.BuildChangedError when the firmware differs from the shown
        one or is being built, PlanError when it is not flashable; no job, no record), so a
        tracking firmware is flashed as currently resolved; the plan is assembled for the
        chip of the identification snapshot of `port` (none: the firmware's only chip;
        app.flashplan.assemble_plan()), so only the entries for that chip are written, and
        nothing is saved to the firmware; the files of those entries are checked again
        (blank entries written to temp/). The log segment header carries the record id.
        At the end the record is saved with the plan's reset modes, connection type, baud,
        entries (skipped as reported by EntryEvents), the chip details of the InfoEvent,
        refuse reasons (the REFUSE check messages), duration, esptool version, equivalent
        command and log file; on OK over an adjustable port the baud is remembered for the
        port's VID/PID and settings are saved. The InfoEvent also updates identify_memory.
        BusyError while a job runs; flashplan.PlanError propagates."""
        self._ensure_idle()
        firmware = self._tracker.verify_for_flash(firmware_id, shown_digest)
        self.flash_firmware(firmware, port, baud, listener)

    def flash_firmware(
        self,
        firmware: Firmware,
        port: PortInfo,
        baud: int | None,
        listener: Listener,
        *,
        version_id: str | None = None,
    ) -> None:
        """Start a flash job for a firmware object as given (no Tracker check): flash()
        after its verification, or a build version (versions.BuildVersions.as_firmware(),
        `version_id` written to the record). Without `version_id`, a current build with the
        content of the firmware's latest version (same_as_latest_version) records that
        version, so flashing it keeps the version from the automatic clean-up as flashing
        the version itself does. The record's firmware fields come from `firmware`.
        BusyError while a job runs; flashplan.PlanError as in flash(), including an
        archived file that is missing or no longer has its recorded hash."""
        self._ensure_idle()
        if version_id is None:
            version_id = same_as_latest_version(self._ctx, firmware)
        snapshot = self._memory.snapshot
        info = snapshot.info if snapshot and snapshot.port.device == port.device else None
        revision = board_revision(info.major, info.minor) if info else None
        chip = plan_chip(self._ctx, firmware, info.chip if info else None)
        if chip is None:
            raise PlanError(f"{firmware.name}: identify the board to choose which entries to flash")
        enabled = [e for e in for_chip(self._ctx, firmware, chip, revision).entries if e.enabled]
        if not enabled:  # e.g. firmware for another chip: no job, no "ok" record of nothing
            raise PlanError(f"{firmware.name}: no enabled entries for this {chip} board")
        archive, files = self._ctx.paths.archive, self._ctx.files
        bad = [e.name for e in enabled if entry_state(e, archive, files) != FileState.OK]
        if bad:
            raise PlanError(f"{', '.join(bad)}: file missing or changed since it was recorded")
        plan = assemble_plan(self._ctx, firmware, port, baud, chip=chip, revision=revision)
        record_id = new_id()
        start = self._clock()
        lock, segment = self._open_job(
            port,
            record_id,
            JobKind.FLASH,
            firmware.id,
            project_name=self._project_name(firmware.project_id),
            firmware_name=firmware.name,
        )
        segment.write(f"$ {command_line(plan)}")
        job = _Job(JobKind.FLASH, listener, port, segment, record_id, start, lock, firmware, plan)
        job.version_id = version_id
        job.kinds = {(e.address, e.name): str(e.kind) for e in enabled if e.address is not None}
        self._run(job, plan)

    def erase(self, port: PortInfo, listener: Listener) -> None:
        """Start an erase-flash job. Its record (operation ERASE) has no entries, project or
        firmware; chip details, MAC and the equivalent command are filled as for flash.
        BusyError while a job runs."""
        self._ensure_idle()
        plan = build_erase_plan(port.device, port.connection)
        self._start_other(JobKind.ERASE, port, listener, plan)

    def read_flash(
        self,
        port: PortInfo,
        baud: int | None,
        listener: Listener,
        *,
        address: int = 0,
        size: int | None = None,
        project_id: str | None = None,
        device: str = "",
        output: Path | None = None,
        import_firmware: bool = True,
    ) -> None:
        """Start a read-flash job writing to temp/. On OK the
        content is moved to `output` (replacing an existing file; folders created), and
        with `import_firmware` it is also archived and a fixed MANUAL firmware is created
        in the given project and group: one enabled MERGED entry at `address`
        ("archive:<sha256>", from_dump, MCU = the identified chip), flash parameters
        "keep", name "<chip> dump YYYY-MM-DD HH-MM" (made unique), notes saying it may
        contain credentials. Without `output` only the import happens; without either
        nothing is kept but the record. The record (operation READ_FLASH) has one entry
        (address, size read, sha256, kind merged) and points at the firmware if one was
        created. A failed, refused or cancelled read, or an output that cannot be written
        (the result becomes FAILED with the reason), leaves no file at `output`, creates no
        firmware and records no entry; the temporary file is always removed.
        JobOutcome.firmware_id is the new firmware, JobOutcome.saved_to the written file.
        BusyError while a job runs."""
        self._ensure_idle()
        record_id = new_id()
        # temp/ in the GUI (paths.prepare), temp/cli-<pid>/ on the command line
        # (paths.cli_temp): either way clear_temp() leaves it alone while the job runs
        temp_file = Path(tempfile.gettempdir()) / f"read-{record_id}.bin"
        plan = build_read_plan(
            port.device, port.connection, str(temp_file), address=address, size=size, baud=baud
        )
        self._start_other(
            JobKind.READ_FLASH,
            port,
            listener,
            plan,
            record_id=record_id,
            target=(project_id, device),
            output=output,
            import_firmware=import_firmware,
        )

    def cancel(self) -> None:
        """Kill the running job's worker; the job then finishes as CANCELLED. No effect
        when idle."""
        job = self._job
        if job is None:
            return
        job.cancel_requested = True
        if job.handle is not None:
            job.handle.cancel()

    # ---- running a job ----------------------------------------------------------------

    def _ensure_idle(self) -> None:
        if self._job is not None:
            raise BusyError("a job is already running")

    def _open_job(
        self,
        port: PortInfo,
        segment_id: str,
        kind: JobKind,
        firmware_id: str | None = None,
        **header: str,
    ) -> tuple[FileLock, LogSegment]:
        """Take the port lock of `port` without waiting, then open the job's log segment.
        PortBusyError (nothing opened) when another process holds the lock; the lock is
        released again if the segment cannot be opened. The lock file names the firmware
        the job flashes, for firmware_in_jobs()."""
        lock = FileLock(port_lock_path(self._ctx.paths, port.device))
        if not lock.acquire():
            raise PortBusyError(port.device)
        note = f"{firmware_id}{JOB_NOTE_SEPARATOR}{port.device}" if firmware_id else ""
        with contextlib.suppress(OSError):  # only other processes' edits are refused by it
            lock.write_note(note)
        try:
            segment = self._ctx.logs.open_segment(segment_id, kind, port=port.device, **header)
        except BaseException:
            lock.release()
            raise
        return lock, segment

    def _run(self, job: _Job, task: Task) -> None:
        self._job = job
        try:
            job.handle = self._start_job(
                task, lambda event: self._dispatch(lambda: self._handle(job, event))
            )
        except BaseException:
            try:
                job.segment.close()
            finally:
                job.port_lock.release()
                self._job = None
            raise
        if job.cancel_requested:  # cancel() came before the handle existed
            job.handle.cancel()

    def _handle(self, job: _Job, event: Event) -> None:
        if job.finished:
            return
        self._log(job, event)
        if isinstance(event, InfoEvent):
            job.info = event
            self._memory.record(job.port, event, self._clock())
        elif isinstance(event, CheckEvent) and event.level == CheckLevel.REFUSE:
            job.refusals.append(event.message)
        elif isinstance(event, EntryEvent) and event.status == EntryStatus.SKIPPED:
            job.skipped.add(event.entry_index)
        job.listener.on_event(event)
        if isinstance(event, ProgressEvent) and job.plan is not None:
            job.listener.on_progress(_progress(job.plan, event))
        elif isinstance(event, ProgressEvent) and isinstance(job.other, ReadPlan):
            percent = int(100 * min(event.cur / event.total, 1.0)) if event.total else 0
            job.listener.on_progress(JobProgress(0, 1, event.address, "flash", percent))
        if isinstance(event, ResultEvent | ErrorEvent):
            self._finish(job, event)

    def _finish(self, job: _Job, event: ResultEvent | ErrorEvent) -> None:
        """Record, settings and logs after the worker's result. Each step is guarded on its
        own: one failing (disk full, a file in use, the target project deleted) is reported
        in JobOutcome.problems and the others still run; the job always ends and
        on_finished is always called, so the window never stays busy."""
        job.finished = True
        result = result_from_event(event)
        message = event.message
        record_id: str | None = None
        dump_id: str | None = None
        saved = ""
        baud: int | None = None  # remembered for the port if the job ends OK; None: nothing
        problems: list[str] = []

        def attempt[T](step: str, run: Callable[[], T]) -> T | None:
            try:
                return run()
            except Exception as exc:  # reported in problems; the job still ends
                problems.append(f"{step}: {exc}")
                with contextlib.suppress(Exception):
                    job.segment.write(f"[error] {step} failed: {exc!r}")
                return None

        try:
            attempt("log", lambda: job.segment.write(f"[result] {result}: {message}"))
            if job.kind == JobKind.FLASH and job.plan is not None and job.firmware is not None:
                record_id = attempt("record", lambda: self._save_record(job, result, message))
                baud = job.plan.baud or 0
            elif job.other is not None:
                plan = job.other
                kept = _Kept()
                if isinstance(plan, ReadPlan):
                    found = attempt("read", lambda: self._keep_read(job, plan, result, message))
                    if found is None:  # the content is lost unless it was saved to a file
                        result, message = RecordResult.FAILED, f"read not kept: {problems[-1]}"
                    else:
                        result, message, kept = found
                        saved = kept.saved_to
                outcome = (result, message)
                record = attempt("record", lambda: self._save_other(job, *outcome, kept))
                record_id = record.id if record is not None else None
                dump_id = kept.dump.id if kept.dump is not None else None
                baud = (plan.baud or None) if isinstance(plan, ReadPlan) else None
            if result == RecordResult.OK and baud is not None and self._origin != "cli":
                attempt("settings", lambda: self._remember_baud(job.port, baud))
            attempt("log", job.segment.close)
            if job.kind != JobKind.IDENTIFY and job.info is not None and job.info.mac:
                mac = job.info.mac
                attempt("board log", lambda: self._ctx.logs.copy_to_board(job.segment, mac))
        finally:
            job.port_lock.release()  # the worker has ended: the port is free
            self._job = None
            job.listener.on_finished(
                JobOutcome(
                    kind=job.kind,
                    result=result,
                    message=message,
                    record_id=record_id,
                    log_file=job.segment.file_name,
                    segment_id=job.segment_id,
                    native_usb=not baud_adjustable(job.port),
                    firmware_id=dump_id,
                    saved_to=saved,
                    problems=tuple(problems),
                )
            )

    def _save_record(self, job: _Job, result: RecordResult, message: str) -> str:
        record = self._record(job, result, message)
        self._ctx.history.add(record)
        job.segment.write(
            f"[record] {record.id} {result}, {len(record.entries)} entries, {record.duration_ms} ms"
        )
        return record.id

    def _save_other(
        self, job: _Job, result: RecordResult, message: str, kept: "_Kept"
    ) -> FlashRecord:
        record = self._other_record(job, result, message, kept)
        self._ctx.history.add(record)
        job.segment.write(f"[record] {record.id} {result}, {record.duration_ms} ms")
        return record

    def _remember_baud(self, port: PortInfo, baud: int) -> None:
        if remember_baud(self._ctx.settings, port, baud):
            self._ctx.settings.save()

    def _start_other(
        self,
        kind: JobKind,
        port: PortInfo,
        listener: Listener,
        plan: ErasePlan | ReadPlan,
        *,
        record_id: str | None = None,
        target: tuple[str | None, str] = (None, ""),
        output: Path | None = None,
        import_firmware: bool = True,
    ) -> None:
        record_id = record_id or new_id()
        start = self._clock()
        lock, segment = self._open_job(port, record_id, kind)
        segment.write(f"$ {command_line(plan)}")
        job = _Job(kind, listener, port, segment, record_id, start, lock, other=plan, target=target)
        job.output, job.import_firmware = output, import_firmware
        self._run(job, plan)

    def _keep_read(
        self, job: _Job, plan: ReadPlan, result: RecordResult, message: str
    ) -> tuple[RecordResult, str, "_Kept"]:
        """Where the content of a finished read goes: the chosen file (written next to it
        first, then put in place, so a failure leaves no partial file), then with import
        the archive and a dump firmware. A file that cannot be written turns the result
        into FAILED. The temporary file in temp/ is always removed."""
        read = Path(plan.output)
        kept = _Kept()
        try:
            if result != RecordResult.OK or job.info is None:
                return result, message, kept
            data = read.read_bytes()
            name = job.output.name if job.output else ""
            if job.output is not None:
                try:
                    write_whole(job.output, data)
                except OSError as exc:
                    reason = f"{SAVE_FAILED} {job.output}: {exc.strerror or exc}"
                    job.segment.write(f"[error] {reason}")
                    return RecordResult.FAILED, reason, kept
                kept.saved_to = str(job.output)
                job.segment.write(f"[read] saved to {job.output}")
            if job.import_firmware:
                kept.dump = self._dump_firmware(job, plan, job.info, data)
                name = kept.dump.entries[0].name
            digest = hashlib.sha256(data).hexdigest()
            kept.entry = RecordEntry(name, plan.address, digest, len(data), "merged")
            return result, message, kept
        finally:
            read.unlink(missing_ok=True)

    def _other_record(
        self, job: _Job, result: RecordResult, message: str, kept: "_Kept"
    ) -> FlashRecord:
        """Record of an erase or read_flash job (what a read kept: see _keep_read())."""
        plan = job.other
        assert plan is not None
        return self._new_record(
            job,
            plan,
            result,
            message,
            operation=Operation.ERASE if job.kind == JobKind.ERASE else Operation.READ_FLASH,
            firmware=kept.dump,
            baud=plan.baud if isinstance(plan, ReadPlan) else None,
            entries=(kept.entry,) if kept.entry is not None else (),
        )

    def _dump_firmware(self, job: _Job, plan: ReadPlan, info: InfoEvent, data: bytes) -> Firmware:
        name = f"{info.chip} dump {job.start:%Y-%m-%d %H-%M}"
        archived = self._ctx.archive.add(
            data, original_name=f"{name}.bin", note=f"Read from {plan.port} at {plan.address:#x}"
        )
        project_id, device = job.target
        if project_id is not None and not self._project_exists(project_id):
            job.segment.write("[read] the target project is gone; kept as standalone firmware")
            project_id = None
        if project_id is None:
            dump = self._ctx.firmware.create(name)
        else:
            dump = self._ctx.projects.create_firmware(
                self._ctx.firmware, project_id, name, device=device
            )
        dump.notes = (
            f"Read from flash on {plan.port} ({info.chip} {info.revision}, MAC {info.mac}). "
            "May contain Wi-Fi credentials and other secrets stored in NVS."
        )
        dump.entries = [
            Entry(
                id=new_id(),
                name=f"{dump.name}.bin",
                file=archive_ref(archived.sha256),
                sha256=archived.sha256,
                size=len(data),
                kind=EntryKind.MERGED,
                address=plan.address,
                auto_address=plan.address,
                address_source=AddressSource.AUTO,
                from_dump=True,
                chip=info.chip,
            )
        ]
        self._ctx.firmware.save(dump)
        return dump

    def _record(self, job: _Job, result: RecordResult, message: str) -> FlashRecord:
        plan, firmware = job.plan, job.firmware
        assert plan is not None and firmware is not None
        return self._new_record(
            job,
            plan,
            result,
            message,
            operation=Operation.FLASH,
            firmware=firmware,
            baud=plan.baud,
            version_id=job.version_id,
            entries=tuple(
                RecordEntry(
                    e.name,
                    e.address,
                    e.sha256,
                    e.size,
                    job.kinds.get((e.address, e.name), ""),
                    i in job.skipped,
                )
                for i, e in enumerate(plan.entries)
            ),
        )

    def _new_record(
        self,
        job: _Job,
        plan: FlashPlan | ErasePlan | ReadPlan,
        result: RecordResult,
        message: str,
        *,
        operation: Operation,
        firmware: Firmware | None,
        baud: int | None,
        entries: tuple[RecordEntry, ...],
        version_id: str | None = None,
    ) -> FlashRecord:
        """The record of a finished job; without `firmware` its project and firmware fields
        are empty. The chip fields come from the job's InfoEvent, if one arrived."""
        info = job.info
        refused = result == RecordResult.REFUSED
        return FlashRecord(
            id=job.segment_id,
            operation=operation,
            timestamp=job.start.isoformat(timespec="seconds"),
            result=result,
            project_id=firmware.project_id if firmware else None,
            project_name=self._project_name(firmware.project_id) if firmware else "",
            firmware_id=firmware.id if firmware else None,
            firmware_name=firmware.name if firmware else "",
            device=firmware.device if firmware else "",
            port=plan.port,
            baud=baud,
            connection_type=plan.connection.value,
            reset_before=plan.before,
            reset_after=plan.after,
            chip_detected=info.chip if info else None,
            chip_revision=info.revision if info else None,
            mac=info.mac if info and info.mac else None,
            flash_size_detected=info.flash_size if info else None,
            entries=entries,
            refuse_reason=("; ".join(job.refusals) or message) if refused else None,
            duration_ms=int((self._clock() - job.start).total_seconds() * 1000),
            esptool_version=esptool.__version__,
            command=command_line(plan),
            log_file=job.segment.file_name,
            origin=self._origin,
            version_id=version_id,
        )

    def _log(self, job: _Job, event: Event) -> None:
        segment = job.segment
        if isinstance(event, LogEvent):
            if event.level != LogLevel.STAGE:
                prefix = "" if event.level == LogLevel.INFO else f"[{event.level}] "
                segment.write(prefix + event.text)
        elif isinstance(event, CheckEvent):
            segment.write(f"[check {event.level}] {event.name}: {event.message}")
        elif isinstance(event, InfoEvent):
            segment.write(
                f"[chip] {event.chip} {event.revision}, MAC {event.mac or '-'}, "
                f"flash {event.flash_size or '-'}"
            )
        elif isinstance(event, EntryEvent):
            segment.write(f"[entry] {event.address:#x} {event.status}")
        elif isinstance(event, ErrorEvent):
            segment.write(f"[error] {event.message}")
            if event.details:
                segment.write(event.details.rstrip("\n"))

    def _project_name(self, project_id: str | None) -> str:
        if project_id is None:
            return ""
        try:
            return self._ctx.projects.get(project_id).name
        except KeyError:
            return ""

    def _project_exists(self, project_id: str) -> bool:
        try:
            self._ctx.projects.get(project_id)
        except KeyError:
            return False
        return True


@dataclass
class _Kept:
    """What a finished read_flash left behind."""

    saved_to: str = ""
    dump: Firmware | None = None
    entry: RecordEntry | None = None


def _progress(plan: FlashPlan, event: ProgressEvent) -> JobProgress:
    count = len(plan.entries)
    index = min(max(event.entry_index, 0), count - 1) if count else 0
    fraction = event.cur / event.total if event.total else 0.0
    percent = int(100 * (index + min(fraction, 1.0)) / count) if count else 0
    name = plan.entries[index].name if count else ""
    return JobProgress(index, count, event.address, name, max(0, min(percent, 100)))
