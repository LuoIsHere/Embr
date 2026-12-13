"""`project` and `group`: create, rename, describe and delete projects, add, rename and
remove their groups, as the window does. Names that are taken get a suffix, so each command
prints the name it actually gave. Deleting asks for --yes; a project with firmware also for
--with-firmware (its firmware and their versions go with it) or --keep-firmware (they stay
as standalone firmware, as the window does by default); --dry-run shows what would happen
without changing anything."""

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
from embr.cli.select import brief, existing_project, known_group, refuse_locked
from embr.cli.session import Data
from embr.core.firmware.model import Firmware
from embr.core.project import DuplicateGroupError, Project

P_HELP = "project name or ID (names ignore case)"


def add(command: AddCommand) -> None:
    action = actions(command("project", "create, rename, describe or delete a project"))

    new = action("new", "create a project (a taken name gets a suffix)")
    new.add_argument("name", metavar="NAME")
    new.add_argument("--notes", default="", metavar="TEXT", help="the project's notes")
    new.set_defaults(run=run_new)

    rename = action("rename", "rename a project (a taken name gets a suffix)")
    rename.add_argument("project", metavar="P", help=P_HELP)
    rename.add_argument("name", metavar="NEW")
    rename.set_defaults(run=run_rename)

    notes = action("notes", "replace a project's notes (an empty TEXT clears them)")
    notes.add_argument("project", metavar="P", help=P_HELP)
    notes.add_argument("text", metavar="TEXT")
    notes.set_defaults(run=run_notes)

    delete = action("delete", "delete a project")
    delete.add_argument("project", metavar="P", help=P_HELP)
    keeping = delete.add_mutually_exclusive_group()
    keeping.add_argument(
        "--with-firmware",
        action="store_true",
        help="also delete its firmware and their versions",
    )
    keeping.add_argument(
        "--keep-firmware",
        action="store_true",
        help="keep its firmware and their versions as standalone firmware",
    )
    add_deleting(delete)
    delete.set_defaults(run=run_delete)

    group_action = actions(command("group", "add, rename or remove a group of a project"))

    added = group_action("add", "add a group to a project")
    added.add_argument("project", metavar="P", help=P_HELP)
    added.add_argument("name", metavar="NAME")
    added.set_defaults(run=run_group_add)

    renamed = group_action("rename", "rename a group; its firmware move with it")
    renamed.add_argument("project", metavar="P", help=P_HELP)
    renamed.add_argument("old", metavar="OLD")
    renamed.add_argument("name", metavar="NEW")
    renamed.set_defaults(run=run_group_rename)

    removed = group_action("remove", "remove a group; its firmware stay in the project, ungrouped")
    removed.add_argument("project", metavar="P", help=P_HELP)
    removed.add_argument("name", metavar="NAME")
    add_deleting(removed)
    removed.set_defaults(run=run_group_remove)


def project_json(project: Project) -> dict[str, Any]:
    return {
        "id": project.id,
        "name": project.name,
        "notes": project.notes,
        "groups": list(project.devices),
    }


def _writable(data: Data, spec: str) -> Project:
    """The project `spec` names, refused (failed) when a newer Embr wrote it."""
    project = existing_project(data, spec)
    if project.read_only:
        raise _read_only(project)
    return project


def _read_only(project: Project) -> CliError:
    return CliError("failed", f"{project.name} was written by a newer Embr and is read-only here.")


def _name_error(exc: ValueError) -> CliError:
    return CliError("usage", f"{exc}.", status="usage")


def run_new(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        try:
            project = data.library.create_project(options.name, options.notes)
        except ValueError as exc:
            raise _name_error(exc) from exc
        return out.result(project_json(project), f"Created project {project.name} ({project.id})")


def run_rename(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        project = _writable(data, options.project)
        old = project.name
        try:
            project = data.library.rename_project(project.id, options.name)
        except ValueError as exc:
            raise _name_error(exc) from exc
        return out.result(project_json(project), f"Renamed project {old} to {project.name}")


def run_notes(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        project = _writable(data, options.project)
        project = data.library.set_project_notes(project.id, options.text)
        verb = "Set" if project.notes else "Cleared"
        return out.result(project_json(project), f"{verb} the notes of project {project.name}")


def run_delete(options: argparse.Namespace, out: Output) -> int:
    confirmed(options)
    with session.data() as data:
        library = data.library
        project = existing_project(data, options.project)
        if project.read_only:
            raise _read_only(project)
        members = library.project_firmware(project.id)
        if members and options.keep_firmware:
            return _delete_keeping(options, data, project, members, out)
        if members and not options.with_firmware:
            raise CliError(
                "usage",
                f"{project.name} has {count(len(members), 'firmware')}; add --with-firmware "
                "to delete them with it, or --keep-firmware to keep them as standalone "
                "firmware.",
                status="usage",
                firmware=[brief(library, f) for f in members],
            )
        deleted = [{"kind": "project", "id": project.id, "path": project.name}]
        deleted += [{"kind": "firmware", **brief(library, f)} for f in members]
        versions = sum(len(data.context.versions.for_firmware(f.id)) for f in members)
        freed = data.versions.freed_by_deleting(f.id for f in members)
        if not options.dry_run:
            refuse_locked(data, members)
            library.delete_project(project.id, delete_firmware=True)
        result = {
            "deleted": deleted,
            "versions": versions,
            "freed_bytes": freed,
            "dry_run": options.dry_run,
        }
        text = f"project {project.name}"
        if members:
            text += (
                f" with {count(len(members), 'firmware')} and {count(versions, 'version')}"
                f" ({size_text(freed)} freed)"
            )
        if options.dry_run:
            lines = [f"Would delete {text}"]
            lines += [f"  {item['path']}" for item in deleted[1:]]
            return out.result(result, "\n".join(lines))
        return out.result(result, f"Deleted {text}")


def _delete_keeping(
    options: argparse.Namespace, data: Data, project: Project, members: list[Firmware], out: Output
) -> int:
    """Delete the project only: its firmware become standalone with their versions (a taken
    name gets a suffix, so the result lists the paths they got)."""
    library = data.library
    standalone = [brief(library, f) for f in members]  # paths as they are
    if not options.dry_run:
        refuse_locked(data, members)
        library.delete_project(project.id)
        standalone = [brief(library, library.firmware(f.id)) for f in members]
    result = {
        "deleted": [{"kind": "project", "id": project.id, "path": project.name}],
        "standalone": standalone,
        "dry_run": options.dry_run,
    }
    firmware = count(len(members), "firmware")
    if options.dry_run:
        lines = [f"Would delete project {project.name}; {firmware} would become standalone"]
    else:
        verb = "is" if len(members) == 1 else "are"
        lines = [f"Deleted project {project.name}; {firmware} {verb} now standalone"]
    lines += [f"  {item['path']}" for item in standalone]
    return out.result(result, "\n".join(lines))


def run_group_add(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        project = _writable(data, options.project)
        try:
            project = data.library.add_group(project.id, options.name)
        except DuplicateGroupError as exc:
            raise _taken(project, str(exc)) from exc
        except ValueError as exc:
            raise _name_error(exc) from exc
        name = project.devices[-1]
        return out.result(project_json(project), f"Added group {name} to {project.name}")


def run_group_rename(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        project = _writable(data, options.project)
        old = _group(project, options.old)
        refuse_locked(
            data, (f for f in data.library.project_firmware(project.id) if f.device == old)
        )
        try:
            project = data.library.rename_group(project.id, old, options.name)
        except DuplicateGroupError as exc:
            raise _taken(project, str(exc)) from exc
        except ValueError as exc:
            raise _name_error(exc) from exc
        new = options.name.strip()  # group names are not made unique: a taken one fails
        return out.result(project_json(project), f"Renamed group {old} to {new} in {project.name}")


def run_group_remove(options: argparse.Namespace, out: Output) -> int:
    confirmed(options)
    with session.data() as data:
        library = data.library
        project = _writable(data, options.project)
        name = _group(project, options.name)
        members = [f for f in library.project_firmware(project.id) if f.device == name]
        ungrouped = [brief(library, f) for f in members]  # paths as they were
        if not options.dry_run:
            refuse_locked(data, members)
            project = library.remove_group(project.id, name)
        result = {
            "project": project_json(project),
            "ungrouped": ungrouped,
            "dry_run": options.dry_run,
        }
        moved = f"; {count(len(members), 'firmware')} " if members else ""
        if options.dry_run:
            text = f"Would remove group {name} from {project.name}"
            if members:
                text += moved + "would become ungrouped"
                text += "".join(f"\n  {item['path']}" for item in ungrouped)
            return out.result(result, text)
        text = f"Removed group {name} from {project.name}"
        if members:
            text += moved + ("is" if len(members) == 1 else "are") + " now ungrouped"
        return out.result(result, text)


def _group(project: Project, spec: str) -> str:
    """The project's group named `spec` (select.known_group); CliError not_found when there
    is none."""
    found = known_group(project, spec)
    if found is not None:
        return found
    raise CliError(
        "not_found",
        f"{project.name} has no group {spec}.",
        status="usage",
        candidates=[{"name": g} for g in project.devices],
    )


def _taken(project: Project, name: str) -> CliError:
    return CliError("usage", f"{project.name} has a group {name} already.", status="usage")
