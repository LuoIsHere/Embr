"""`firmware` and `build-version`: rename, describe, tag, move and delete firmware; rename,
annotate, pin and delete their build versions, as the window does. A firmware being flashed
by any Embr process, or written by a newer Embr, is not changed (select.refuse_locked()).
Names that are taken get a suffix, so each command prints the path it actually gave.
Deleting asks for --yes; --dry-run shows what would go without changing anything."""

import argparse
from typing import Any

from embr.cli import session
from embr.cli.output import (
    AddCommand,
    CliError,
    Output,
    actions,
    add_deleting,
    confirmed,
    count,
    size_text,
)
from embr.cli.query import version_json
from embr.cli.select import (
    COMMIT_HELP,
    FW_HELP,
    brief,
    commit_arg,
    commit_version,
    existing_project,
    firmware_path,
    known_group,
    numbered_version,
    refuse_locked,
    target,
)
from embr.cli.session import Data
from embr.core.firmware.model import Firmware
from embr.core.versions import Version


def add(command: AddCommand) -> None:
    action = actions(command("firmware", "rename, describe, tag, move or delete a firmware"))

    def with_firmware(name: str, summary: str) -> argparse.ArgumentParser:
        parser = action(name, summary)
        parser.add_argument("firmware", metavar="FW", help=FW_HELP)
        parser.set_defaults(build_dir=None)
        return parser

    rename = with_firmware("rename", "rename a firmware (a taken name gets a suffix)")
    rename.add_argument("name", metavar="NEW")
    rename.set_defaults(run=run_rename)

    notes = with_firmware("notes", "replace a firmware's notes (an empty TEXT clears them)")
    notes.add_argument("text", metavar="TEXT")
    notes.set_defaults(run=run_notes)

    move = with_firmware("move", "move a firmware to a project and group, or out to standalone")
    where = move.add_mutually_exclusive_group(required=True)
    where.add_argument("--project", metavar="P", help="project (name or ID)")
    where.add_argument("--standalone", action="store_true", help="out of its project")
    move.add_argument("--group", metavar="G", help="group in the project (added if missing)")
    move.set_defaults(run=run_move)

    tags = with_firmware("tags", "replace a firmware's tags")
    tags.add_argument(
        "--set",
        required=True,
        dest="tags",
        metavar="A,B",
        help='the tags, separated by commas ("" clears them)',
    )
    tags.set_defaults(run=run_tags)

    delete = with_firmware("delete", "delete a firmware with its build versions")
    add_deleting(delete)
    delete.set_defaults(run=run_delete)

    version = actions(
        command("build-version", "rename, annotate, pin or delete a stored build version"),
        intermixed=True,  # N is optional: --commit HASH names the version instead
    )

    def with_version(name: str, summary: str) -> argparse.ArgumentParser:
        parser = version(name, summary)
        parser.add_argument("firmware", metavar="FW", help=FW_HELP)
        parser.add_argument(
            "seq",
            type=int,
            nargs="?",
            metavar="N",
            help="the version number (#N); leave it out for --commit",
        )
        parser.add_argument("--commit", type=commit_arg, metavar="HASH", help=COMMIT_HELP)
        parser.set_defaults(build_dir=None)
        return parser

    renamed = with_version("rename", "rename a version (an empty NAME restores the default)")
    renamed.add_argument("name", metavar="NAME")
    renamed.set_defaults(run=run_version_rename)

    noted = with_version("note", "replace a version's note (an empty TEXT clears it)")
    noted.add_argument("text", metavar="TEXT")
    noted.set_defaults(run=run_version_note)

    pinned = with_version("pin", "pin a version: the automatic clean-up keeps it")
    pinned.add_argument("--off", action="store_true", help="unpin it")
    pinned.set_defaults(run=run_version_pin)

    deleted = with_version("delete", "delete a version and the archive files only it uses")
    add_deleting(deleted)
    deleted.set_defaults(run=run_version_delete)


def firmware_json(data: Data, firmware: Firmware) -> dict[str, Any]:
    """The firmware as `show` gives it, without its build state and entries."""
    library = data.library
    project = library.project(firmware.project_id).name if firmware.project_id else None
    return {
        **brief(library, firmware),
        "name": firmware.name,
        "project": project,
        "group": firmware.device or None,
        "source": firmware.source.value,
        "notes": firmware.notes,
        "tags": list(firmware.tags),
    }


def _changeable(options: argparse.Namespace, data: Data) -> Firmware:
    firmware = target(options, data)
    refuse_locked(data, [firmware])
    return firmware


def run_rename(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        firmware = _changeable(options, data)
        old = firmware_path(data.library, firmware)
        try:
            firmware = data.library.rename_firmware(firmware.id, options.name)
        except ValueError as exc:
            raise CliError("usage", f"{exc}.", status="usage") from exc
        new = firmware_path(data.library, firmware)
        return out.result(firmware_json(data, firmware), f"Renamed {old} to {new}")


def run_notes(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        firmware = _changeable(options, data)
        firmware = data.library.set_param(firmware.id, "notes", options.text)
        verb = "Set" if firmware.notes else "Cleared"
        path = firmware_path(data.library, firmware)
        return out.result(firmware_json(data, firmware), f"{verb} the notes of {path}")


def run_tags(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        firmware = _changeable(options, data)
        tags = [t.strip() for t in options.tags.split(",") if t.strip()]
        firmware = data.library.set_param(firmware.id, "tags", tags)
        path = firmware_path(data.library, firmware)
        text = (
            f"Set the tags of {path}: {', '.join(tags)}" if tags else f"Cleared the tags of {path}"
        )
        return out.result(firmware_json(data, firmware), text)


def run_move(options: argparse.Namespace, out: Output) -> int:
    if options.standalone and options.group is not None:
        raise CliError("usage", "--group needs --project.", status="usage")
    with session.data() as data:
        firmware = _changeable(options, data)
        old = firmware_path(data.library, firmware)
        project_id: str | None = None
        group = (options.group or "").strip()
        if options.project is not None:
            project = existing_project(data, options.project)
            if project.read_only:
                raise CliError(
                    "failed", f"{project.name} was written by a newer Embr and is read-only here."
                )
            project_id = project.id
            if group:
                group = known_group(project, group) or group
        try:
            firmware = data.library.move_firmware(firmware.id, project_id, group)
        except ValueError as exc:
            raise CliError("usage", f"{exc}.", status="usage") from exc
        new = firmware_path(data.library, firmware)
        return out.result(firmware_json(data, firmware), f"Moved {old} to {new}")


def run_delete(options: argparse.Namespace, out: Output) -> int:
    confirmed(options)
    with session.data() as data:
        firmware = target(options, data)
        path = firmware_path(data.library, firmware)
        versions = len(data.context.versions.for_firmware(firmware.id))
        freed = data.versions.freed_by_deleting([firmware.id])
        if not options.dry_run:
            refuse_locked(data, [firmware])
            data.library.delete_firmware(firmware.id)
        result = {
            "deleted": [{"kind": "firmware", "id": firmware.id, "path": path}],
            "versions": versions,
            "freed_bytes": freed,
            "dry_run": options.dry_run,
        }
        text = f"firmware {path} with {count(versions, 'version')} ({size_text(freed)} freed)"
        return out.result(result, ("Would delete " if options.dry_run else "Deleted ") + text)


# ---- build versions ----------------------------------------------------------------------


def _version(options: argparse.Namespace, data: Data) -> tuple[Firmware, Version]:
    """The version N or --commit HASH names; CliError usage unless exactly one is given."""
    if (options.seq is None) == (options.commit is None):
        raise CliError("usage", "Name one version: N or --commit HASH.", status="usage")
    firmware = target(options, data)
    if options.commit is not None:
        return firmware, commit_version(data, firmware, options.commit)
    return firmware, numbered_version(data, firmware, options.seq)


def _version_json(data: Data, firmware: Firmware, version_id: str) -> dict[str, Any]:
    """The version as `versions` lists it (after the change)."""
    store = data.context.versions
    every = store.for_firmware(firmware.id)  # newest first
    index = next(i for i, v in enumerate(every) if v.id == version_id)
    previous = every[index + 1] if index + 1 < len(every) else None
    flashes = store.flash_counts(firmware.id).get(version_id, [])
    return {
        "firmware": brief(data.library, firmware),
        "version": version_json(every[index], previous, flashes),
    }


def _label(data: Data, firmware: Firmware, version: Version) -> str:
    return f"version #{version.seq} of {firmware_path(data.library, firmware)}"


def run_version_rename(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        firmware, version = _version(options, data)
        refuse_locked(data, [firmware])
        renamed = data.context.versions.rename(version.id, options.name)
        text = f"Renamed {_label(data, firmware, version)} to {renamed.name}"
        return out.result(_version_json(data, firmware, version.id), text)


def run_version_note(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        firmware, version = _version(options, data)
        refuse_locked(data, [firmware])
        data.context.versions.set_note(version.id, options.text)
        verb = "Set" if options.text.strip() else "Cleared"
        text = f"{verb} the note of {_label(data, firmware, version)}"
        return out.result(_version_json(data, firmware, version.id), text)


def run_version_pin(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        firmware, version = _version(options, data)
        refuse_locked(data, [firmware])
        data.context.versions.set_pinned(version.id, not options.off)
        verb = "Unpinned" if options.off else "Pinned"
        text = f"{verb} {_label(data, firmware, version)}"
        return out.result(_version_json(data, firmware, version.id), text)


def run_version_delete(options: argparse.Namespace, out: Output) -> int:
    confirmed(options)
    with session.data() as data:
        firmware, version = _version(options, data)
        freed = data.versions.freed_by([version.id])
        label = _label(data, firmware, version)
        if not options.dry_run:
            refuse_locked(data, [firmware])
            data.versions.delete([version.id])
        result = {
            "deleted": [
                {
                    "kind": "version",
                    "id": version.id,
                    "path": f"{firmware_path(data.library, firmware)} #{version.seq}",
                    "name": version.name,
                }
            ],
            "freed_bytes": freed,
            "dry_run": options.dry_run,
        }
        text = f"{label} ({version.name}, {size_text(freed)} freed)"
        return out.result(result, ("Would delete " if options.dry_run else "Deleted ") + text)
