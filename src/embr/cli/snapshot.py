"""`snapshot`: back up the current build of a tracking firmware as a version (origin "cli"),
as Back up this build does; nothing new when the content is the same as the latest
version. Without questions and safe to repeat, so it can run after every build. Refused,
as in the GUI, for a read-only firmware and while an Embr process flashes it. A new
version runs the automatic clean-up (app.versions BuildVersions.prune) as in the GUI; the
numbers it removed are "pruned" in the JSON result. On unchanged content --pin pins the
version that holds it, and --note becomes its note only when it has none, so a note
written in the window is never replaced."""

import argparse

from embr.app.flashplan import PlanError
from embr.app.tracking import BuildChangedError
from embr.app.versions import BackupAbandonedError
from embr.cli import session
from embr.cli.output import AddCommand, CliError, Output
from embr.cli.query import version_json
from embr.cli.select import (
    add_target,
    brief,
    firmware_path,
    refuse_locked,
    refuse_unflashable,
    settled,
    target,
)
from embr.core.versions import Origin


def add(command: AddCommand) -> None:
    snapshot = command(
        "snapshot", "back up the current build as a version; same content: nothing new"
    )
    add_target(snapshot)
    snapshot.add_argument("--note", default="", metavar="TEXT", help="the version's note")
    snapshot.add_argument("--pin", action="store_true", help="pin the version")
    snapshot.set_defaults(run=run_snapshot)


def run_snapshot(options: argparse.Namespace, out: Output) -> int:
    with session.data() as data:
        firmware = target(options, data)
        if not firmware.source.tracking:
            raise CliError(
                "usage",
                f"{firmware.name} does not follow a build; only such firmware has versions.",
                status="usage",
            )
        refuse_locked(data, [firmware])
        refuse_unflashable(settled(data, firmware.id))
        store = data.context.versions
        before = store.latest(firmware.id)
        note = options.note.strip()
        try:
            version = data.versions.backup(firmware.id, origin=Origin.CLI, note=note)
        except KeyError as exc:  # another Embr process deleted it during the backup
            raise CliError(
                "not_found",
                f"{firmware_path(data.library, firmware)} was deleted during the backup.",
            ) from exc
        except BuildChangedError as exc:
            raise CliError("not_flashable", str(exc), status="refused", state="building") from exc
        except BackupAbandonedError as exc:
            raise CliError("backup_abandoned", str(exc)) from exc
        except PlanError as exc:  # its state changed since the check above
            raise CliError("not_flashable", str(exc), status="refused", state=None) from exc
        created = before is None or version.id != before.id
        pruned = data.versions.prune(firmware.id) if created else []
        if not created and note and not version.note:
            store.set_note(version.id, note)
        if options.pin and not version.pinned:
            store.set_pinned(version.id, True)
        version = store.get(version.id) or version
        versions = store.for_firmware(firmware.id)
        index = next(i for i, v in enumerate(versions) if v.id == version.id)
        previous = versions[index + 1] if index + 1 < len(versions) else None
        flashes = store.flash_counts(firmware.id).get(version.id, [])
        result = {
            **brief(data.library, firmware),
            "created": created,
            "version": version_json(version, previous, flashes),
            "pruned": [v.seq for v in pruned],
        }
        text = (
            f"Backed up {firmware.name} as #{version.seq} {version.name}"
            if created
            else f"Unchanged: the current build matches #{version.seq} {version.name}"
        )
        return out.result(result, text)
