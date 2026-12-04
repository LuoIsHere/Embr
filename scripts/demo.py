"""Open Embr on made-up data, to look at the window in its many states.

Builds a separate data root (default: <repo>/.demo; the real data in .run is not touched)
with projects, groups and firmware in different states (following an IDF build, a build
that changed since it was confirmed, fixed files, missing files, archived entries, build
versions) and flash records of every result, then starts Embr on it. Every run builds the
data again from the IDF builds in tests/fixtures.

    python scripts/demo.py              build the data and open Embr
    python scripts/demo.py --keep       open Embr on the data as it was left
    python scripts/demo.py --no-launch  build the data only
"""

import argparse
import datetime
import os
import shutil
import stat
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from embr.app.archiving import Archiver  # noqa: E402
from embr.app.context import AppContext, open_context  # noqa: E402
from embr.app.library import Library  # noqa: E402
from embr.app.versions import BuildVersions  # noqa: E402
from embr.core.firmware.tracking import ResolveState  # noqa: E402
from embr.core.history import FlashRecord, Operation, RecordEntry, RecordResult  # noqa: E402
from embr.core.storage import paths as storage_paths  # noqa: E402
from embr.core.storage.ids import new_id  # noqa: E402
from embr.core.storage.paths import AppPaths, prepare  # noqa: E402
from embr.core.versions import Origin  # noqa: E402

FIXTURES = REPO / "tests" / "fixtures" / "idf"
MARKER = ".embr-demo"
"""Written into the demo root: only a folder holding it is ever deleted for a rebuild."""
NOW = datetime.datetime.now().replace(microsecond=0)


def _build(root: Path, fixture: str, name: str) -> Path:
    """A copy of a fixture's IDF build folder, so the demo can change it."""
    target = root / "builds" / name
    shutil.copytree(FIXTURES / fixture, target)
    return target / "build"


class Repo:
    """A made-up IDF project under git, whose build folder the demo swaps for the fixture
    builds: versions backed up from it carry real commits, tags and dirty states."""

    def __init__(self, root: Path, name: str) -> None:
        self.folder = root / "builds" / name
        (self.folder / "main").mkdir(parents=True)
        (self.folder / ".gitignore").write_text("build/\n")
        (self.folder / "CMakeLists.txt").write_text("project(sensor_node)\n")
        self._source = self.folder / "main" / "sensor_main.c"
        self._source.write_text("void app_main(void) {}\n")
        self._git("init", "--quiet", "--initial-branch=main", days=60)

    @property
    def build(self) -> Path:
        return self.folder / "build"

    def use_build(self, fixture: str, *, days: float) -> Path:
        """The fixture's build in place of the current one, its project_path set to here,
        its files dated `days` ago: older than the moments tracking waits for a build to
        settle, and different at every swap (the file cache tells content apart by size and
        time)."""
        if self.build.exists():
            shutil.rmtree(self.build)
        shutil.copytree(FIXTURES / fixture / "build", self.build)
        description = self.build / "project_description.json"
        text = description.read_bytes().replace(b"<PROJECT_DIR>", self.folder.as_posix().encode())
        description.write_bytes(text)
        stamp = (NOW - datetime.timedelta(days=days)).timestamp()
        for file in self.build.rglob("*"):
            os.utime(file, (stamp, stamp))
        return self.build

    def commit(self, message: str, *, days: float, tag: str = "") -> None:
        self.edit(message)
        self._git("add", "--all", days=days)
        self._git("commit", "--quiet", "--message", message, days=days)
        if tag:
            self._git("tag", tag, days=days)

    def edit(self, line: str) -> None:
        """A change to a tracked file: until the next commit the tree is dirty."""
        with self._source.open("a", newline="\n") as file:
            file.write(f"// {line}\n")

    def _git(self, *args: str, days: float) -> None:
        stamp = _stamp(days)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env |= {
            "GIT_AUTHOR_NAME": "Demo",
            "GIT_AUTHOR_EMAIL": "demo@example.invalid",
            "GIT_COMMITTER_NAME": "Demo",
            "GIT_COMMITTER_EMAIL": "demo@example.invalid",
            "GIT_AUTHOR_DATE": stamp,
            "GIT_COMMITTER_DATE": stamp,
        }
        unsigned = ("-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false")
        command = ["git", *unsigned, "-C", str(self.folder), *args]
        subprocess.run(command, env=env, check=True, capture_output=True)


def _files(build: Path, root: Path, name: str) -> list[Path]:
    """Loose copies of a build's images, for fixed firmware."""
    folder = root / "files" / name
    folder.mkdir(parents=True)
    found: list[Path] = []
    for image in sorted(build.rglob("*.bin")):
        copy = folder / image.name
        shutil.copyfile(image, copy)
        found.append(copy)
    return found


def _stamp(days: float) -> str:
    return (NOW - datetime.timedelta(days=days)).isoformat(timespec="seconds")


def _record(
    context: AppContext,
    library: Library,
    firmware_id: str | None,
    days: float,
    result: RecordResult,
    *,
    operation: Operation = Operation.FLASH,
    port: str = "COM3",
    origin: str = "gui",
    refuse_reason: str | None = None,
) -> None:
    firmware = library.firmware(firmware_id) if firmware_id is not None else None
    project = (
        library.project(firmware.project_id)
        if firmware is not None and firmware.project_id is not None
        else None
    )
    entries = (
        tuple(
            RecordEntry(e.name, e.address or 0, "0" * 64, 4096, e.kind.value)
            for e in firmware.entries
            if e.enabled
        )
        if firmware is not None and operation == Operation.FLASH
        else ()
    )
    stamp = _stamp(days)
    context.history.add(
        FlashRecord(
            id=new_id(),
            operation=operation,
            timestamp=stamp,
            result=result,
            project_id=project.id if project is not None else None,
            project_name=project.name if project is not None else "",
            firmware_id=firmware_id,
            firmware_name=firmware.name if firmware is not None else "",
            device=firmware.device if firmware is not None else "",
            port=port,
            baud=460800,
            connection_type="uart_bridge",
            reset_before="default-reset",
            reset_after="hard-reset",
            chip_detected="esp32s3",
            chip_revision="v0.2",
            mac="02:00:00:00:00:01",  # a locally administered address: made up
            flash_size_detected="8MB",
            entries=entries,
            refuse_reason=refuse_reason,
            duration_ms=0 if result == RecordResult.REFUSED else 7300,
            esptool_version="5.1.0",
            log_file=f"{stamp[:10]}{'.cli' if origin == 'cli' else ''}.log",
            origin=origin,
        )
    )


def _writable_retry(function: Callable[[str], object], path: str, _error: BaseException) -> None:
    """Delete what git left read-only (its object files on Windows)."""
    os.chmod(path, stat.S_IWRITE)
    function(path)


def build(root: Path) -> None:
    if root.exists():
        if not (root / MARKER).is_file():
            sys.exit(f"{root} exists and is not a demo folder; not touching it")
        shutil.rmtree(root, onexc=_writable_retry)
    root.mkdir(parents=True)
    (root / MARKER).write_text("made by scripts/demo.py; deleted by the next run\n")
    paths = AppPaths(root)
    prepare(paths)
    context = open_context(paths)
    try:
        _fill(root, context)
    finally:
        context.close()


HISTORY = (
    # days ago, commit (tag), uncommitted change, fixture, origin, note, pinned
    (45, "", "", "", "esp32s3_hello", Origin.MANUAL, "First field release", True),
    (38, "Move to ESP-IDF 6.1", "", "", "esp32s3_hello_v61", Origin.AUTO, "", False),
    (
        34,
        "Fix the sensor timeout",
        "",
        "Try a longer timeout",
        "esp32s3_hello",
        Origin.CLI,
        "",
        False,
    ),
    (30, "Try the plain ESP32 boards", "", "", "esp32_hello", Origin.AUTO, "", False),
    (
        27,
        "Add the OTA partition",
        "v1.1",
        "",
        "esp32s3_ota_custom",
        Origin.MANUAL,
        "OTA layout for the field units",
        False,
    ),
    (20, "Log the battery voltage", "", "", "esp32s3_hello_v61", Origin.AUTO, "", False),
    (
        12,
        "Release 1.2",
        "v1.2",
        "",
        "esp32s3_hello",
        Origin.MANUAL,
        "Before the sensor fix: the humidity readings drift after a few hours in the sun,"
        " so the next build samples them differently. Flash this one back if the field"
        " units misbehave.",
        True,
    ),
    (5, "Sample the humidity every minute", "", "", "esp32s3_hello_v61", Origin.AUTO, "", False),
)
"""The versions of the main firmware, oldest first: each its own commit and build."""


def _history(context: AppContext, library: Library, firmware_id: str, repo: Repo) -> None:
    when = [NOW]
    versions = BuildVersions(context, library.tracker, clock=lambda: when[0])
    for days, message, tag, uncommitted, fixture, origin, note, pinned in HISTORY:
        if message:
            repo.commit(message, days=days, tag=tag)
        if uncommitted:
            repo.edit(uncommitted)
        repo.use_build(fixture, days=days)
        if library.tracker.check(firmware_id).state == ResolveState.NEEDS_CONFIRMATION:
            library.tracker.confirm(firmware_id)  # as the user does for a major change
        when[0] = NOW - datetime.timedelta(days=days)
        version = versions.backup(firmware_id, origin=origin, note=note)
        if pinned:
            context.versions.set_pinned(version.id, True)
    repo.commit("Keep the radio awake while joining", days=1)


def _fill(root: Path, context: AppContext) -> None:
    library = Library(context)

    # a project with groups: tracking, changed build, fixed files, an empty group
    station = library.create_project("Weather station", "Outdoor sensor node, rev C boards")
    for group in ("Main board", "Display", "Radio"):
        library.add_group(station.id, group)
    repo = Repo(root, "main")
    repo.commit("Read the temperature sensor", days=45, tag="v1.0")
    main = library.import_idf(
        repo.use_build("esp32s3_hello", days=45),
        name="Sensor node",
        project_id=station.id,
        device="Main board",
    )
    library.set_param(main.id, "notes", "Release candidate for the spring batch")
    library.set_param(main.id, "tags", ["release", "s3"])
    _history(context, library, main.id, repo)
    repo.use_build("esp32s3_hello", days=0.5)  # the build changes after the last version
    factory = library.create_from_files(
        _files(FIXTURES / "esp32s3_hello" / "build", root, "factory"),
        station.id,
        "Main board",
        "Factory image",
    )
    display = library.import_idf(
        _build(root, "esp32p4_rev3_hello", "display"),
        name="Display",
        project_id=station.id,
        device="Display",
    )
    library.import_idf(
        _build(root, "esp32p4_rev1_hello", "display-rev1"),
        project_id=station.id,
        device="Display",
        name="Display (rev 1 boards)",
    )
    lost_files = _files(FIXTURES / "esp32_hello" / "build", root, "lost")
    lost = library.create_from_files(lost_files, station.id, name="Field test build")
    lost_files[-1].unlink()  # shows as missing files

    # a project without groups, with archived entries and a long name
    bench = library.create_project(
        "Bench tools and calibration firmware for the production line", "Kept for the line"
    )
    ota = library.import_idf(
        _build(root, "esp32s3_ota_custom", "ota"), name="OTA loader", project_id=bench.id
    )
    archived = library.create_from_files(
        _files(FIXTURES / "esp32_hello" / "build", root, "archived"),
        bench.id,
        name="Calibration 2.3",
    )
    archiver = Archiver(context, library.tracker)
    for entry in library.firmware(archived.id).entries:
        archiver.archive_entry(archived.id, entry.id)
    library.create_project("Empty project")

    # standalone firmware, names that sort by number
    for number in (2, 10, 1):
        library.create_from_files(
            _files(FIXTURES / "esp32_hello" / "build", root, f"blink-{number}"),
            name=f"Blink test {number}",
        )
    esp32 = library.import_idf(_build(root, "esp32_hello", "esp32"), name="ESP32 hello")

    # flash records of every kind, over the last weeks
    _record(context, library, main.id, 0.1, RecordResult.OK)
    _record(context, library, main.id, 1.2, RecordResult.FAILED, port="COM5")
    _record(context, library, main.id, 2.5, RecordResult.CANCELLED)
    _record(
        context,
        library,
        main.id,
        3.0,
        RecordResult.REFUSED,
        refuse_reason="the board is an ESP32-C3, the firmware is for an ESP32-S3",
    )
    _record(context, library, main.id, 6.0, RecordResult.OK, origin="cli")
    _record(context, library, factory.id, 9.0, RecordResult.OK)
    _record(context, library, display.id, 4.0, RecordResult.OK, port="COM7")
    _record(context, library, ota.id, 12.0, RecordResult.FAILED)
    _record(context, library, esp32.id, 20.0, RecordResult.OK)
    _record(context, library, None, 5.0, RecordResult.OK, operation=Operation.ERASE)
    _record(context, library, lost.id, 30.0, RecordResult.OK)
    context.history.record_selection(display.id, _stamp(0.5))
    context.history.record_selection(esp32.id, _stamp(0.05))


def launch(root: Path) -> int:
    """Start Embr as `embr` does, on `root` instead of .run."""
    storage_paths.default_root = lambda: root  # read by run_gui() when it starts
    from embr.main import run_gui

    return run_gui()


def main() -> int:
    parser = argparse.ArgumentParser(description="Open Embr on made-up data.")
    parser.add_argument("--root", type=Path, default=REPO / ".demo", help="demo data folder")
    parser.add_argument("--keep", action="store_true", help="use the data as it was left")
    parser.add_argument("--no-launch", action="store_true", help="build the data only")
    options = parser.parse_args()
    root = options.root.resolve()
    if not (options.keep and root.exists()):
        build(root)
        print(f"demo data in {root}")
    return 0 if options.no_launch else launch(root)


if __name__ == "__main__":
    sys.exit(main())
