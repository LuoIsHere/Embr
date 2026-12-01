"""Automatic backup: a tracking firmware with auto_snapshot on gets a version of every new
build the window checks (the selection's refreshes and the periodic rounds), without a
dialog. The copy runs on a worker thread as for Back up this build; failures are one log
line and the next check tries again."""

import contextlib
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer

from embr.app.flashplan import PlanError
from embr.app.tracking import BuildChangedError, TrackStatus
from embr.app.versions import BackupAbandonedError, Copied, Prepared
from embr.core.versions import Origin, Version
from embr.ui.window.actions import note_pruned

if TYPE_CHECKING:
    from embr.ui.window.main import EmbrWindow


def _start_thread(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="version-auto-copy", daemon=True).start()


class AutoBackup:
    def __init__(self, window: "EmbrWindow") -> None:
        self._window = window
        self._pending: list[str] = []
        """Firmware ids checked since the last pass, in order, each once."""
        self.start_thread: Callable[[Callable[[], None]], None] = _start_thread
        """Runs a backup's copy; tests replace it to copy at once."""

    def after_check(self, status: TrackStatus) -> None:
        """A check of the firmware finished (the one exit every check of the window passes):
        when it wants an automatic backup, start one on the next event loop pass, outside
        the refresh that is running now."""
        if not self._window.library.versions.wants_auto(status):
            return
        if status.firmware_id in self._pending:
            return
        self._pending.append(status.firmware_id)
        if len(self._pending) == 1:
            QTimer.singleShot(0, self._run)

    def _run(self) -> None:
        pending, self._pending = self._pending, []
        for firmware_id in pending:
            self._start(firmware_id)

    def _start(self, firmware_id: str) -> None:
        """Not during a job (the next check tries again) or while the firmware is locked."""
        w = self._window
        if w.closed or w.busy() or w.is_locked(firmware_id):
            return
        versions = w.library.versions
        try:
            status = w.library.tracker.check(firmware_id)
            if not versions.wants_auto(status):
                return
            prepared = versions.prepare(firmware_id)
        except (PlanError, KeyError):  # changed or deleted meanwhile; the next check decides
            return
        if isinstance(prepared, Version):
            return

        def work() -> None:
            try:
                result: Copied | BaseException = versions.copy(prepared)
            except BaseException as exc:  # handed to the GUI thread, which reports it
                result = exc
            with contextlib.suppress(RuntimeError):  # the window is gone
                w.dispatch(lambda: self._copied(prepared, result))

        self.start_thread(work)

    def _copied(self, prepared: Prepared, result: Copied | BaseException) -> None:
        w = self._window
        versions = w.library.versions
        name = prepared.firmware.name
        if isinstance(result, BaseException):
            versions.abandon(prepared)
            if not isinstance(result, BuildChangedError):
                raise result
            w.note("dim", f"[version] {name}: automatic backup skipped, {result}")
            return
        try:
            version = versions.commit(prepared, result, origin=Origin.AUTO)
        except KeyError:  # the firmware was deleted during the copy
            return
        except BackupAbandonedError as exc:
            w.note("warning", f"[version] {name}: automatic backup skipped, {exc}")
            return
        w.note("dim", f"[version] {name}: backed up automatically as #{version.seq}")
        note_pruned(w, name, versions.prune(version.firmware_id))
        w.changed()
