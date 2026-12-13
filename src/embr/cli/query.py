"""`list`, `show`, `check`, `versions` and `command`: nothing is written (the tracker does
not save firmware files, see session). `show` reads a tracking firmware's entries from its
build, as the GUI shows them."""

import argparse
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from embr.app.flashplan import plan_chip, preview_command
from embr.app.library import Library
from embr.app.tracking import STATE_TEXT, TrackStatus
from embr.cli import session
from embr.cli.output import AddCommand, CliError, Output, fields, posix, table
from embr.cli.select import (
    add_flash_options,
    add_target,
    brief,
    commit_arg,
    firmware_path,
    flash_target,
    made_from,
    port_of,
    settled,
    target,
)
from embr.core.firmware.model import Entry, Firmware, Source
from embr.core.firmware.tracking import ResolveState
from embr.core.serial import default_baud
from embr.core.versions import (
    ChangeKind,
    Origin,
    Version,
    changes_text,
    framework_text,
    minute,
)

ORIGIN_TEXT = {Origin.MANUAL: "manual", Origin.AUTO: "auto", Origin.CLI: "CLI"}
"""As the Origin column of the Versions tab."""
UPDATED_TEXT = "the build changed; followed automatically"


def add(command: AddCommand) -> None:
    listing = command("list", "projects, groups and firmware")
    listing.add_argument("--project", metavar="P", help="only this project (name or ID)")
    listing.set_defaults(run=run_list)
    show = command("show", "a firmware's entries, addresses and settings (of the build now)")
    add_target(show)
    show.set_defaults(run=run_show)
    check = command("check", "check the build of a firmware again: state and changes")
    add_target(check)
    check.set_defaults(run=run_check)
    versions = command("versions", "the stored build versions of a firmware")
    add_target(versions)
    versions.add_argument(
        "--commit",
        type=commit_arg,
        metavar="HASH",
        help="only the versions made from this git commit (4 to 64 hex digits)",
    )
    versions.set_defaults(run=run_versions)
    preview = command("command", "the equivalent esptool command of a flash; nothing is run")
    add_flash_options(preview)
    preview.set_defaults(run=run_command)


# ---- list ------------------------------------------------------------------------------


def run_list(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        tree = data.library.tree()
        projects = list(tree.projects)
        wanted: str | None = options.project
        if wanted is not None:
            key = wanted.casefold()
            projects = [p for p in projects if p.id == wanted or p.name.casefold() == key]
            if not projects:
                raise CliError(
                    "not_found",
                    f"No project is named {wanted}.",
                    status="usage",
                    candidates=[{"id": p.id, "name": p.name} for p in tree.projects],
                )
        rows: list[tuple[str, str, str | None, str]] = []
        found: list[dict[str, Any]] = []
        listed = [
            (project.name, group.name, row)
            for project in projects
            for group in project.groups
            for row in group.firmware
        ]
        if wanted is None:
            listed += [("", "", row) for row in tree.standalone]
        for project_name, group, row in listed:
            path = "/".join(part for part in (project_name, group, row.name) if part)
            if row.source.tracking:  # the chip of its build, as `show` resolves it; not saved
                chips = data.tracker.check(row.id).firmware.chip or None
            else:
                chips = ", ".join(row.chips) or None
            rows.append((path, row.source.value, chips, row.id))
            found.append(
                {
                    "id": row.id,
                    "name": row.name,
                    "path": path,
                    "project": project_name or None,
                    "group": group or None,
                    "source": row.source.value,
                    "chip": chips,
                }
            )
        result = {
            "projects": [
                {"id": p.id, "name": p.name, "groups": [g.name for g in p.groups if g.name]}
                for p in projects
            ],
            "firmware": found,
        }
        text = table(("PATH", "SOURCE", "CHIP", "ID"), rows) if rows else "No firmware."
        return out.result(result, text)


# ---- show ------------------------------------------------------------------------------


def _build_dir(firmware: Firmware) -> str | None:
    ref = firmware.build_ref
    if ref is None:
        return None
    if firmware.source == Source.PIO_BUILD and ref.env:
        return posix(Path(ref.path) / ".pio" / "build" / ref.env)
    return posix(ref.path)


def _address(value: int | None) -> str | None:
    return f"0x{value:x}" if value is not None else None


def entry_json(entry: Entry) -> dict[str, Any]:
    return {
        "name": entry.name,
        "kind": entry.kind.value,
        "address": entry.address,
        "size": entry.size,
        "sha256": entry.sha256,
        "enabled": entry.enabled,
        "note": entry.note,
        "partition": entry.partition,
    }


def run_show(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        # a tracking firmware's entries are read from its build (its file keeps none):
        # resolved as the GUI shows it, nothing saved
        status = data.tracker.check(target(options, data).id)
        firmware = status.firmware
        library = data.library
        project = _project_name(library, firmware)
        build_dir = _build_dir(firmware)
        flash = firmware.flash
        result = {
            **brief(library, firmware),
            "name": firmware.name,
            "project": project,
            "group": firmware.device or None,
            "source": firmware.source.value,
            "build_dir": build_dir,
            "env": firmware.build_ref.env if firmware.build_ref else None,
            "chip": firmware.chip,
            "flash": {"mode": flash.mode, "freq": flash.freq, "size": flash.size},
            "before": firmware.before,
            "after": firmware.after,
            "stub": firmware.stub,
            "erase_all": firmware.erase_all,
            "notes": firmware.notes,
            "tags": list(firmware.tags),
            "state": status.state.value,
            "entries": [entry_json(e) for e in firmware.entries],
        }
        source = firmware.source.value + (f", {build_dir}" if build_dir else "")
        head = fields(
            [
                ("Firmware", f"{firmware.name} ({firmware.id})"),
                ("Path", firmware_path(library, firmware)),
                ("Source", source),
                ("Chip", firmware.chip or "-"),
                ("Flash", f"{flash.mode} {flash.freq} {flash.size}"),
                ("Reset", f"{firmware.before} / {firmware.after}, stub {_on(firmware.stub)}"),
                (
                    "Erase all",
                    "yes, in the window (flash here needs --erase-all)"
                    if firmware.erase_all
                    else "no",
                ),
                ("State", status.state.value),
            ]
        )
        rows = [
            (
                _address(e.address),
                e.kind.value,
                e.name,
                f"{e.size:,}",
                "yes" if e.enabled else "no",
                e.note,
            )
            for e in firmware.entries
        ]
        body = (
            table(("ADDRESS", "KIND", "NAME", "SIZE", "ENABLED", "NOTE"), rows)
            if rows
            else "No entries."
        )
        return out.result(result, f"{head}\n\n{body}")


def _on(value: bool) -> str:
    return "on" if value else "off"


def _project_name(library: Library, firmware: Firmware) -> str | None:
    if firmware.project_id is None:
        return None
    try:
        return library.project(firmware.project_id).name
    except KeyError:
        return None


# ---- check -----------------------------------------------------------------------------


def state_text(status: TrackStatus) -> str:
    if status.state == ResolveState.UPDATED:
        return UPDATED_TEXT
    return STATE_TEXT.get(status.state, "")


def run_check(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        firmware = target(options, data)
        status = settled(data, firmware.id)
        result = {
            **brief(data.library, firmware),
            "state": status.state.value,
            "flashable": status.state.flashable,
            "digest": status.digest,
            "checked_at": status.checked_at.isoformat(timespec="seconds"),
            "idf_version": status.idf_version,
            "changes": [
                {
                    "kind": c.kind.value,
                    "subject": c.subject,
                    "before": c.before,
                    "after": c.after,
                    "message": c.message,
                }
                for c in status.changes
            ],
            "problems": list(status.problems),
        }
        why = state_text(status)
        lines = [f"{firmware.name}: {status.state.value}" + (f" ({why})" if why else "")]
        if status.changes:
            lines += ["Changes:", *(f"  {c.message}" for c in status.changes)]
        if status.problems:
            lines += ["Problems:", *(f"  {p}" for p in status.problems)]
        if status.state == ResolveState.NEEDS_CONFIRMATION:
            lines.append("Confirm the changes in the Embr window before flashing.")
        return out.result(result, "\n".join(lines))


# ---- versions --------------------------------------------------------------------------

CHANGE_WORDS = {
    ChangeKind.TARGET: "target",
    ChangeKind.PROJECT: "project",
    ChangeKind.FLASH_SETTINGS: "flash settings",
}


def version_changes(version: Version, previous: Version | None) -> str:
    return changes_text(version, previous, arrow="->", words=CHANGE_WORDS)


def version_json(
    version: Version, previous: Version | None, flashes: Sequence[tuple[str, str]]
) -> dict[str, Any]:
    p = version.params
    return {
        "seq": version.seq,
        "id": version.id,
        "name": version.name,
        "created_at": version.created_at,
        "origin": ORIGIN_TEXT[version.origin],
        "git_describe": version.git_describe,
        "git_commit": version.git_commit,
        "git_dirty": version.git_dirty,
        "app_version": version.shown_app_version,
        "framework": framework_text(version) or None,
        "params": {
            "flash_mode": p.flash_mode,
            "flash_freq": p.flash_freq,
            "flash_size": p.flash_size,
            "before": p.before,
            "after": p.after,
            "stub": p.stub,
            "idf_version": p.idf_version,
            "arduino_version": p.arduino_version,
            "project": p.project,
        },
        "note": version.note,
        "pinned": version.pinned,
        "changes": version_changes(version, previous) or None,
        "flashed": [{"mac": mac, "at": at} for mac, at in flashes],
        "entries": [
            {
                "name": e.name,
                "kind": e.kind,
                "address": e.address,
                "size": e.size,
                "sha256": e.sha256,
                "enabled": e.enabled,
            }
            for e in version.entries
        ],
    }


SHORT_COMMIT = 7
"""Hex digits of a commit the versions table shows, as git abbreviates by default."""


def git_text(version: Version) -> str | None:
    """The Git column: the describe text, followed by the short commit when the describe
    text does not show it (a build exactly on a tag is described by the tag alone)."""
    describe, commit = version.git_describe, version.git_commit
    if not commit:
        return describe
    short = commit[:SHORT_COMMIT]
    if not describe:
        return short
    return describe if short in describe else f"{describe} ({short})"


def run_versions(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        firmware = target(options, data)
        store = data.context.versions
        versions = store.for_firmware(firmware.id)  # newest first
        flashes: Mapping[str, list[tuple[str, str]]] = store.flash_counts(firmware.id)
        older = [*versions[1:], None][: len(versions)]  # the one each was made after
        pairs = list(zip(versions, older, strict=True))
        commit: str | None = options.commit
        if commit is not None:
            pairs = [(v, o) for v, o in pairs if made_from(v, commit)]
        result = {
            **brief(data.library, firmware),
            "versions": [version_json(v, o, flashes.get(v.id, [])) for v, o in pairs],
        }
        if not pairs:
            empty = "No versions yet." if commit is None else f"No version made from {commit}."
            return out.result(result, empty)
        rows = [
            (
                f"{v.seq}",
                v.name,
                minute(v.created_at),
                git_text(v),
                v.shown_app_version,
                framework_text(v),
                ORIGIN_TEXT[v.origin],
                version_changes(v, o),
                str(len(flashes[v.id])) if v.id in flashes else None,
                "yes" if v.pinned else None,
            )
            for v, o in pairs
        ]
        headers = (
            "#",
            "Name",
            "Created",
            "Git",
            "PROJECT_VER",
            "Framework",
            "Origin",
            "Changes",
            "Flashed",
            "Pinned",
        )
        return out.result(result, table(headers, rows))


# ---- command ---------------------------------------------------------------------------


def run_command(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        firmware, _version, _status = flash_target(options, data)
        port = port_of(options.port)
        baud = options.baud or default_baud(data.context.settings, port)
        chip = plan_chip(data.context, firmware, None)
        if chip is None:
            raise CliError(
                "failed",
                f"{firmware.name} is for several chips (or names none); the command depends "
                "on the board. `flash` identifies the board first.",
            )
        line = preview_command(data.context, firmware, port, baud, chip=chip)
        if not line:
            raise CliError("failed", f"{firmware.name}: no command (no enabled entries).")
        return out.result({"command": line, "chip": chip}, line)
