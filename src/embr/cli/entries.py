"""`entry`: list a firmware's entries with their IDs, and change what the window lets change
on one: its address, whether it is flashed, its note. Entries are neither added nor removed
here (a tracking firmware's come from its build; files of a fixed firmware are added in the
window). ENTRY is an entry ID or a file name. A firmware being flashed by any Embr process,
or written by a newer Embr, is not changed (select.refuse_locked())."""

import argparse
from typing import Any

from embr.cli import session
from embr.cli.output import AddCommand, CliError, Output, actions, table
from embr.cli.query import entry_json
from embr.cli.select import FW_HELP, brief, firmware_path, refuse_locked, target
from embr.cli.session import Data
from embr.core.firmware.entries import AddressError
from embr.core.firmware.model import Entry, Firmware

ENTRY_HELP = "entry ID, or its file name (names ignore case)"
AUTO = "auto"


def add(command: AddCommand) -> None:
    action = actions(command("entry", "list a firmware's entries, or change one"))

    def with_firmware(name: str, summary: str) -> argparse.ArgumentParser:
        parser = action(name, summary)
        parser.add_argument("firmware", metavar="FW", help=FW_HELP)
        parser.set_defaults(build_dir=None)
        return parser

    def with_entry(name: str, summary: str) -> argparse.ArgumentParser:
        parser = with_firmware(name, summary)
        parser.add_argument("entry", metavar="ENTRY", help=ENTRY_HELP)
        return parser

    listing = with_firmware("list", "the entries of a firmware, with their IDs")
    listing.set_defaults(run=run_list)

    address = with_entry("address", "set an entry's flash address")
    address.add_argument(
        "address",
        metavar="ADDR",
        help=f"hexadecimal, as in the window (0x10000 or 10000); {AUTO} restores the "
        "detected address",
    )
    address.set_defaults(run=run_address)

    enable = with_entry("enable", "flash the entry")
    enable.set_defaults(run=run_enabled, enabled=True)
    disable = with_entry("disable", "skip the entry when flashing")
    disable.set_defaults(run=run_enabled, enabled=False)

    note = with_entry("note", "replace an entry's note (an empty TEXT clears it)")
    note.add_argument("text", metavar="TEXT")
    note.set_defaults(run=run_note)


def _json(entry: Entry) -> dict[str, Any]:
    return {"id": entry.id, **entry_json(entry), "address_source": entry.address_source.value}


def _address(entry: Entry) -> str:
    return f"{entry.address:#x}" if entry.address is not None else "-"


def _resolved(data: Data, firmware_id: str) -> Firmware:
    """The firmware with its entries as the window shows them (a tracking firmware's read
    from its build; nothing saved)."""
    return data.tracker.check(firmware_id).firmware


def run_list(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        firmware = _resolved(data, target(options, data).id)
        result = {
            "firmware": brief(data.library, firmware),
            "entries": [_json(e) for e in firmware.entries],
        }
        if not firmware.entries:
            return out.result(result, "No entries.")
        rows = [
            (
                e.id,
                _address(e),
                e.address_source.value,
                e.kind.value,
                e.name,
                f"{e.size:,}",
                "yes" if e.enabled else "no",
                e.note,
            )
            for e in firmware.entries
        ]
        headers = ("ID", "ADDRESS", "SOURCE", "KIND", "NAME", "SIZE", "ENABLED", "NOTE")
        return out.result(result, table(headers, rows))


def _entry(data: Data, firmware: Firmware, spec: str) -> Entry:
    """The entry `spec` names: its id, else its file name (exactly, then ignoring case).
    CliError not_found or ambiguous (exit code 2) with the entries as candidates."""
    entries = _resolved(data, firmware.id).entries
    candidates = [{"id": e.id, "name": e.name} for e in entries]
    found = next((e for e in entries if e.id == spec), None)
    if found is not None:
        return found
    exact = [e for e in entries if e.name == spec]
    folded = [e for e in entries if e.name.casefold() == spec.casefold()]
    for matches in (exact, folded):
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise CliError(
                "ambiguous",
                f"{len(matches)} entries of {firmware.name} are named {spec}; use an entry ID.",
                status="usage",
                candidates=[{"id": e.id, "name": e.name} for e in matches],
            )
    raise CliError(
        "not_found",
        f"{firmware.name} has no entry {spec}.",
        status="usage",
        candidates=candidates,
    )


def _chosen(options: argparse.Namespace, data: Data) -> tuple[Firmware, Entry]:
    firmware = target(options, data)
    entry = _entry(data, firmware, options.entry)
    refuse_locked(data, [firmware])
    return firmware, entry


def _result(data: Data, firmware: Firmware, entry_id: str) -> tuple[dict[str, Any], Entry]:
    """The entry after the change, as `entry list` shows it."""
    entry = next(e for e in _resolved(data, firmware.id).entries if e.id == entry_id)
    return {"firmware": brief(data.library, firmware), "entry": _json(entry)}, entry


def run_address(options: argparse.Namespace, out: Output) -> int:
    text: str = options.address.strip()
    with session.data() as data:
        firmware, entry = _chosen(options, data)
        try:
            data.library.set_entry_address(
                firmware.id, entry.id, "" if text.casefold() == AUTO else text
            )
        except AddressError as exc:
            raise CliError("usage", f"{exc}.", status="usage") from exc
        result, changed = _result(data, firmware, entry.id)
        where = f"{changed.name} in {firmware_path(data.library, firmware)}"
        return out.result(
            result,
            f"Set the address of {where} to {_address(changed)} ({changed.address_source.value})",
        )


def run_enabled(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        firmware, entry = _chosen(options, data)
        data.library.set_entry_enabled(firmware.id, entry.id, options.enabled)
        result, changed = _result(data, firmware, entry.id)
        verb = "Enabled" if options.enabled else "Disabled"
        return out.result(
            result, f"{verb} {changed.name} in {firmware_path(data.library, firmware)}"
        )


def run_note(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        firmware, entry = _chosen(options, data)
        data.library.set_entry_note(firmware.id, entry.id, options.text)
        result, changed = _result(data, firmware, entry.id)
        verb = "Set" if options.text else "Cleared"
        return out.result(
            result,
            f"{verb} the note of {changed.name} in {firmware_path(data.library, firmware)}",
        )
