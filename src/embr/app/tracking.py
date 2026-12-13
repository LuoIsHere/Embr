"""Keep the shown state of firmware in step with their sources. One Tracker serves the sidebar
flags, the workspace and the flash button.

check() first compares a fingerprint (size and modification time of every source file)
with the previous check and returns the cached status when nothing changed; only then is
the source resolved again, hashing just the files whose stat changed. Tracking firmware
resolve through core.firmware.tracking (content-only changes are accepted and saved at
once); fixed firmware check their "path:" and "archive:" entries by name, path and hash.
"""

import copy
import dataclasses
import datetime
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from embr.app.context import AppContext
from embr.app.flashplan import PlanError
from embr.app.pio import FRAMEWORK_PKG_KEY, PIO_SECTION, PioConfigs
from embr.core.firmware.filecache import FileCache, Fingerprint, fingerprint
from embr.core.firmware.files import (
    FileState,
    confirm_entry,
    entry_file,
    entry_state,
    local_file,
    path_key,
)
from embr.core.firmware.import_idf import (
    FLASHER_ARGS,
    PROJECT_DESCRIPTION,
    BuildMissingError,
    IdfBuildError,
    configured_target,
    read_build,
    unbuilt_image,
)
from embr.core.firmware.import_pio import (
    APP_FILE,
    PLATFORMIO_INI,
    EnvRef,
    PioBuildError,
    env_key,
    env_ref,
    ini_envs,
    ini_files,
    is_built,
    read_env,
)
from embr.core.firmware.import_pio import BuildMissingError as PioBuildMissingError
from embr.core.firmware.kinds import EntryKind
from embr.core.firmware.model import Entry, Firmware, FlashParams, Source
from embr.core.firmware.tracking import (
    Change,
    DerivedBuild,
    EntryMark,
    Resolution,
    ResolveState,
    accept,
    digest,
    missing,
    resolve,
)
from embr.core.storage.documents import doc_str, doc_tables
from embr.i18n import LIST_SEPARATOR, N_

SETTLE_SECONDS = 2.0
"""A source file modified less than this long ago means a build is still writing."""


@dataclass(frozen=True)
class TrackStatus:
    firmware_id: str
    state: ResolveState
    """Fixed firmware use OK, NEEDS_CONFIRMATION (a file's content changed) and MISSING."""
    firmware: Firmware
    """What the workspace shows and a flash writes: the resolved copy for tracking
    firmware, the stored firmware for fixed ones."""
    changes: tuple[Change, ...]
    problems: tuple[str, ...]
    marks: Mapping[str, EntryMark]
    digest: str
    """tracking.digest() of `firmware`; the UI keeps the digest it displayed."""
    checked_at: datetime.datetime
    updated_at: datetime.datetime | None
    """When content changes were last followed automatically ("Build updated HH:MM:SS");
    None once mark_seen() was called or when nothing was followed."""
    idf_version: str | None = None
    configured_target: str | None = None
    entry_notes: Mapping[str, str] = dataclasses.field(default_factory=lambda: dict[str, str]())
    """Resolution.entry_notes (e.g. boot_app0.bin moved to the otadata partition)."""
    build_notes: tuple[str, ...] = ()
    """Resolution.build_notes (e.g. idedata.json not used and why)."""
    removed: tuple[Entry, ...] = ()
    """Resolution.removed: entries whose file left the build, shown marked missing."""
    files_updated: datetime.datetime | None = None
    """Newest modification time of the firmware's own files; None when it has none outside
    the archive."""
    env_gone: bool = False
    """Resolution.env_gone: platformio.ini no longer declares the followed env."""


def _files_updated(firmware: Firmware) -> datetime.datetime | None:
    """TrackStatus.files_updated: stats only. Build inputs that are no entries (sdkconfig,
    platformio.ini) and archived copies do not count."""
    paths = [p for e in firmware.entries if (p := local_file(e)) is not None]
    newest = fingerprint(paths).newest_mtime_ns
    return None if newest is None else datetime.datetime.fromtimestamp(newest / 1e9)


class BuildChangedError(PlanError):
    """Flash was pressed but the firmware is not what the UI showed: its digest changed,
    or a source file is still being written. No job is started and no record written."""

    def __init__(self, message: str, status: TrackStatus, *, building: bool) -> None:
        super().__init__(message)
        self.status = status
        self.building = building


class Tracker:
    def __init__(
        self,
        context: AppContext,
        *,
        cache: FileCache | None = None,
        clock: Callable[[], datetime.datetime] = datetime.datetime.now,
        pio: PioConfigs | None = None,
        persist: bool = True,
    ) -> None:
        """`pio` gives PIO firmware their configured target; None creates one without an
        on_ready callback. persist=False (the command line): a resolution check() accepts
        stays in this process and the firmware file is not written, because the GUI keeps
        its own copy and would overwrite it, or be overwritten; confirm() and
        set_build_dir(), which exist to change the file, raise RuntimeError."""
        self._ctx = context
        self._persist = persist
        self._pio = pio or PioConfigs()
        self._cache = cache or context.files
        self._clock = clock
        self._status: dict[str, TrackStatus] = {}
        self._prints: dict[str, Fingerprint] = {}
        self._inputs: dict[str, tuple[Path, ...]] = {}
        self._resolutions: dict[str, Resolution] = {}
        self._packages: dict[str, Path | None] = {}
        self._updated: dict[str, datetime.datetime] = {}

    def check(self, firmware_id: str, *, settle: bool = True) -> TrackStatus:
        """Stat the firmware's source files. Fingerprint unchanged since the last check
        (and no invalidate() since) -> the cached status, nothing read. Otherwise resolve
        again. A newest file younger than SETTLE_SECONDS -> BUILDING (not cached, so the
        next check looks again; tracking firmware only, a fixed firmware's changed file
        needs confirmation anyway); settle=False skips that rule (importing a build the
        user just picked). UPDATED resolutions are accepted and saved; updated_at is set.
        Raises KeyError for an unknown firmware."""
        cached = self._status.get(firmware_id)
        inputs = self._inputs.get(firmware_id)
        if (
            cached is not None
            and inputs is not None
            and fingerprint(inputs) == self._prints.get(firmware_id)
        ):
            return cached
        firmware = self._ctx.firmware.get(firmware_id)
        now = self._clock()
        status, inputs, resolution = self._evaluate(firmware, now)
        status = dataclasses.replace(status, files_updated=_files_updated(status.firmware))
        print_ = fingerprint(inputs)
        newest = print_.newest_mtime_ns
        settling = settle and firmware.source.tracking and newest is not None
        problem: str | None = None
        if settling and now.timestamp() - (newest or 0) / 1e9 < SETTLE_SECONDS:
            problem = N_("The build output changed moments ago; waiting for it to settle.")
        elif settling and (image := self._unbuilt(firmware)) is not None:
            problem = N_(
                f"{image} is older than the files it is built from. If no build is running, "
                "the last build may have been interrupted or those files changed after it; "
                "rebuild the project."
            )
        if problem is not None:
            building = dataclasses.replace(status, state=ResolveState.BUILDING, problems=(problem,))
            self._status[firmware_id] = building
            self._inputs[firmware_id] = inputs
            self._prints.pop(firmware_id, None)  # look again next time
            return building
        if resolution is not None:
            self._resolutions[firmware_id] = resolution
            if resolution.state == ResolveState.UPDATED or (
                resolution.state == ResolveState.OK and firmware.last_resolved is None
            ):
                accept(firmware, resolution)
                if self._persist:  # on the latest file: a rename meanwhile stays
                    self._ctx.firmware.update(firmware_id, lambda fw: accept(fw, resolution))
                if resolution.state == ResolveState.UPDATED:
                    self._updated[firmware_id] = now
                print_ = fingerprint(inputs)  # the TOML is not an input; files unchanged
        if not status.state.flashable:  # "Build updated" only describes a flashable build
            self._updated.pop(firmware_id, None)
        status = dataclasses.replace(status, updated_at=self._updated.get(firmware_id))
        self._status[firmware_id] = status
        self._inputs[firmware_id] = inputs
        if all(self._cache.agrees(stamp) for stamp in print_.stamps):
            self._prints[firmware_id] = print_
        else:  # a file changed after it was read: this status is already out of date
            self._prints.pop(firmware_id, None)
        return status

    @property
    def pio(self) -> PioConfigs:
        return self._pio

    def cached(self, firmware_id: str) -> TrackStatus | None:
        """The last status, without any file access; None before the first check."""
        return self._status.get(firmware_id)

    def invalidate(self, firmware_id: str) -> None:
        """The firmware itself changed (overrides, build directory, deleted):
        the next check() resolves again even with an unchanged fingerprint."""
        self._prints.pop(firmware_id, None)
        self._inputs.pop(firmware_id, None)

    def invalidate_project(self, project_root: Path) -> list[str]:
        """A `pio project config` result for `project_root` arrived (PioConfigs on_ready):
        invalidate every PIO firmware following an env of it and return their ids."""
        found = [f.id for f in self._following(project_root)]
        for firmware_id in found:
            self.invalidate(firmware_id)
        return found

    def env_candidates(self, firmware_id: str) -> tuple[str, ...]:
        """For a PIO firmware whose env platformio.ini no longer declares: the
        envs it does declare that are built and that no other firmware follows, in file
        order. One candidate is offered as "Follow env"; () while its env is still declared
        and for any other firmware."""
        firmware = self._ctx.firmware.get(firmware_id)
        ref = firmware.build_ref
        if firmware.source != Source.PIO_BUILD or ref is None or not ref.env:
            return ()
        root = Path(ref.path)
        declared = ini_envs(root)
        if ref.env in declared:
            return ()
        taken = {
            env_key(f.build_ref.env)
            for f in self._following(root)
            if f.id != firmware_id and f.build_ref is not None and f.build_ref.env
        }
        return tuple(
            env for env in declared if env_key(env) not in taken and is_built(EnvRef(root, env))
        )

    def _following(self, project_root: Path) -> list[Firmware]:
        """PIO firmware following an env of `project_root`."""
        key = path_key(project_root)
        return [
            f
            for f in self._ctx.firmware.all()
            if f.source == Source.PIO_BUILD
            and f.build_ref is not None
            and path_key(Path(f.build_ref.path)) == key
        ]

    def mark_seen(self, firmware_id: str) -> None:
        """The user left the firmware: clear updated_at and, after a followed content
        change, the "content changed" marks (they last until the next
        change of the build output or switching firmware)."""
        self._updated.pop(firmware_id, None)
        status = self._status.get(firmware_id)
        if status is not None and status.updated_at is not None:
            followed = status.state == ResolveState.UPDATED
            state = ResolveState.OK if followed else status.state
            marks = status.marks
            if followed:
                marks = {k: m for k, m in marks.items() if m != EntryMark.CHANGED}
            self._status[firmware_id] = dataclasses.replace(
                status, state=state, updated_at=None, marks=marks
            )

    def framework_package(self, firmware_id: str) -> Path | None:
        """The Arduino framework package the last read of a PlatformIO build used; None
        for other builds or when none was found."""
        return self._packages.get(firmware_id)

    def confirm(self, firmware_id: str) -> TrackStatus:
        """Accept a NEEDS_CONFIRMATION status (tracking.accept() for tracking firmware,
        files.confirm_entry() for fixed ones), save and check again. ValueError when the
        current state is not NEEDS_CONFIRMATION."""
        self._writable()
        status = self.check(firmware_id)
        if status.state != ResolveState.NEEDS_CONFIRMATION:
            raise ValueError(f"nothing to confirm ({status.state})")
        resolution = self._resolutions.get(firmware_id)

        def confirmed(firmware: Firmware) -> None:
            if firmware.source.tracking:
                assert resolution is not None  # a tracking firmware's check resolved it
                accept(firmware, resolution)
            else:
                for entry in firmware.entries:
                    if status.marks.get(entry.id) == EntryMark.CHANGED:
                        confirm_entry(entry, self._ctx.paths.archive)

        self._ctx.firmware.update(firmware_id, confirmed)
        self.invalidate(firmware_id)
        return self.check(firmware_id)

    def set_build_dir(self, firmware_id: str, path: Path) -> TrackStatus:
        """ "Change build folder" for a tracking firmware: store the new build_ref path and
        check. PIO firmware take an env build folder (`<project>/.pio/build/<env>`) and store
        its project root and env; import_pio.EnvDirError (a ValueError) for anything else.
        ValueError for fixed firmware."""
        self._writable()

        def moved(firmware: Firmware) -> None:
            if firmware.build_ref is None:
                raise ValueError(f"{firmware.name} does not follow a build")
            if firmware.source == Source.PIO_BUILD:  # .pio/build/<env>: EnvDirError
                ref = env_ref(path)
                firmware.build_ref.path, firmware.build_ref.env = str(ref.project_root), ref.env
            else:
                firmware.build_ref.path = str(path.resolve())

        self._ctx.firmware.update(firmware_id, moved)
        self.invalidate(firmware_id)
        return self.check(firmware_id)

    def _writable(self) -> None:
        if not self._persist:
            raise RuntimeError("this tracker does not write firmware files")

    def verify_for_flash(self, firmware_id: str, shown_digest: str | None) -> Firmware:
        """Check right before a flash. BUILDING, or a digest different from `shown_digest`
        (when given) -> BuildChangedError carrying the new status. A state that is not
        flashable -> PlanError with its problems or changes. Returns the firmware to plan."""
        status = self.check(firmware_id)
        if status.state == ResolveState.BUILDING:
            raise BuildChangedError(
                N_("The build output is still being written; flash again in a moment."),
                status,
                building=True,
            )
        if shown_digest is not None and status.digest != shown_digest:
            raise BuildChangedError(
                N_(
                    f"{status.firmware.name} changed since it was shown "
                    f"({status.checked_at:%H:%M:%S}); review it and press Flash again."
                ),
                status,
                building=False,
            )
        if not status.state.flashable:
            reasons = status.problems or tuple(c.message for c in status.changes[:3])
            why = STATE_TEXT[status.state]
            details = LIST_SEPARATOR.join(reasons)
            raise PlanError(N_(f"{status.firmware.name}: {why}. {details}"))
        return copy.deepcopy(status.firmware)

    # ---- evaluation -------------------------------------------------------------------

    def _evaluate(
        self, firmware: Firmware, now: datetime.datetime
    ) -> tuple[TrackStatus, tuple[Path, ...], Resolution | None]:
        if firmware.source == Source.IDF_BUILD:
            resolution, inputs = self._resolve_idf(firmware, now)
        elif firmware.source == Source.PIO_BUILD:
            resolution, inputs = self._resolve_pio(firmware, now)
        elif firmware.source.tracking:
            resolution = missing(firmware, N_("This firmware type cannot be resolved here"))
            inputs = ()
        else:
            return (*self._check_fixed(firmware, now), None)
        status = TrackStatus(
            firmware_id=firmware.id,
            state=resolution.state,
            firmware=resolution.firmware,
            changes=resolution.changes,
            problems=resolution.problems,
            marks=resolution.marks,
            digest=digest(resolution.firmware),
            checked_at=now,
            updated_at=None,
            idf_version=resolution.idf_version,
            configured_target=resolution.configured_target,
            entry_notes=resolution.entry_notes,
            build_notes=resolution.build_notes,
            removed=resolution.removed,
            env_gone=resolution.env_gone,
        )
        return status, inputs, resolution

    @staticmethod
    def _unbuilt(firmware: Firmware) -> str | None:
        """import_idf.unbuilt_image() of an IDF firmware's build directory: new libraries
        are compiled but the images are not linked yet (they stay unchanged for longer
        than SETTLE_SECONDS while the app links), so the build is still running."""
        if firmware.source != Source.IDF_BUILD or firmware.build_ref is None:
            return None
        try:
            return unbuilt_image(read_build(Path(firmware.build_ref.path)))
        except IdfBuildError:  # reported by the resolution itself
            return None

    def _resolve_idf(
        self, firmware: Firmware, now: datetime.datetime
    ) -> tuple[Resolution, tuple[Path, ...]]:
        if firmware.build_ref is None:
            return missing(firmware, N_("No build folder")), ()
        build_dir = Path(firmware.build_ref.path)
        fallback = (build_dir / FLASHER_ARGS, build_dir / PROJECT_DESCRIPTION)
        try:
            build = read_build(build_dir)
        except BuildMissingError:
            return missing(firmware, N_(f"{build_dir}: build output not found")), fallback
        except IdfBuildError as exc:  # half-written flasher_args.json, or now encrypted
            found = missing(firmware, str(exc))
            return dataclasses.replace(found, state=ResolveState.INCOMPLETE), fallback
        derived = DerivedBuild(
            files=build.files,
            declared_chips=tuple(c for c in (build.chip, build.target) if c),
            configured_target=configured_target(build.config_file),
            idf_version=build.idf_version,
            flash=FlashParams(build.flash_mode, build.flash_freq, build.flash_size),
            before=build.before,
            after=build.after,
            stub=build.stub,
            inputs=build.inputs,
        )
        resolution = resolve(
            firmware,
            derived,
            self._cache,
            now=now.isoformat(timespec="seconds"),
        )
        return resolution, build.inputs

    def _resolve_pio(
        self, firmware: Firmware, now: datetime.datetime
    ) -> tuple[Resolution, tuple[Path, ...]]:
        """import_pio.read_env() of build_ref (project root + env) with the env's config and
        configured target from the PioConfigs cache and the manual framework package
        (firmware.framework_pkg, else the global default, Library.framework_pkg_default()),
        then core tracking.resolve(). Env no longer in platformio.ini -> INCOMPLETE with
        env_gone (checked first, so also when its build folder is gone); build
        folder gone -> MISSING; an unreadable build -> INCOMPLETE. Inputs always include
        platformio.ini and its extra_configs files, so editing them re-resolves."""
        if firmware.build_ref is None or not firmware.build_ref.env:
            return missing(firmware, N_("No PlatformIO project and env")), ()
        ref = EnvRef(Path(firmware.build_ref.path), firmware.build_ref.env)
        # a folder has no stamp of its own: the files every build writes make a rebuild
        # after `pio run -t clean` (or a deleted build folder) visible
        fallback = (
            *ini_files(ref.project_root),
            ref.build_dir,
            *(ref.build_dir / name for name in _app_names(firmware)),
            ref.build_dir / "partitions.bin",
        )
        ini = ref.project_root / PLATFORMIO_INI
        if ini.is_file() and ref.env not in ini_envs(ref.project_root):
            gone = missing(firmware, N_(f"{PLATFORMIO_INI} no longer declares [env:{ref.env}]"))
            return (
                dataclasses.replace(gone, state=ResolveState.INCOMPLETE, env_gone=True),
                fallback,
            )
        manual = (
            firmware.framework_pkg or self._ctx.settings.get(PIO_SECTION, FRAMEWORK_PKG_KEY) or ""
        )
        try:
            build = read_env(
                ref,
                core=self._pio.core_dir,
                manual_package=manual,
                config=self._pio.env(ref),
                cache=self._cache,
            )
            self._packages[firmware.id] = build.package.path if build.package else None
        except PioBuildMissingError:
            return missing(firmware, N_(f"{ref.build_dir}: build output not found")), fallback
        except (PioBuildError, OSError) as exc:  # env removed from platformio.ini, bad files
            found = missing(firmware, str(exc))
            return dataclasses.replace(found, state=ResolveState.INCOMPLETE), fallback
        derived = DerivedBuild(
            files=build.files,
            declared_chips=(),
            configured_target=self._pio.target(ref),
            idf_version=None,
            flash=build.flash,
            before=None,
            after=None,
            stub=True,
            inputs=build.inputs,
            notes=build.notes,
            problems=build.problems,
        )
        resolution = resolve(
            firmware,
            derived,
            self._cache,
            now=now.isoformat(timespec="seconds"),
        )
        return resolution, build.inputs

    def _check_fixed(
        self, firmware: Firmware, now: datetime.datetime
    ) -> tuple[TrackStatus, tuple[Path, ...]]:
        marks: dict[str, EntryMark] = {}
        inputs: list[Path] = []
        problems: list[str] = []
        archive = self._ctx.paths.archive
        for entry in firmware.entries:
            path = entry_file(entry, archive)
            if path is None:
                continue
            inputs.append(path)
            state = entry_state(entry, archive, self._cache)
            if state == FileState.MISSING:
                marks[entry.id] = EntryMark.MISSING
                problems.append(f"{entry.name}: file missing")
            elif state == FileState.CHANGED:
                marks[entry.id] = EntryMark.CHANGED
                problems.append(f"{entry.name}: content changed")
        if EntryMark.MISSING in marks.values():
            state = ResolveState.MISSING
        elif marks:
            state = ResolveState.NEEDS_CONFIRMATION
        else:
            state = ResolveState.OK
        status = TrackStatus(
            firmware_id=firmware.id,
            state=state,
            firmware=firmware,
            changes=(),
            problems=tuple(problems),
            marks=marks,
            digest=digest(firmware),
            checked_at=now,
            updated_at=None,
        )
        return status, tuple(inputs)


def _app_names(firmware: Firmware) -> tuple[str, ...]:
    """File names of the app images last_resolved lists, else firmware.bin: the files a
    rebuild rewrites (a custom PROGNAME names the app after it)."""
    names = {
        doc_str(e, "name")
        for e in doc_tables(firmware.last_resolved or {}, "entries")
        if doc_str(e, "kind") == EntryKind.APP.value
    }
    return tuple(sorted(names)) or (APP_FILE,)


STATE_TEXT = {
    ResolveState.NEEDS_CONFIRMATION: N_("changes need confirmation"),
    ResolveState.TARGET_SWITCHED: N_("the target was switched; rebuild the project"),
    ResolveState.INCOMPLETE: N_("the build is incomplete"),
    ResolveState.MISSING: N_("the build output or a file is missing"),
    ResolveState.BUILDING: N_("the build is still being written"),
}
"""Why a firmware in that state is not flashable (short, translatable)."""
