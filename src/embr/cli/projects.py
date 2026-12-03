"""`project` and `group`: create, rename, describe and delete projects, add, rename and
remove their groups, as the window does. Names that are taken get a suffix, so each command
prints the name it actually gave. Deleting asks for --yes; a project with firmware also for
--with-firmware (its firmware and their versions go with it); --dry-run shows what would go
without changing anything."""

import argparse
from typing import Any

from embr.cli import session
from embr.cli.output import AddCommand, CliError, Output, size_text
from embr.cli.select import brief, existing_project
from embr.cli.session import Data
from embr.core.project import DuplicateGroupError, Project

P_HELP = "project name or ID (names ignore case)"


def add(command: AddCommand) -> None:
    project = command("project", "create, rename, describe or delete a project")
    actions = project.add_subparsers(dest="action", metavar="ACTION", parser_class=type(project))
    actions.required = True

    def action(name: str, summary: str) -> argparse.ArgumentParser:
        return actions.add_parser(
            name, parents=_parents(project), help=summary, description=summary
        )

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
    delete.add_argument(
        "--with-firmware",
        action="store_true",
        help="also delete its firmware and their versions (needed when it has firmware)",
    )
    _deleting(delete)
    delete.set_defaults(run=run_delete)

    group = command("group", "add, rename or remove a group of a project")
    group_actions = group.add_subparsers(dest="action", metavar="ACTION", parser_class=type(group))
    group_actions.required = True

    def group_action(name: str, summary: str) -> argparse.ArgumentParser:
        return group_actions.add_parser(
            name, parents=_parents(group), help=summary, description=summary
        )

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
    _deleting(removed)
    removed.set_defaults(run=run_group_remove)


def _parents(parser: argparse.ArgumentParser) -> list[argparse.ArgumentParser]:
    """--json for the second-level commands too, as on every command."""
    common = type(parser)(add_help=False)
    common.add_argument("--json", action="store_true", help="print one JSON object on stdout")
    return [common]


def _deleting(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--yes", action="store_true", help="confirm (required unless --dry-run)")
    parser.add_argument("--dry-run", action="store_true", help="show what would go; change nothing")


def _confirmed(options: argparse.Namespace) -> None:
    if not options.yes and not options.dry_run:
        raise CliError(
            "usage", "This deletes; add --yes (or --dry-run to see what would go).", status="usage"
        )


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
    _confirmed(options)
    with session.data() as data:
        library = data.library
        project = existing_project(data, options.project)
        if project.read_only:
            raise _read_only(project)
        members = library.project_firmware(project.id)
        if members and not options.with_firmware:
            raise CliError(
                "usage",
                f"{project.name} has {_count(len(members), 'firmware')}; add --with-firmware "
                "to delete them with it.",
                status="usage",
                firmware=[brief(library, f) for f in members],
            )
        deleted = [{"kind": "project", "id": project.id, "path": project.name}]
        deleted += [{"kind": "firmware", **brief(library, f)} for f in members]
        versions = sum(len(data.context.versions.for_firmware(f.id)) for f in members)
        freed = data.versions.freed_by_deleting(f.id for f in members)
        if not options.dry_run:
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
                f" with {_count(len(members), 'firmware')} and {_count(versions, 'version')}"
                f" ({size_text(freed)} freed)"
            )
        if options.dry_run:
            lines = [f"Would delete {text}"]
            lines += [f"  {item['path']}" for item in deleted[1:]]
            return out.result(result, "\n".join(lines))
        return out.result(result, f"Deleted {text}")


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
        try:
            project = data.library.rename_group(project.id, old, options.name)
        except DuplicateGroupError as exc:
            raise _taken(project, str(exc)) from exc
        except ValueError as exc:
            raise _name_error(exc) from exc
        new = options.name.strip()  # group names are not made unique: a taken one fails
        return out.result(project_json(project), f"Renamed group {old} to {new} in {project.name}")


def run_group_remove(options: argparse.Namespace, out: Output) -> int:
    _confirmed(options)
    with session.data() as data:
        library = data.library
        project = _writable(data, options.project)
        name = _group(project, options.name)
        members = [f for f in library.project_firmware(project.id) if f.device == name]
        ungrouped = [brief(library, f) for f in members]  # paths as they were
        if not options.dry_run:
            project = library.remove_group(project.id, name)
        result = {
            "project": project_json(project),
            "ungrouped": ungrouped,
            "dry_run": options.dry_run,
        }
        moved = f"; {_count(len(members), 'firmware')} " if members else ""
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
    """The project's group named `spec` (exact name first, then ignoring case);
    CliError not_found otherwise."""
    if spec in project.devices:
        return spec
    matches = [g for g in project.devices if g.casefold() == spec.casefold()]
    if len(matches) == 1:
        return matches[0]
    raise CliError(
        "not_found",
        f"{project.name} has no group {spec}.",
        status="usage",
        candidates=[{"name": g} for g in project.devices],
    )


def _taken(project: Project, name: str) -> CliError:
    return CliError("usage", f"{project.name} has a group {name} already.", status="usage")


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 or noun == "firmware" else f"{n} {noun}s"
