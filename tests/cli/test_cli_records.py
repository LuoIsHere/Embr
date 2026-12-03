"""embr-cli records: newest first, the filters, the snapshot names of when the job ran, and
the version number while the version exists."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from cli_testkit import Ran, gui_data, idf_copy

from embr.core.history import FlashRecord, Operation, RecordEntry, RecordResult
from embr.core.storage.paths import AppPaths
from embr.core.versions import Origin

MAC = "aa:bb:cc:dd:ee:01"
OTHER_MAC = "aa:bb:cc:dd:ee:02"


def _record(
    record_id: str,
    minute: int,
    *,
    operation: Operation = Operation.FLASH,
    firmware_id: str | None = "01JDFXRMWARE00000000000000",
    port: str = "COM7",
    mac: str | None = MAC,
    version_id: str | None = None,
) -> FlashRecord:
    return FlashRecord(
        id=record_id,
        operation=operation,
        timestamp=f"2026-11-30T14:{minute:02d}:05",
        result=RecordResult.OK,
        project_name="Station" if firmware_id else "",
        device="board" if firmware_id else "",
        firmware_id=firmware_id,
        firmware_name="hello" if firmware_id else "",
        port=port,
        baud=460800,
        connection_type="uart_bridge",
        chip_detected="esp32s3",
        chip_revision="v0.2",
        mac=mac,
        flash_size_detected="8MB",
        entries=(RecordEntry("app.bin", 0x10000, "ab" * 32, 1024, "app"),),
        duration_ms=1500,
        command="esptool ...",
        log_file="2026-11-30.cli.log",
        origin="cli",
        version_id=version_id,
    )


@pytest.fixture
def records(root: AppPaths) -> list[FlashRecord]:
    """Two flashes of Station/board/hello (a firmware deleted since), on COM7 and COM9, and
    an erase whose version is gone."""
    with gui_data(root) as gui:
        found = [
            _record("01JD0000000000000000000001", 1),
            _record("01JD0000000000000000000002", 2, port="COM9", mac=OTHER_MAC),
            _record(
                "01JD0000000000000000000003",
                3,
                operation=Operation.ERASE,
                firmware_id=None,
                version_id="01JDGONE000000000000000000",
            ),
        ]
        for record in found:
            gui.context.history.add(record)
    return found


def test_newest_first_as_a_table(run: Callable[..., Ran], records: list[FlashRecord]) -> None:
    ran = run("records")
    assert ran.code == 0
    lines = ran.out.splitlines()
    assert lines[0].split() == [
        "TIME",
        "OPERATION",
        "RESULT",
        "ORIGIN",
        "PORT",
        "MAC",
        "FIRMWARE",
        "#",
        "ID",
    ]
    assert [line.split()[-1] for line in lines[2:]] == [r.id for r in reversed(records)]
    assert lines[2].split()[:3] == ["2026-11-30", "14:03", "erase"]
    assert "Station/board/hello" in lines[3]


def test_json_holds_the_whole_record(run: Callable[..., Ran], records: list[FlashRecord]) -> None:
    data = run("records", "--json", "--limit", "1", "--port", "com9").json["data"]
    assert data["records"] == [
        {
            "id": "01JD0000000000000000000002",
            "timestamp": "2026-11-30T14:02:05",
            "operation": "flash",
            "result": "ok",
            "origin": "cli",
            "port": "COM9",
            "baud": 460800,
            "connection": "uart_bridge",
            "mac": OTHER_MAC,
            "chip": "esp32s3",
            "revision": "v0.2",
            "flash_size": "8MB",
            "firmware_id": "01JDFXRMWARE00000000000000",
            "firmware": "Station/board/hello",
            "version": None,
            "duration_ms": 1500,
            "refuse_reason": None,
            "command": "esptool ...",
            "log_file": "2026-11-30.cli.log",
            "entries": [
                {
                    "name": "app.bin",
                    "address": 0x10000,
                    "size": 1024,
                    "sha256": "ab" * 32,
                    "kind": "app",
                    "skipped": False,
                }
            ],
        }
    ]


def test_filters(run: Callable[..., Ran], records: list[FlashRecord]) -> None:
    def ids(*args: str) -> list[str]:
        return [r["id"][-1] for r in run("records", "--json", *args).json["data"]["records"]]

    assert ids() == ["3", "2", "1"]
    assert ids("--limit", "2") == ["3", "2"]
    assert ids("--mac", "AA-BB-CC-DD-EE-02") == ["2"]
    assert ids("--port", "COM7") == ["3", "1"]
    # the firmware was deleted long ago: its ID still finds its records
    assert ids("--firmware", "01JDFXRMWARE00000000000000") == ["2", "1"]


def test_wrong_options_are_usage_errors(
    run: Callable[..., Ran], records: list[FlashRecord]
) -> None:
    for args in (("--mac", "nope"), ("--limit", "0"), ("--firmware", "Station/none")):
        ran = run("records", "--json", *args)
        assert ran.code == 2, args
    both = run("records", "--firmware", "x", "--build-dir", "y")
    assert both.code == 2


def test_no_records(run: Callable[..., Ran], root: AppPaths) -> None:
    ran = run("records")
    assert (ran.code, ran.out) == (0, "No records.\n")
    assert json.loads(run("records", "--json").out)["data"] == {"records": []}


def test_the_number_of_a_version_that_exists(
    run: Callable[..., Ran], root: AppPaths, tmp_path: Path
) -> None:
    build = idf_copy(tmp_path / "hello")
    with gui_data(root) as gui:
        firmware = gui.library.import_idf(build, name="hello")
        version = gui.library.versions.backup(firmware.id, origin=Origin.MANUAL)
        gui.context.history.add(
            _record("01JD0000000000000000000009", 9, firmware_id=firmware.id, version_id=version.id)
        )
    ran = run("records", "--json", "--firmware", "hello")
    assert [r["version"] for r in ran.json["data"]["records"]] == [version.seq]
    assert f"  {version.seq}  01JD0000000000000000000009" in run("records").out
