"""`records`: the flash, erase and read records, newest first, as the Records tab and the
board history show them. A record is a snapshot of when the job ran, so it names the
project, group and firmware as they were then; nothing is written."""

import argparse
from typing import Any

from embr.cli import session
from embr.cli.output import AddCommand, CliError, Output, table
from embr.cli.select import BUILD_DIR_HELP, FW_HELP, target
from embr.cli.session import Data
from embr.core.history import FlashRecord, normalize_mac
from embr.core.storage.ids import is_id
from embr.core.versions import minute

DEFAULT_LIMIT = 20
OPERATION_TEXT = {"flash": "flash", "erase": "erase", "read_flash": "read"}
"""As the operations are named on the command line."""


def add(command: AddCommand) -> None:
    records = command("records", "the flash, erase and read records, newest first")
    which = records.add_mutually_exclusive_group()
    which.add_argument("--firmware", metavar="FW", help=f"only this firmware: {FW_HELP}")
    which.add_argument("--build-dir", metavar="PATH", help=f"only this firmware: {BUILD_DIR_HELP}")
    records.add_argument("--port", metavar="PORT", help="only jobs on this port (case ignored)")
    records.add_argument("--mac", metavar="MAC", help="only jobs on the board with this MAC")
    records.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIMIT,
        metavar="N",
        help=f"at most N records (default {DEFAULT_LIMIT})",
    )
    records.set_defaults(run=run_records)


def run_records(options: argparse.Namespace, out: Output) -> int:
    if options.limit < 1:
        raise CliError("usage", "--limit must be 1 or more.", status="usage")
    mac: str | None = None
    if options.mac is not None:
        try:
            mac = normalize_mac(options.mac)
        except ValueError as exc:
            raise CliError("usage", f"{options.mac} is not a MAC address.", status="usage") from exc
    with session.data() as data:
        firmware_id = _firmware_id(options, data)
        found = data.context.history.query(
            firmware_id=firmware_id, mac=mac, port=options.port, limit=options.limit
        )
        seqs = _version_seqs(data, found)
        result = {"records": [record_json(r, seqs.get(r.version_id)) for r in found]}
        if not found:
            return out.result(result, "No records.")
        rows = [
            (
                minute(r.timestamp),
                OPERATION_TEXT.get(r.operation.value, r.operation.value),
                r.result.value,
                r.origin,
                r.port,
                r.mac,
                firmware_text(r),
                str(seqs[r.version_id]) if r.version_id in seqs else None,
                r.id,
            )
            for r in found
        ]
        headers = ("TIME", "OPERATION", "RESULT", "ORIGIN", "PORT", "MAC", "FIRMWARE", "#", "ID")
        return out.result(result, table(headers, rows))


def _firmware_id(options: argparse.Namespace, data: Data) -> str | None:
    """The firmware the options name, if any. The ID of a firmware deleted since still
    finds its records."""
    if options.firmware is None and options.build_dir is None:
        return None
    try:
        return target(options, data).id
    except CliError:
        if options.firmware is not None and is_id(options.firmware):
            return options.firmware
        raise


def _version_seqs(data: Data, records: list[FlashRecord]) -> dict[str | None, int]:
    """version id -> its number, for the versions that still exist."""
    seqs: dict[str | None, int] = {}
    for version_id in {r.version_id for r in records if r.version_id}:
        version = data.context.versions.get(version_id)
        if version is not None:
            seqs[version_id] = version.seq
    return seqs


def firmware_text(record: FlashRecord) -> str:
    """PROJECT/GROUP/NAME as the firmware was named when the job ran."""
    parts = (record.project_name, record.device, record.firmware_name)
    return "/".join(part for part in parts if part)


def record_json(record: FlashRecord, version: int | None) -> dict[str, Any]:
    return {
        "id": record.id,
        "timestamp": record.timestamp,
        "operation": OPERATION_TEXT.get(record.operation.value, record.operation.value),
        "result": record.result.value,
        "origin": record.origin,
        "port": record.port or None,
        "baud": record.baud,
        "connection": record.connection_type or None,
        "mac": record.mac,
        "chip": record.chip_detected,
        "revision": record.chip_revision,
        "flash_size": record.flash_size_detected,
        "firmware_id": record.firmware_id,
        "firmware": firmware_text(record) or None,
        "version": version,
        "duration_ms": record.duration_ms,
        "refuse_reason": record.refuse_reason,
        "command": record.command or None,
        "log_file": record.log_file or None,
        "entries": [
            {
                "name": e.name,
                "address": e.address,
                "size": e.size,
                "sha256": e.sha256,
                "kind": e.kind,
                "skipped": e.skipped,
            }
            for e in record.entries
        ],
    }
