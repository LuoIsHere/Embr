"""Naming a firmware on the command line: its id, its path PROJECT/GROUP/NAME (PROJECT/NAME
when it has no group, NAME for standalone firmware; names cannot contain "/", see
core.storage.names), or --build-dir, the build folder a tracking firmware follows."""

import argparse
import copy
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from embr.app.library import Library
from embr.app.operations import firmware_in_jobs
from embr.app.tracking import STATE_TEXT, TrackStatus
from embr.cli.output import CliError, posix
from embr.cli.session import Data
from embr.core.firmware.model import Firmware
from embr.core.firmware.tracking import ResolveState
from embr.core.project import Project
from embr.core.serial import ConnectionType, PortInfo, list_ports
from embr.core.storage.ids import is_id
from embr.core.versions import Version

FW_HELP = (
    "firmware ID, or PROJECT/GROUP/NAME (PROJECT/NAME without a group, NAME for standalone "
    "firmware); names ignore case"
)
BUILD_DIR_HELP = (
    "the build folder the firmware follows: an ESP-IDF build folder, or "
    "<project>/.pio/build/<env> for PlatformIO"
)
VERSION_HELP = "a stored build version (#N)"
COMMIT_HELP = "the stored build version made from this git commit (4 to 64 hex digits)"
COMMIT = re.compile(r"[0-9a-fA-F]{4,64}")
"""A commit hash or an abbreviation of it: 4 hex digits is the shortest git abbreviates to,
64 the length of a SHA-256 commit."""


def add_target(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("firmware", nargs="?", metavar="FW", help=FW_HELP)
    parser.add_argument("--build-dir", metavar="PATH", help=BUILD_DIR_HELP)


def firmware_path(library: Library, firmware: Firmware) -> str:
    """PROJECT/GROUP/NAME, PROJECT/NAME or NAME."""
    if firmware.project_id is None:
        return firmware.name
    try:
        project = library.project(firmware.project_id).name
    except KeyError:
        return firmware.name
    return "/".join(part for part in (project, firmware.device, firmware.name) if part)


def brief(library: Library, firmware: Firmware) -> dict[str, Any]:
    """How a firmware is named in JSON output and in candidate lists."""
    return {"id": firmware.id, "path": firmware_path(library, firmware)}


def target(options: argparse.Namespace, data: Data) -> Firmware:
    """The firmware the options name. CliError (usage, not_found, ambiguous; exit code 2)
    otherwise."""
    spec: str | None = options.firmware
    build_dir: str | None = options.build_dir
    if (spec is None) == (build_dir is None):
        raise CliError("usage", "Name one firmware: FW or --build-dir PATH.", status="usage")
    library = data.library
    every = data.context.firmware.all()
    if build_dir is not None:
        return _by_build_dir(library, Path(build_dir))
    assert spec is not None
    if is_id(spec):
        found = next((f for f in every if f.id == spec), None)
        if found is not None:
            return found
    key = spec.casefold()
    matches = [f for f in every if firmware_path(library, f).casefold() == key]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise CliError(
            "ambiguous",
            f"{len(matches)} firmware are named {spec}; use one of their IDs.",
            status="usage",
            candidates=[brief(library, f) for f in matches],
        )
    last = key.rsplit("/", 1)[-1]
    near = [f for f in every if last and last in f.name.casefold()]
    raise CliError(
        "not_found",
        f"No firmware is named {spec}." + (" Similar: see candidates." if near else ""),
        status="usage",
        candidates=[brief(library, f) for f in near],
    )


def _by_build_dir(library: Library, folder: Path) -> Firmware:
    resolved = folder.resolve()
    if resolved.parent.name == "build" and resolved.parent.parent.name == ".pio":
        found = library.tracking_firmware_for_env(resolved.parents[2], resolved.name)
    else:
        found = library.tracking_firmware_for(resolved)
    if found is None:
        raise CliError(
            "not_found", f"No firmware follows {posix(resolved)}.", status="usage", candidates=[]
        )
    return found


def commit_arg(text: str) -> str:
    """A --commit value (argparse type), in lowercase as git_commit is stored."""
    if not COMMIT.fullmatch(text):
        raise argparse.ArgumentTypeError(f"not a commit hash of 4 to 64 hex digits: {text}")
    return text.lower()


def add_version_choice(parser: argparse.ArgumentParser) -> None:
    """--version N or --commit HASH: a stored version instead of the current build."""
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--version", type=int, metavar="N", help=VERSION_HELP)
    which.add_argument("--commit", type=commit_arg, metavar="HASH", help=COMMIT_HELP)


def add_flash_options(parser: argparse.ArgumentParser) -> None:
    """What to write and where: shared by `command` and `flash`."""
    add_target(parser)
    parser.add_argument("--port", required=True, metavar="PORT", help="serial port, e.g. COM7")
    add_version_choice(parser)
    parser.add_argument(
        "--erase-all",
        action="store_true",
        help="erase the whole flash first (never taken from the firmware's own setting)",
    )
    parser.add_argument("--baud", type=int, metavar="B", help="baud rate (UART bridges only)")


def port_of(device: str) -> PortInfo:
    """The listed serial port named `device` (case ignored), or one of unknown connection
    when it is not listed (the job then fails to open it, as esptool would)."""
    found = next((p for p in list_ports() if p.device.casefold() == device.casefold()), None)
    return found or PortInfo(device, None, None, None, "", ConnectionType.UNKNOWN, None)


def flash_target(
    options: argparse.Namespace, data: Data
) -> tuple[Firmware, Version | None, TrackStatus | None]:
    """The firmware object a flash writes (chosen_build()); erase_all is --erase-all,
    whatever the firmware's own setting."""
    firmware, version, status = chosen_build(options, data)
    firmware.erase_all = bool(options.erase_all)
    return firmware, version, status


def chosen_build(
    options: argparse.Namespace, data: Data
) -> tuple[Firmware, Version | None, TrackStatus | None]:
    """A copy of what the options name: a stored version (--version N or --commit HASH; no
    build check), or the current build, checked as the GUI checks it right before a flash
    (CliError needs_confirmation or not_flashable, exit code 3, when it cannot be
    flashed)."""
    source = target(options, data)
    version = stored_version(data, source, options.version, options.commit)
    status: TrackStatus | None = None
    if version is not None:
        firmware = data.versions.as_firmware(version)
    else:
        status = settled(data, source.id)
        refuse_unflashable(status)
        firmware = copy.deepcopy(status.firmware)
    return firmware, version, status


def stored_version(
    data: Data, firmware: Firmware, seq: int | None, commit: str | None
) -> Version | None:
    """Version #seq, or the one made from `commit` (commit_version()); None when neither is
    given."""
    if seq is not None:
        return numbered_version(data, firmware, seq)
    if commit is not None:
        return commit_version(data, firmware, commit)
    return None


def version_brief(version: Version) -> dict[str, Any]:
    """How a version is named in candidate lists."""
    return {
        "seq": version.seq,
        "name": version.name,
        "git_commit": version.git_commit,
        "git_describe": version.git_describe,
        "git_dirty": version.git_dirty,
        "created_at": version.created_at,
        "note": version.note,
    }


COMMIT_CANDIDATES = 10
"""How many versions a commit that matches none lists (the newest ones that have a
commit), so a mistyped hash can be compared with the stored ones."""


def made_from(version: Version, commit: str) -> bool:
    """The version's git commit starts with `commit` (lowercase hex). A version made outside
    a git repository has no commit and is made from none."""
    return bool(version.git_commit) and version.git_commit.lower().startswith(commit)


def commit_version(data: Data, firmware: Firmware, commit: str) -> Version:
    """The one version made from `commit` (a hash or its start, lowercase). Several versions
    can share a commit (builds of uncommitted changes, changed settings): then CliError
    ambiguous (exit code 2) with all of them as candidates, as none is picked for the user;
    CliError not_found (exit code 2) when none matches."""
    every = data.context.versions.for_firmware(firmware.id)  # newest first
    matches = [v for v in every if made_from(v, commit)]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise CliError(
            "ambiguous",
            f"{len(matches)} versions of {firmware.name} were made from commit {commit}; "
            "use --version N with one of their numbers.",
            status="usage",
            candidates=[version_brief(v) for v in matches],
        )
    stored = [v for v in every if v.git_commit]
    raise CliError(
        "not_found",
        f"{firmware.name} has no version made from commit {commit}.",
        status="usage",
        candidates=[version_brief(v) for v in stored[:COMMIT_CANDIDATES]],
    )


def numbered_version(data: Data, firmware: Firmware, seq: int) -> Version:
    """Version #seq of the firmware; CliError not_found (exit code 2) when there is none."""
    found = next((v for v in data.context.versions.for_firmware(firmware.id) if v.seq == seq), None)
    if found is None:
        raise CliError(
            "not_found", f"{firmware.name} has no version #{seq}.", status="usage", candidates=[]
        )
    return found


def refuse_locked(data: Data, firmware: Iterable[Firmware]) -> None:
    """Before changing firmware (or their versions or entries): CliError failed when a
    newer Embr wrote one (read-only here), firmware_busy (exit code 1) when an Embr process
    (the window or a command line) is flashing one, as the window locks a firmware it
    flashes."""
    chosen = list(firmware)
    for f in chosen:
        if f.read_only:
            raise CliError("failed", f"{f.name} was written by a newer Embr and is read-only here.")
    flashing = firmware_in_jobs(data.context.paths)
    for f in chosen:
        if f.id in flashing:
            raise CliError(
                "firmware_busy",
                f"{firmware_path(data.library, f)} is being flashed on {flashing[f.id]}; "
                "change it when that has finished.",
                port=flashing[f.id],
                firmware=brief(data.library, f),
            )


SETTLE_WAIT_S = 10.0
"""How long a command waits for a build that is still being written (a post-build hook
runs right after the build, within app.tracking.SETTLE_SECONDS of its last write)."""
SETTLE_POLL_S = 0.5


def settled(data: Data, firmware_id: str) -> TrackStatus:
    """Tracker.check(), looking again while the build output is still being written, for up
    to SETTLE_WAIT_S; then the status as it is (still BUILDING after that long)."""
    status = data.tracker.check(firmware_id)
    deadline = time.monotonic() + SETTLE_WAIT_S
    while status.state == ResolveState.BUILDING and time.monotonic() < deadline:
        time.sleep(SETTLE_POLL_S)
        status = data.tracker.check(firmware_id)
    return status


def refuse_unflashable(status: TrackStatus) -> None:
    """CliError (exit code 3) when the checked build cannot be flashed."""
    if status.state.flashable:
        return
    name = status.firmware.name
    if status.state == ResolveState.NEEDS_CONFIRMATION:
        raise CliError(
            "needs_confirmation",
            f"{name}: the build changed in a way that needs confirming. Confirm the changes in "
            "the Embr window first.",
            status="refused",
            changes=[c.message for c in status.changes],
        )
    reasons = "; ".join(status.problems)
    raise CliError(
        "not_flashable",
        f"{name}: {STATE_TEXT[status.state]}" + (f" ({reasons})" if reasons else "") + ".",
        status="refused",
        state=status.state.value,
    )


def address_arg(text: str) -> int:
    """An address or size option: decimal or 0x hex, not negative (argparse type)."""
    try:
        value = int(text, 0)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text}") from None
    if value < 0:
        raise argparse.ArgumentTypeError(f"not a number of 0 or more: {text}")
    return value


def output_file(text: str, force: bool) -> Path:
    """The file a command writes (absolute). CliError exists (exit code 2) when it is there
    already and --force is not given; usage when it is a folder."""
    path = Path(text).resolve()
    if path.is_dir():
        raise CliError("usage", f"{posix(path)} is a folder; name a file.", status="usage")
    if path.exists() and not force:
        raise CliError(
            "exists",
            f"{posix(path)} exists; add --force to replace it.",
            status="usage",
            path=posix(path),
        )
    return path


def project_named(data: Data, spec: str) -> Project | None:
    """The project with the ID or the name `spec` (case ignored); None when there is none.
    CliError ambiguous (exit code 2) when names differ only in case."""
    every = data.context.projects.all()
    if is_id(spec):
        found = next((p for p in every if p.id == spec), None)
        if found is not None:
            return found
    matches = [p for p in every if p.name.casefold() == spec.casefold()]
    if len(matches) > 1:
        raise CliError(
            "ambiguous",
            f"{len(matches)} projects are named {spec}; use one of their IDs.",
            status="usage",
            candidates=[{"id": p.id, "name": p.name} for p in matches],
        )
    return matches[0] if matches else None


def existing_project(data: Data, spec: str) -> Project:
    """project_named(), CliError not_found (exit code 2, every project as a candidate) when
    there is none."""
    found = project_named(data, spec)
    if found is None:
        raise CliError(
            "not_found",
            f"No project is named {spec}.",
            status="usage",
            candidates=[{"id": p.id, "name": p.name} for p in data.context.projects.all()],
        )
    return found


@dataclass
class Placement:
    """Where new firmware go: a project (None: standalone) and a group in it, made when
    missing. undo() removes what place() made, when the firmware are not created after
    all."""

    project_id: str | None = None
    group: str = ""
    created: list[str] = field(default_factory=list[str])
    """What was made, as printed: "project Station", "group board"."""
    new_project: bool = False
    new_group: bool = False

    def undo(self, library: Library) -> None:
        if self.project_id is None:
            return
        if self.new_project:
            library.delete_project(self.project_id)
        elif self.new_group:
            library.remove_group(self.project_id, self.group)


def known_group(project: Project, spec: str) -> str | None:
    """The project's group named `spec`: the exact name first, then the only one whose name
    matches ignoring case, as other names on the command line; None when no group matches.
    CliError usage when several groups match ignoring case but none exactly."""
    if spec in project.devices:
        return spec
    matches = [g for g in project.devices if g.casefold() == spec.casefold()]
    if len(matches) > 1:
        raise CliError(
            "usage",
            f"{project.name} has several groups named {spec} ignoring case; give the exact name.",
            status="usage",
            candidates=[{"name": g} for g in matches],
        )
    return matches[0] if matches else None


def place(data: Data, project: str | None, group: str | None) -> Placement:
    """The project (name or ID) and group new firmware go to, made when missing: a new
    project takes `project` as its name; an existing group is found as known_group() finds
    it. CliError usage for a group without a project or a name a project or group cannot
    have."""
    if project is None:
        if group:
            raise CliError("usage", "--group needs --project.", status="usage")
        return Placement()
    library = data.library
    placement = Placement()
    found = project_named(data, project)
    try:
        if found is None:
            found = library.create_project(project)
            placement.new_project = True
            placement.created.append(f"project {found.name}")
        placement.project_id = found.id
        if group:
            group = known_group(found, group) or group
            placement.group = group
            if group not in found.devices:
                library.add_group(found.id, group)
                placement.new_group = True
                placement.created.append(f"group {group}")
    except ValueError as exc:
        placement.undo(library)
        raise CliError("usage", str(exc), status="usage") from exc
    return placement
