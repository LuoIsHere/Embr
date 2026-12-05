"""`import`: follow an ESP-IDF build folder, or envs of a PlatformIO project, as new tracking
firmware, in a project and group made when missing. All or nothing, as in the GUI."""

import argparse
from pathlib import Path

from embr.app.flashplan import PlanError
from embr.app.library import AlreadyTrackedError, Library
from embr.cli import session
from embr.cli.output import AddCommand, CliError, Output, posix
from embr.cli.select import brief, firmware_path, place
from embr.core.firmware.import_idf import IdfBuildError
from embr.core.firmware.import_pio import PioBuildError
from embr.core.firmware.model import Firmware
from embr.core.storage.names import check_name

PIO_INI = "platformio.ini"


def add(command: AddCommand) -> None:
    imported = command("import", "follow a build: new tracking firmware (all or nothing)")
    imported.add_argument(
        "--build-dir",
        required=True,
        metavar="PATH",
        help="an ESP-IDF build folder, a PlatformIO project folder (with --env), or "
        "<project>/.pio/build/<env>",
    )
    imported.add_argument(
        "--env",
        action="append",
        default=[],
        metavar="E",
        help="PlatformIO env to follow (repeat for several)",
    )
    imported.add_argument("--name", metavar="N", help="firmware name (one firmware only)")
    imported.add_argument("--project", metavar="P", help="project (name or ID; made if missing)")
    imported.add_argument("--group", metavar="G", help="group in the project (made if missing)")
    imported.set_defaults(run=run_import)


def _pio_target(path: Path, envs: list[str]) -> tuple[Path, list[str]] | None:
    """(project root, envs) for a PlatformIO path, None for anything else."""
    if path.parent.name == "build" and path.parent.parent.name == ".pio":
        if envs and envs != [path.name]:
            raise CliError(
                "usage", f"{posix(path)} is the build of env {path.name}.", status="usage"
            )
        return path.parents[2], [path.name]
    if (path / PIO_INI).is_file():
        if not envs:
            raise CliError(
                "usage", f"{posix(path)} is a PlatformIO project: add --env E.", status="usage"
            )
        return path, envs
    return None


def run_import(options: argparse.Namespace, out: Output) -> int:
    path = Path(options.build_dir).resolve()
    envs: list[str] = options.env
    pio = _pio_target(path, envs)
    if pio is None and envs:
        raise CliError(
            "usage", f"--env goes with a PlatformIO project ({PIO_INI}).", status="usage"
        )
    count = len(pio[1]) if pio is not None else 1
    if options.name is not None and count != 1:
        raise CliError("usage", "--name names one firmware; leave it out.", status="usage")
    # checked before anything is made: a refused name leaves the library as it was
    name = (options.name or "").strip()  # empty: the name the build gives
    try:
        check_name(name)
    except ValueError as exc:
        raise CliError("usage", f"{exc}.", status="usage") from exc
    with session.data() as data:
        library = data.library
        placement = place(data, options.project, options.group)
        try:
            if pio is None:
                created = [
                    library.import_idf(
                        path,
                        name=name,
                        project_id=placement.project_id,
                        device=placement.group,
                    )
                ]
            else:
                created = library.import_pio(
                    pio[0], pio[1], project_id=placement.project_id, device=placement.group
                )
                if name:
                    created = [library.rename_firmware(created[0].id, name)]
        except AlreadyTrackedError as exc:
            placement.undo(library)
            tracked = library.firmware(exc.firmware_id)
            raise CliError(
                "already_tracked",
                f"{posix(path)} is followed by {firmware_path(library, tracked)} already.",
                status="usage",
                firmware=brief(library, tracked),
            ) from exc
        except (IdfBuildError, PioBuildError, PlanError, ValueError) as exc:
            placement.undo(library)
            raise CliError("failed", str(exc)) from exc
        except BaseException:
            placement.undo(library)
            raise
        # as resolved: a tracking firmware's chip and entries come from its build
        firmware = [data.tracker.check(f.id).firmware for f in created]
        result = {
            "firmware": [_json(library, f) for f in firmware],
            "created": placement.created,
        }
        lines = [
            f"Imported {_origin(f)} ({f.source.value}, {f.chip or 'chip unknown'}) as "
            f"{firmware_path(library, f)} ({f.id})"
            for f in firmware
        ]
        if placement.created:
            lines.append("Created " + ", ".join(placement.created))
        return out.result(result, "\n".join(lines))


def _origin(firmware: Firmware) -> str:
    """What was imported: the env of a PlatformIO firmware, else the build folder's
    project (its parent's name)."""
    ref = firmware.build_ref
    if ref is None:
        return firmware.name
    if ref.env:
        return ref.env
    return Path(ref.path).parent.name or firmware.name


def _json(library: Library, firmware: Firmware) -> dict[str, object]:
    ref = firmware.build_ref
    return {
        **brief(library, firmware),
        "name": firmware.name,
        "source": firmware.source.value,
        "chip": firmware.chip,
        "build_dir": posix(ref.path) if ref is not None else None,
        "env": ref.env if ref is not None and ref.env else None,
    }
