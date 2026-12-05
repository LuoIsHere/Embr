"""What the panels need from the main window, so they do not import it."""

from collections.abc import Iterable
from typing import Protocol

from embr.app.context import AppContext
from embr.app.library import Library
from embr.app.locations import Location
from embr.ui.theme import Palette


class Owner(Protocol):
    @property
    def context(self) -> AppContext: ...

    @property
    def library(self) -> Library: ...

    @property
    def palette(self) -> Palette: ...

    def changed(self) -> None:
        """Data changed: refresh the tree, the workspace and the connection panel."""
        ...

    def note(self, level: str, text: str) -> None:
        """A line in the log panel for an action of the user; level: info, note, warning,
        error, ok, dim."""
        ...

    def select_firmware(self, firmware_id: str) -> None: ...

    def select_project(self, project_id: str) -> None: ...

    def identified_chip(self) -> str | None:
        """Chip of the last identification on the selected port, else None."""
        ...

    def identified_revision(self) -> int | None:
        """Its revision, major * 100 + minor (app.chips.board_revision()), else None."""
        ...

    def is_locked(self, firmware_id: str) -> bool:
        """True while the firmware is being flashed (editing is locked)."""
        ...

    def flashed_elsewhere(self, firmware_ids: Iterable[str]) -> bool:
        """True, after a notice, when another Embr process is flashing one of them; asked
        right before deleting."""
        ...

    def busy(self) -> bool:
        """True while any job runs (a read may be saving into a project)."""
        ...

    def show_log_segment(self, file_name: str, segment_id: str) -> None:
        """Show a record's section of its day's log in the log panel."""
        ...

    def firmware_action(self, name: str) -> None:
        """rename, duplicate, move, archive, backup, export, reveal, delete for the selected
        firmware."""
        ...

    def view_version(self, version_id: str) -> None:
        """Show a build version of the selected firmware in place of its current build."""
        ...

    def leave_version(self) -> None:
        """Back to the current build of the selected firmware."""
        ...

    def show_in_explorer(self, location: Location | None) -> None:
        """Show in Explorer; None: the place is gone since the menu was opened."""
        ...

    def export_project(self, project_id: str) -> None:
        """Export project… on the project page."""
        ...
