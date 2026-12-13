"""app/operations: identify, flash, erase and read-flash jobs with a fake worker process.

The fake worker is `python -c` printing protocol lines, started through the real runner.
`dispatch` queues each callable and the test thread runs the queue, as the Qt adapter
does on the main thread; every wait has a timeout.
"""

import dataclasses
import datetime
import hashlib
import queue
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
from app_testkit import (
    BRIDGE,
    JTAG,
    MAC,
    Clock,
    build_files,
    entry_ids_under,
    fixed_firmware,
    flip_last_byte,
    idf_project,
    info,
    multi_chip_firmware,
)

from embr.app import versions as app_versions
from embr.app.chips import entry_chip
from embr.app.context import AppContext
from embr.app.flashplan import PlanError
from embr.app.identify import IdentifyMemory
from embr.app.library import Library
from embr.app.operations import (
    BusyError,
    JobKind,
    JobOutcome,
    JobProgress,
    Operations,
    PortBusyError,
    firmware_in_jobs,
    same_as_latest_version,
)
from embr.app.tracking import BuildChangedError, Tracker
from embr.app.versions import BuildVersions
from embr.core.firmware.kinds import EntryKind
from embr.core.firmware.model import FlashParams, Source
from embr.core.flasher import runner
from embr.core.flasher.checks import CHIP, SECURITY, CheckLevel
from embr.core.flasher.plan import ErasePlan, FlashPlan, IdentifyPlan, ReadPlan
from embr.core.flasher.protocol import (
    CheckEvent,
    EntryEvent,
    EntryStatus,
    ErrorEvent,
    Event,
    ProgressEvent,
    ResultEvent,
    ResultStatus,
    Task,
    encode_event,
)
from embr.core.history import Operation, RecordResult
from embr.core.logs import BOARDS_FOLDER, HEADER_PREFIX, LogBook
from embr.core.serial import BAUD_SECTION, PortInfo
from embr.core.storage.lock import FileLock, is_locked
from embr.core.storage.paths import port_lock_path
from embr.core.storage.settings import Settings
from embr.core.versions import Origin, Version

TIMEOUT = 30.0
HELLO = build_files("esp32s3_hello")
INFO = info("esp32s3", 0, 2)
WRITTEN, SKIPPED = EntryStatus.WRITTEN, EntryStatus.SKIPPED
FLASH_OK: list[Event] = [
    INFO,
    CheckEvent(CHIP, CheckLevel.PASS, "chip esp32s3"),
    EntryEvent(0, 0x0, WRITTEN),
    EntryEvent(1, 0x8000, SKIPPED),
    EntryEvent(2, 0x10000, WRITTEN),
    ResultEvent(ResultStatus.OK, "done"),
]


class FakeWorker:
    """StartJob that runs a script printing `events`, then sleeping `sleep` seconds."""

    def __init__(self, events: Sequence[Event] = (), sleep: float = 0.0) -> None:
        lines = [encode_event(e) for e in events]
        self.script = (
            f"import time\nfor line in {lines!r}:\n    print(line, flush=True)\n"
            f"time.sleep({sleep})\n"
        )
        self.tasks: list[Task] = []

    def __call__(self, task: Task, on_event: Callable[[Event], None]) -> runner.JobHandle:
        self.tasks.append(task)
        return runner.start(task, on_event, command=[sys.executable, "-c", self.script])


class DumpWorker(FakeWorker):
    """FakeWorker that also writes `data` to the read plan's output, as the worker does."""

    def __init__(self, events: Sequence[Event], data: bytes) -> None:
        super().__init__(events)
        self.data = data

    def __call__(self, task: Task, on_event: Callable[[Event], None]) -> runner.JobHandle:
        if isinstance(task, ReadPlan):
            Path(task.output).write_bytes(self.data)
        return super().__call__(task, on_event)


class Recorder:
    def __init__(self) -> None:
        self.events: list[Event] = []
        self.progress: list[JobProgress] = []
        self.outcomes: list[JobOutcome] = []

    def on_event(self, event: Event) -> None:
        self.events.append(event)

    def on_progress(self, progress: JobProgress) -> None:
        self.progress.append(progress)

    def on_finished(self, outcome: JobOutcome) -> None:
        self.outcomes.append(outcome)


class Pump:
    def __init__(self) -> None:
        self.queue: queue.Queue[Callable[[], None]] = queue.Queue()

    def dispatch(self, call: Callable[[], None]) -> None:
        self.queue.put(call)

    def until_finished(self, recorder: Recorder) -> JobOutcome:
        deadline = time.monotonic() + TIMEOUT
        while not recorder.outcomes:
            remaining = deadline - time.monotonic()
            try:
                call = self.queue.get(timeout=max(remaining, 0.01))
            except queue.Empty:
                pytest.fail("the job did not finish")
            call()
        (outcome,) = recorder.outcomes
        return outcome


class Setup:
    def __init__(
        self,
        context: AppContext,
        worker: FakeWorker,
        clock: Callable[[], datetime.datetime] = datetime.datetime.now,
        origin: str = "gui",
    ) -> None:
        self.context = context
        self.worker = worker
        self.memory = IdentifyMemory()
        self.pump = Pump()
        self.recorder = Recorder()
        self.ops = Operations(
            context, self.memory, self.pump.dispatch, start_job=worker, clock=clock, origin=origin
        )

    def flash(
        self, firmware_id: str, port: PortInfo = BRIDGE, baud: int | None = 921600
    ) -> JobOutcome:
        self.ops.flash(firmware_id, port, baud, self.recorder)
        return self.pump.until_finished(self.recorder)


def test_identify_updates_memory_and_logs_without_a_record(context: AppContext) -> None:
    setup = Setup(context, FakeWorker([INFO, ResultEvent(ResultStatus.OK, "identified")]))
    setup.ops.identify(BRIDGE, setup.recorder)
    outcome = setup.pump.until_finished(setup.recorder)

    assert isinstance(setup.worker.tasks[0], IdentifyPlan)
    assert (outcome.kind, outcome.result, outcome.record_id) == (
        JobKind.IDENTIFY,
        RecordResult.OK,
        None,
    )
    assert context.history.query() == []
    snapshot = setup.memory.snapshot
    assert snapshot is not None
    assert (snapshot.port, snapshot.info) == (BRIDGE, INFO)
    assert context.logs.find_segment(outcome.log_file, outcome.segment_id) is not None
    assert not setup.ops.busy


def test_flash_ok_writes_one_record(library: Library, context: AppContext) -> None:
    firmware = fixed_firmware(library, HELLO)
    setup = Setup(context, FakeWorker(FLASH_OK))
    outcome = setup.flash(firmware.id)

    (record,) = context.history.query()
    assert (record.operation, record.result) == (Operation.FLASH, RecordResult.OK)
    assert record.id == outcome.record_id == outcome.segment_id
    assert (record.firmware_id, record.port, record.baud) == (firmware.id, "COM3", 921600)
    assert [(e.address, e.skipped) for e in record.entries] == [
        (0x0, False),
        (0x8000, True),
        (0x10000, False),
    ]
    assert (record.chip_detected, record.mac) == ("esp32s3", MAC)
    assert record.log_file == outcome.log_file
    assert record.origin == "gui"
    assert context.logs.find_segment(record.log_file, record.id) is not None
    snapshot = setup.memory.snapshot
    assert snapshot is not None and snapshot.info == INFO
    saved = Settings(context.paths.settings, context.paths.backup)
    assert saved.get(BAUD_SECTION, "10c4:ea60") == "921600"
    assert not outcome.native_usb


def test_a_cli_job_records_its_origin_and_never_saves_settings(
    library: Library, context: AppContext
) -> None:
    firmware = fixed_firmware(library, HELLO)
    cli = dataclasses.replace(context, logs=LogBook(context.paths.logs, suffix="cli"))
    settings_before = (
        context.paths.settings.read_bytes() if context.paths.settings.exists() else None
    )
    outcome = Setup(cli, FakeWorker(FLASH_OK), origin="cli").flash(firmware.id)

    assert outcome.result == RecordResult.OK
    (record,) = context.history.query()
    assert record.origin == "cli"
    assert record.log_file.endswith(".cli.log")
    assert context.logs.find_segment(record.log_file, record.id) is not None
    # an OK flash over a bridge remembers the baud in the GUI; never from the command line
    assert context.settings.keys(BAUD_SECTION) == []
    after = context.paths.settings.read_bytes() if context.paths.settings.exists() else None
    assert after == settings_before


def test_flash_on_usb_serial_jtag_does_not_remember_baud(
    library: Library, context: AppContext
) -> None:
    firmware = fixed_firmware(library, HELLO)
    outcome = Setup(context, FakeWorker(FLASH_OK)).flash(firmware.id, JTAG, None)

    assert outcome.result == RecordResult.OK
    assert outcome.native_usb
    (record,) = context.history.query()
    assert record.baud is None
    assert context.settings.keys(BAUD_SECTION) == []


@pytest.mark.parametrize(
    ("events", "result", "reason"),
    [
        ([INFO, ErrorEvent("connection lost", "trace")], RecordResult.FAILED, None),
        (
            [
                info("esp32c3", 0, 4),
                CheckEvent(CHIP, CheckLevel.REFUSE, "chip mismatch (board: esp32c3)"),
                ResultEvent(ResultStatus.REFUSED, "refused"),
            ],
            RecordResult.REFUSED,
            "chip mismatch (board: esp32c3)",
        ),
    ],
    ids=["error", "refused"],
)
def test_flash_failure_is_recorded(
    library: Library,
    context: AppContext,
    events: list[Event],
    result: RecordResult,
    reason: str | None,
) -> None:
    firmware = fixed_firmware(library, HELLO)
    outcome = Setup(context, FakeWorker(events)).flash(firmware.id)

    (record,) = context.history.query()
    assert outcome.result == record.result == result
    if reason is not None:
        assert reason in (record.refuse_reason or "")


def test_second_job_is_busy_and_cancel_records_cancelled(
    library: Library, context: AppContext
) -> None:
    firmware = fixed_firmware(library, HELLO)
    setup = Setup(context, FakeWorker(sleep=60))
    setup.ops.flash(firmware.id, BRIDGE, None, setup.recorder)
    try:
        assert setup.ops.busy
        assert setup.ops.running_firmware_id == firmware.id
        with pytest.raises(BusyError):
            setup.ops.identify(BRIDGE, Recorder())
    finally:
        setup.ops.cancel()
    outcome = setup.pump.until_finished(setup.recorder)

    assert outcome.result == RecordResult.CANCELLED
    (record,) = context.history.query()
    assert record.result == RecordResult.CANCELLED
    assert len(setup.worker.tasks) == 1


def test_no_job_starts_on_a_port_another_process_uses(
    library: Library, context: AppContext
) -> None:
    firmware = fixed_firmware(library, HELLO)
    setup = Setup(context, FakeWorker(FLASH_OK))
    starts: dict[str, Callable[[], None]] = {
        "identify": lambda: setup.ops.identify(BRIDGE, setup.recorder),
        "flash": lambda: setup.ops.flash(firmware.id, BRIDGE, None, setup.recorder),
        "erase": lambda: setup.ops.erase(BRIDGE, setup.recorder),
        "read": lambda: setup.ops.read_flash(BRIDGE, None, setup.recorder),
    }
    # FileLock refuses a second holder in the same process too: stands in for the GUI or
    # the command line running a job on COM3
    with FileLock(port_lock_path(context.paths, "COM3")) as held:
        assert held
        for name, start in starts.items():
            with pytest.raises(PortBusyError) as raised:
                start()
            assert raised.value.device == "COM3", name
            assert isinstance(raised.value, BusyError)
            assert not setup.ops.busy
    assert setup.worker.tasks == []
    assert context.history.query() == []
    assert not list(context.paths.logs.glob("*.log"))  # no log segment either


@pytest.mark.parametrize("ending", ["ok", "error", "cancel", "start fails"])
def test_the_port_lock_is_released_however_the_job_ends(context: AppContext, ending: str) -> None:
    events = {
        "ok": [INFO, ResultEvent(ResultStatus.OK, "identified")],
        "error": [ErrorEvent("no serial data", "trace")],
    }
    worker = FakeWorker(events.get(ending, ()), sleep=60 if ending == "cancel" else 0)
    setup = Setup(context, worker)
    lock_path = port_lock_path(context.paths, BRIDGE.device)
    if ending == "start fails":

        def broken(task: Task, on_event: Callable[[Event], None]) -> runner.JobHandle:
            raise OSError("cannot start the worker")

        setup.ops = Operations(context, setup.memory, setup.pump.dispatch, start_job=broken)
        with pytest.raises(OSError):
            setup.ops.identify(BRIDGE, setup.recorder)
    else:
        setup.ops.identify(BRIDGE, setup.recorder)
        assert is_locked(lock_path)  # held for the whole job
        if ending == "cancel":
            setup.ops.cancel()
        setup.pump.until_finished(setup.recorder)
    assert not setup.ops.busy
    assert not is_locked(lock_path)


def test_the_port_lock_names_the_firmware_being_flashed(
    library: Library, context: AppContext
) -> None:
    firmware = fixed_firmware(library, HELLO)
    setup = Setup(context, FakeWorker(sleep=60))
    setup.ops.identify(BRIDGE, setup.recorder)
    assert firmware_in_jobs(context.paths) == {}  # no firmware in an identify job
    setup.ops.cancel()
    setup.pump.until_finished(setup.recorder)
    setup = Setup(context, FakeWorker(sleep=60))  # a recorder of its own for the outcome
    setup.ops.flash(firmware.id, BRIDGE, 921600, setup.recorder)
    assert firmware_in_jobs(context.paths) == {firmware.id: "COM3"}
    setup.ops.cancel()
    setup.pump.until_finished(setup.recorder)
    assert firmware_in_jobs(context.paths) == {}  # the note stays; the lock is released


def test_jobs_on_two_ports_run_at_once(context: AppContext) -> None:
    other = dataclasses.replace(BRIDGE, device="COM250")
    first, second = (Setup(context, FakeWorker(sleep=60)) for _ in range(2))
    first.ops.identify(BRIDGE, first.recorder)
    try:
        second.ops.identify(other, second.recorder)
        try:
            assert first.ops.busy and second.ops.busy
            with pytest.raises(PortBusyError):  # the same port stays one job at a time
                Setup(context, FakeWorker()).ops.identify(BRIDGE, Recorder())
        finally:
            second.ops.cancel()
        second.pump.until_finished(second.recorder)
    finally:
        first.ops.cancel()
    first.pump.until_finished(first.recorder)
    assert not is_locked(port_lock_path(context.paths, "COM250"))


def test_progress_is_weighted_by_entry_count(library: Library, context: AppContext) -> None:
    firmware = fixed_firmware(library, HELLO)
    events: list[Event] = [
        INFO,
        ProgressEvent(0, 0x0, 100, 100, "w"),
        ProgressEvent(1, 0x8000, 50, 100, "w"),
        ProgressEvent(2, 0x10000, 100, 100, "w"),
        ResultEvent(ResultStatus.OK, "done"),
    ]
    setup = Setup(context, FakeWorker(events))
    setup.flash(firmware.id)

    progress = setup.recorder.progress
    percents = [p.percent for p in progress]
    assert percents == sorted(percents)
    assert {p.percent for p in progress if p.entry_index == 1} == {50}
    assert percents[-1] == 100
    assert {p.entry_count for p in progress} == {3}


def test_firmware_without_chip_needs_identification(
    library: Library, context: AppContext, tmp_path: Path
) -> None:
    data = tmp_path / "data.bin"
    data.write_bytes(b"\x01" * 64)
    firmware = library.create_firmware("data")
    library.add_attachment(firmware.id, data, address=0x100000)
    setup = Setup(context, FakeWorker(FLASH_OK))

    with pytest.raises(PlanError):
        setup.ops.flash(firmware.id, BRIDGE, None, setup.recorder)
    assert setup.worker.tasks == []
    assert context.history.query() == []
    assert not setup.ops.busy


def test_flash_refuses_a_firmware_that_differs_from_the_shown_one(
    library: Library, context: AppContext
) -> None:
    firmware = fixed_firmware(library, HELLO)
    setup = Setup(context, FakeWorker(FLASH_OK))
    with pytest.raises(BuildChangedError):
        setup.ops.flash(firmware.id, BRIDGE, None, setup.recorder, shown_digest="0" * 16)
    assert setup.worker.tasks == []
    assert context.history.query() == []
    assert not setup.ops.busy


def _no_git(*_args: object, **_kwargs: object) -> None:
    return None


def _stored_version(
    context: AppContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[BuildVersions, Version]:
    """A tracked IDF build backed up once (git not asked)."""
    monkeypatch.setattr(app_versions.vcs, "read_state", _no_git)
    tracker = Tracker(context, clock=Clock())
    versions = BuildVersions(context, tracker)
    library = Library(context, tracker, versions)
    firmware = library.import_idf(idf_project("esp32s3_hello", tmp_path / "hello"))
    return versions, versions.backup(firmware.id, origin=Origin.MANUAL)


def test_flashing_a_version_records_it(
    context: AppContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    versions, version = _stored_version(context, tmp_path, monkeypatch)
    setup = Setup(context, FakeWorker(FLASH_OK))
    setup.ops.flash_firmware(
        versions.as_firmware(version), BRIDGE, 921600, setup.recorder, version_id=version.id
    )
    assert setup.ops.running_firmware_id == version.firmware_id
    outcome = setup.pump.until_finished(setup.recorder)

    (record,) = context.history.query()
    assert outcome.result == RecordResult.OK
    assert (record.version_id, record.firmware_id) == (version.id, version.firmware_id)
    (plan,) = setup.worker.tasks
    assert isinstance(plan, FlashPlan)
    archive = context.paths.archive
    assert [Path(e.path) for e in plan.entries] == [
        archive / f"{e.sha256}.bin" for e in version.entries
    ]


def test_flashing_a_build_backed_up_already_counts_for_its_version(
    library: Library, context: AppContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Back up, then flash the current build: the record names the version with the same
    content, so the version shows as flashed and the automatic clean-up keeps it. A build
    no version holds, and a fixed firmware, record none."""
    versions, version = _stored_version(context, tmp_path, monkeypatch)
    setup = Setup(context, FakeWorker(FLASH_OK))
    setup.flash(version.firmware_id)
    (record,) = context.history.query()
    assert record.version_id == version.id
    assert list(context.versions.flash_counts(version.firmware_id)) == [version.id]

    other = versions.as_firmware(version)
    other.entries[0].sha256 = "0" * 64  # content no version holds
    assert same_as_latest_version(context, other) is None
    fixed = fixed_firmware(library, HELLO)
    Setup(context, FakeWorker(FLASH_OK)).flash(fixed.id)
    (fixed_record,) = [r for r in context.history.query() if r.firmware_id == fixed.id]
    assert fixed_record.version_id is None


def test_flashing_a_version_with_a_changed_archive_file_is_refused(
    context: AppContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    versions, version = _stored_version(context, tmp_path, monkeypatch)
    app = next(e for e in version.entries if e.kind == EntryKind.APP.value)
    flip_last_byte(context.paths.archive / f"{app.sha256}.bin")
    setup = Setup(context, FakeWorker(FLASH_OK))
    with pytest.raises(PlanError, match="changed"):
        setup.ops.flash_firmware(versions.as_firmware(version), BRIDGE, None, setup.recorder)
    assert setup.worker.tasks == []
    assert context.history.query() == []
    assert not setup.ops.busy


def test_erase_writes_a_record_without_firmware(context: AppContext) -> None:
    setup = Setup(context, FakeWorker([INFO, ResultEvent(ResultStatus.OK, "erased")]))
    setup.ops.erase(BRIDGE, setup.recorder)
    outcome = setup.pump.until_finished(setup.recorder)

    assert isinstance(setup.worker.tasks[0], ErasePlan)
    (record,) = context.history.query()
    assert (outcome.kind, outcome.record_id) == (JobKind.ERASE, record.id)
    assert (record.operation, record.result, record.entries) == (
        Operation.ERASE,
        RecordResult.OK,
        (),
    )
    assert (record.firmware_id, record.project_id) == (None, None)
    assert (record.chip_detected, record.mac) == ("esp32s3", MAC)
    assert "erase-flash" in record.command


def test_read_flash_creates_a_dump_firmware(library: Library, context: AppContext) -> None:
    project = library.create_project("p")
    data = bytes(range(256)) * 16
    sha = hashlib.sha256(data).hexdigest()
    events: list[Event] = [
        INFO,
        ProgressEvent(0, 0x0, len(data), len(data), "r"),
        ResultEvent(ResultStatus.OK, f"{len(data)} bytes read"),
    ]
    start = datetime.datetime(2026, 1, 2, 3, 4)
    setup = Setup(context, DumpWorker(events, data), clock=lambda: start)
    setup.ops.read_flash(
        BRIDGE, 921600, setup.recorder, size=len(data), project_id=project.id, device="board"
    )
    outcome = setup.pump.until_finished(setup.recorder)

    (task,) = setup.worker.tasks
    assert isinstance(task, ReadPlan) and (task.address, task.size) == (0x0, len(data))
    assert Path(task.output).resolve().is_relative_to(context.paths.temp.resolve())
    assert outcome.firmware_id is not None
    firmware = library.firmware(outcome.firmware_id)
    assert (firmware.name, firmware.source) == ("esp32s3 dump 2026-01-02 03-04", Source.MANUAL)
    assert (firmware.project_id, firmware.device, firmware.flash) == (
        project.id,
        "board",
        FlashParams(),
    )
    assert firmware.notes  # warns that a dump may contain credentials
    (entry,) = firmware.entries
    assert (entry.kind, entry.address, entry.file, entry.size) == (
        EntryKind.MERGED,
        0x0,
        f"archive:{sha}",
        len(data),
    )
    assert entry.enabled and entry.from_dump and context.archive.has(sha)
    assert entry_chip(context, firmware, entry) == "esp32s3"  # the identified chip

    (record,) = context.history.query()
    assert (record.operation, record.result, record.firmware_id) == (
        Operation.READ_FLASH,
        RecordResult.OK,
        firmware.id,
    )
    assert [(e.address, e.size, e.sha256, e.kind) for e in record.entries] == [
        (0x0, len(data), sha, "merged")
    ]


def test_refused_read_creates_no_firmware(context: AppContext) -> None:
    events: list[Event] = [
        INFO,
        CheckEvent(SECURITY, CheckLevel.REFUSE, "secure download mode"),
        ResultEvent(ResultStatus.REFUSED, "refused"),
    ]
    setup = Setup(context, FakeWorker(events))
    setup.ops.read_flash(BRIDGE, None, setup.recorder)
    outcome = setup.pump.until_finished(setup.recorder)

    assert (outcome.kind, outcome.result, outcome.firmware_id) == (
        JobKind.READ_FLASH,
        RecordResult.REFUSED,
        None,
    )
    assert context.firmware.all() == []
    (record,) = context.history.query()
    assert (record.operation, record.entries, record.firmware_id) == (
        Operation.READ_FLASH,
        (),
        None,
    )


DUMP = bytes(range(256)) * 16
READ_OK: list[Event] = [INFO, ResultEvent(ResultStatus.OK, f"{len(DUMP)} bytes read")]


@pytest.mark.parametrize("import_firmware", [True, False])
def test_read_flash_writes_the_chosen_file(
    context: AppContext, tmp_path: Path, import_firmware: bool
) -> None:
    output = tmp_path / "dumps" / "board.bin"
    output.parent.mkdir()
    output.write_bytes(b"older dump")  # replaced
    setup = Setup(context, DumpWorker(READ_OK, DUMP))
    setup.ops.read_flash(
        BRIDGE, None, setup.recorder, size=len(DUMP), output=output, import_firmware=import_firmware
    )
    outcome = setup.pump.until_finished(setup.recorder)

    assert outcome.result == RecordResult.OK
    assert output.read_bytes() == DUMP and Path(outcome.saved_to) == output
    assert list(context.paths.temp.glob("read-*")) == []
    sha = hashlib.sha256(DUMP).hexdigest()
    (record,) = context.history.query()
    assert [(e.size, e.sha256) for e in record.entries] == [(len(DUMP), sha)]
    assert record.firmware_id == outcome.firmware_id
    if import_firmware:
        assert outcome.firmware_id is not None and context.archive.has(sha)
    else:
        assert (outcome.firmware_id, context.firmware.all()) == (None, [])
        assert not context.archive.has(sha)


@pytest.mark.parametrize("case", ["read_failed", "output_unwritable"])
def test_failed_read_leaves_no_file(context: AppContext, tmp_path: Path, case: str) -> None:
    if case == "read_failed":
        events: list[Event] = [INFO, ErrorEvent("connection lost", "trace")]
        output = tmp_path / "board.bin"
    else:
        events = READ_OK
        (tmp_path / "taken").write_bytes(b"a file, not a folder")
        output = tmp_path / "taken" / "board.bin"
    setup = Setup(context, DumpWorker(events, DUMP))
    setup.ops.read_flash(BRIDGE, None, setup.recorder, size=len(DUMP), output=output)
    outcome = setup.pump.until_finished(setup.recorder)

    assert (outcome.result, outcome.firmware_id) == (RecordResult.FAILED, None)
    assert outcome.message
    assert not output.exists()
    assert context.firmware.all() == []
    assert list(context.paths.temp.glob("read-*")) == []
    (record,) = context.history.query()
    assert (record.result, record.entries) == (RecordResult.FAILED, ())


def test_flash_writes_only_the_identified_chips_entries(
    context: AppContext, tmp_path: Path
) -> None:
    firmware = multi_chip_firmware(context, tmp_path)
    before = context.firmware.get(firmware.id)
    board = info("esp32p4", 1, 0)
    setup = Setup(context, FakeWorker([board, ResultEvent(ResultStatus.OK, "done")]))
    setup.memory.record(BRIDGE, board, datetime.datetime.now())

    assert setup.flash(firmware.id).result == RecordResult.OK
    (plan,) = setup.worker.tasks
    assert isinstance(plan, FlashPlan) and plan.chip == "esp32p4"
    p4 = entry_ids_under(before, tmp_path / "p4")
    p4_files = {Path(e.file.removeprefix("path:")) for e in before.entries if e.id in p4}
    assert {Path(e.path) for e in plan.entries} == p4_files
    assert context.firmware.get(firmware.id) == before  # the chip is not written back


def _log_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize("kind", [JobKind.FLASH, JobKind.ERASE, JobKind.READ_FLASH])
def test_job_with_a_mac_copies_its_segment_to_the_board_log(
    library: Library, context: AppContext, kind: JobKind
) -> None:
    ok: list[Event] = [INFO, ResultEvent(ResultStatus.OK, "done")]
    setup = Setup(context, DumpWorker(FLASH_OK if kind is JobKind.FLASH else ok, b"\xff" * 16))
    if kind is JobKind.FLASH:
        setup.ops.flash(fixed_firmware(library, HELLO).id, BRIDGE, None, setup.recorder)
    elif kind is JobKind.ERASE:
        setup.ops.erase(BRIDGE, setup.recorder)
    else:
        setup.ops.read_flash(BRIDGE, None, setup.recorder, size=16)
    outcome = setup.pump.until_finished(setup.recorder)

    daily = _log_lines(context.paths.logs / outcome.log_file)
    assert daily[0].startswith(f"{HEADER_PREFIX}{outcome.segment_id} ")
    assert _log_lines(context.logs.board_log_path(MAC)) == daily  # the finished segment


def test_identify_with_a_mac_writes_no_board_log(context: AppContext) -> None:
    setup = Setup(context, FakeWorker([INFO, ResultEvent(ResultStatus.OK, "identified")]))
    setup.ops.identify(BRIDGE, setup.recorder)
    outcome = setup.pump.until_finished(setup.recorder)

    assert context.logs.find_segment(outcome.log_file, outcome.segment_id) is not None
    assert not (context.paths.logs / BOARDS_FOLDER).exists()


def test_job_without_a_mac_stays_in_the_daily_log(library: Library, context: AppContext) -> None:
    firmware = fixed_firmware(library, HELLO)
    outcome = Setup(context, FakeWorker([ErrorEvent("no serial data", "trace")])).flash(firmware.id)

    assert outcome.result == RecordResult.FAILED
    assert context.logs.find_segment(outcome.log_file, outcome.segment_id) is not None
    assert not (context.paths.logs / BOARDS_FOLDER).exists()


def _fail(*_args: object, **_kwargs: object) -> None:
    raise OSError("disk full")


def test_a_record_that_cannot_be_saved_still_ends_the_job(
    library: Library, context: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    firmware = fixed_firmware(library, HELLO)
    setup = Setup(context, FakeWorker(FLASH_OK))
    monkeypatch.setattr(context.history, "add", _fail)
    outcome = setup.flash(firmware.id)

    assert (outcome.result, outcome.record_id) == (RecordResult.OK, None)  # what the board did
    assert outcome.problems == ("record: disk full",)
    assert not setup.ops.busy
    assert _log_lines(context.logs.board_log_path(MAC))  # the later steps still ran


def test_a_read_that_cannot_be_kept_fails_and_is_recorded(
    context: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = b"\xa5" * 64
    events: list[Event] = [INFO, ResultEvent(ResultStatus.OK, f"{len(data)} bytes read")]
    setup = Setup(context, DumpWorker(events, data))
    monkeypatch.setattr(context.archive, "add", _fail)
    setup.ops.read_flash(BRIDGE, None, setup.recorder, size=len(data))
    outcome = setup.pump.until_finished(setup.recorder)

    assert (outcome.result, outcome.firmware_id) == (RecordResult.FAILED, None)
    assert outcome.problems == ("read: disk full",)
    (record,) = context.history.query()
    assert (record.id, record.result) == (outcome.record_id, RecordResult.FAILED)
    assert not setup.ops.busy


def test_a_read_into_a_project_deleted_meanwhile_is_kept_standalone(
    library: Library, context: AppContext
) -> None:
    project = library.create_project("p")
    data = b"\x5a" * 64
    events: list[Event] = [INFO, ResultEvent(ResultStatus.OK, f"{len(data)} bytes read")]
    setup = Setup(context, DumpWorker(events, data))
    setup.ops.read_flash(BRIDGE, None, setup.recorder, size=len(data), project_id=project.id)
    library.delete_project(project.id)  # before the result is handled
    outcome = setup.pump.until_finished(setup.recorder)

    assert (outcome.result, outcome.problems) == (RecordResult.OK, ())
    assert outcome.firmware_id is not None
    assert library.firmware(outcome.firmware_id).project_id is None
