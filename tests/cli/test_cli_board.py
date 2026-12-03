"""embr-cli identify and flash with a stand-in worker: what is printed, the exit codes, the
records (origin "cli"), the port lock and Ctrl+C."""

import signal
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from cli_testkit import Ran, gui_data, idf_copy

from embr.app import versions as app_versions
from embr.app.context import open_context
from embr.cli import board, select
from embr.core.flasher import runner
from embr.core.flasher.checks import CHIP, CheckLevel, SecurityState
from embr.core.flasher.plan import ErasePlan, FlashPlan, IdentifyPlan
from embr.core.flasher.protocol import (
    CheckEvent,
    EntryEvent,
    EntryStatus,
    ErrorEvent,
    Event,
    InfoEvent,
    ResultEvent,
    ResultStatus,
    Task,
    encode_event,
)
from embr.core.history import FlashRecord, Operation, RecordResult
from embr.core.serial import ConnectionType, PortInfo
from embr.core.storage.lock import FileLock, is_locked
from embr.core.storage.paths import AppPaths, port_lock_path
from embr.core.versions import Origin

BRIDGE = PortInfo(
    "COM7", 0x1A86, 0x55D3, None, "USB-SERIAL CH343", ConnectionType.UART_BRIDGE, None
)
MAC = "aa:bb:cc:dd:ee:ff"
INFO = InfoEvent(
    chip="esp32s3",
    revision="v0.2",
    major=0,
    minor=2,
    mac=MAC,
    flash_size="2MB",
    security=SecurityState(False, False, False),
    in_download_mode=False,
)
IDENTIFIED: list[Event] = [INFO, ResultEvent(ResultStatus.OK, "identified")]
FLASHED: list[Event] = [
    INFO,
    CheckEvent(CHIP, CheckLevel.PASS, "chip esp32s3"),
    EntryEvent(0, 0x0, EntryStatus.WRITTEN),
    EntryEvent(1, 0x8000, EntryStatus.SKIPPED),
    EntryEvent(2, 0x10000, EntryStatus.WRITTEN),
    ResultEvent(ResultStatus.OK, "done"),
]


@dataclass
class Worker:
    """Stands in for the worker process: prints the events given for each kind of task."""

    flash: Sequence[Event] = field(default_factory=lambda: list(FLASHED))
    identify: Sequence[Event] = field(default_factory=lambda: list(IDENTIFIED))
    sleep: float = 0.0
    tasks: list[Task] = field(default_factory=lambda: list[Task]())


@pytest.fixture
def worker(monkeypatch: pytest.MonkeyPatch) -> Worker:
    stand_in = Worker()
    start = runner.start

    def fake(task: Task, on_event: Callable[[Event], None]) -> runner.JobHandle:
        stand_in.tasks.append(task)
        events = stand_in.identify if isinstance(task, IdentifyPlan) else stand_in.flash
        lines = [encode_event(e) for e in events]
        script = (
            f"import time\nfor line in {lines!r}:\n    print(line, flush=True)\n"
            f"time.sleep({stand_in.sleep})\n"
        )
        return start(task, on_event, command=[sys.executable, "-c", script])

    monkeypatch.setattr(runner, "start", fake)
    monkeypatch.setattr(select, "list_ports", lambda: [BRIDGE])

    def no_git(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(app_versions.vcs, "read_state", no_git)
    return stand_in


@pytest.fixture
def hello(root: AppPaths, tmp_path: Path) -> str:
    """The tracking firmware "hello" (standalone), following an ESP32-S3 ESP-IDF build."""
    build = idf_copy(tmp_path / "hello")
    with gui_data(root) as gui:
        return gui.library.import_idf(build, name="hello").id


def _records(root: AppPaths) -> list[FlashRecord]:
    context = open_context(root, cli=True)
    try:
        return list(context.history.query())
    finally:
        context.close()


def test_identify(run: Callable[..., Ran], root: AppPaths, worker: Worker) -> None:
    ran = run("identify", "--port", "COM7")
    assert ran.code == 0, ran.err
    assert ran.out.splitlines() == [
        "Port      COM7 (uart_bridge)",
        "Chip      esp32s3 v0.2",
        f"MAC       {MAC}",
        "Flash     2MB",
        "Security  secure boot off, flash encryption off, secure download mode off",
    ]
    data = run("identify", "--port", "COM7", "--json").json["data"]
    assert data == {
        "port": "COM7",
        "connection": "uart_bridge",
        "chip": "esp32s3",
        "revision": "v0.2",
        "mac": MAC,
        "flash_size": "2MB",
        "security": {
            "secure_boot": False,
            "flash_encryption": False,
            "secure_download_mode": False,
        },
        "in_download_mode": False,
    }
    assert _records(root) == []  # an identify writes no record
    assert [p.name.endswith(".cli.log") for p in root.logs.glob("*.log")] == [True]


def test_flash_the_current_build(
    run: Callable[..., Ran], root: AppPaths, worker: Worker, hello: str
) -> None:
    toml = (root.firmwares / f"{hello}.toml").read_bytes()
    settings = root.settings.read_bytes()  # as the GUI saved it
    ran = run("flash", "hello", "--port", "COM7")
    assert ran.code == 0, ran.err
    first, second = ran.out.splitlines()
    assert first.startswith(f"Flashed hello to COM7 (esp32s3 v0.2, {MAC}) in ")
    assert second.startswith("Record ") and second.endswith(".cli.log")
    (task,) = worker.tasks
    assert isinstance(task, FlashPlan) and not task.erase_all
    (record,) = _records(root)
    assert (record.origin, record.result, record.version_id) == ("cli", RecordResult.OK, None)
    data = run("flash", "hello", "--port", "COM7", "--json").json["data"]
    assert (data["firmware"], data["version"], data["chip"], data["mac"]) == (
        "hello",
        None,
        "esp32s3",
        MAC,
    )
    assert data["command"].startswith("esptool --chip esp32s3 -p COM7 ")
    assert [e["skipped"] for e in data["entries"]] == [False, True, False]
    assert data["log_file"].startswith("logs/") and data["log_file"].endswith(".cli.log")
    # never written by the command line: the firmware file and settings.ini (no baud kept)
    assert (root.firmwares / f"{hello}.toml").read_bytes() == toml
    assert root.settings.read_bytes() == settings


def test_flash_a_version_and_erase_all(
    run: Callable[..., Ran], root: AppPaths, worker: Worker, hello: str
) -> None:
    with gui_data(root) as gui:
        version = gui.library.versions.backup(hello, origin=Origin.MANUAL)
    ran = run("flash", hello, "--port", "COM7", "--version", "1", "--erase-all", "--json")
    assert ran.code == 0, ran.err
    assert ran.json["data"]["version"] == 1 and ran.json["data"]["erase_all"]
    (task,) = worker.tasks
    assert isinstance(task, FlashPlan) and task.erase_all
    (record,) = _records(root)
    assert record.version_id == version.id


def test_a_refused_flash(
    run: Callable[..., Ran], root: AppPaths, worker: Worker, hello: str
) -> None:
    worker.flash = [
        INFO,
        CheckEvent(CHIP, CheckLevel.REFUSE, "chip mismatch (board: esp32c3)"),
        ResultEvent(ResultStatus.REFUSED, "refused"),
    ]
    ran = run("flash", "hello", "--port", "COM7", "--json")
    assert (ran.code, ran.json["status"]) == (3, "refused")
    error = ran.json["error"]
    assert error["code"] == "refused"
    assert error["checks"] == [{"name": "chip", "message": "chip mismatch (board: esp32c3)"}]
    (record,) = _records(root)
    assert error["record_id"] == record.id


def test_a_failed_flash(
    run: Callable[..., Ran], root: AppPaths, worker: Worker, hello: str
) -> None:
    worker.flash = [ErrorEvent("no serial data received", "trace")]
    ran = run("flash", "hello", "--port", "COM7")
    assert (ran.code, ran.out) == (1, "")
    assert ran.err.splitlines()[-1] == "error: no serial data received"
    (record,) = _records(root)
    assert record.result == RecordResult.FAILED


def test_a_port_another_process_uses(
    run: Callable[..., Ran], root: AppPaths, worker: Worker, hello: str
) -> None:
    with FileLock(port_lock_path(root, "COM7")) as held:
        assert held
        ran = run("flash", "hello", "--port", "COM7", "--json")
    assert (ran.code, ran.json["error"]["code"]) == (1, "port_busy")
    assert worker.tasks == [] and _records(root) == []


def test_ctrl_c_cancels_the_job_and_frees_the_port(
    run: Callable[..., Ran],
    root: AppPaths,
    worker: Worker,
    hello: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker.flash, worker.sleep = [INFO], 60  # the board answers, then nothing more comes
    seen = board.Job.on_event

    def on_event(self: board.Job, event: Event) -> None:
        seen(self, event)
        if isinstance(event, InfoEvent):
            signal.raise_signal(signal.SIGINT)  # Ctrl+C

    monkeypatch.setattr(board.Job, "on_event", on_event)
    ran = run("flash", "hello", "--port", "COM7", "--json")
    assert (ran.code, ran.json["status"], ran.json["error"]["code"]) == (
        4,
        "cancelled",
        "cancelled",
    )
    (record,) = _records(root)
    assert record.result == RecordResult.CANCELLED
    assert not is_locked(port_lock_path(root, "COM7"))
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler  # given back


ERASED: list[Event] = [INFO, ResultEvent(ResultStatus.OK, "erased")]


def test_erase_needs_all_and_yes(run: Callable[..., Ran], root: AppPaths, worker: Worker) -> None:
    for args in ((), ("--all",), ("--yes",)):
        ran = run("erase", "--port", "COM7", *args, "--json")
        assert (ran.code, ran.json["error"]["code"]) == (2, "usage"), args
    assert worker.tasks == [] and _records(root) == []


def test_erase(run: Callable[..., Ran], root: AppPaths, worker: Worker) -> None:
    worker.flash = ERASED
    ran = run("erase", "--port", "COM7", "--all", "--yes")
    assert ran.code == 0, ran.err
    first, second = ran.out.splitlines()
    assert first.startswith(f"Erased the flash of COM7 (esp32s3 v0.2, {MAC}) in ")
    assert second.startswith("Record ") and second.endswith(".cli.log")
    (task,) = worker.tasks
    assert isinstance(task, ErasePlan)
    (record,) = _records(root)
    assert (record.operation, record.origin, record.result) == (
        Operation.ERASE,
        "cli",
        RecordResult.OK,
    )
    data = run("erase", "--port", "COM7", "--all", "--yes", "--json").json["data"]
    assert (data["port"], data["chip"], data["mac"]) == ("COM7", "esp32s3", MAC)
    assert data["command"].startswith("esptool ") and "erase" in data["command"]
    assert data["record_id"] != record.id and data["log_file"].endswith(".cli.log")
