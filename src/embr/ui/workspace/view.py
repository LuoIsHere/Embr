"""One firmware's page: header, banner and the tabs (Versions only for tracking firmware)."""

import html

from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from embr.app.chips import firmware_mcus
from embr.app.tracking import TrackStatus
from embr.core import chipinfo
from embr.core.firmware.model import Firmware, Source
from embr.core.firmware.tracking import ChangeKind, EntryMark, ResolveState
from embr.core.versions import Version
from embr.i18n import ITEM_SEPARATOR, LIST_SEPARATOR, N_, tr
from embr.ui import effects, motion
from embr.ui.owner import Owner
from embr.ui.theme import Palette
from embr.ui.widgets import Segmented
from embr.ui.workspace.entries import EntriesTab
from embr.ui.workspace.header import Banner
from embr.ui.workspace.params import ParamsTab
from embr.ui.workspace.records import RecordsTab
from embr.ui.workspace.versions import VersionsTab

VERSIONS_TAB = 3


class FirmwareView(QWidget):
    """Header, banner, tabs and the tab pages for one firmware."""

    def __init__(self, owner: Owner) -> None:
        super().__init__()
        self._owner = owner
        self.banner = Banner()
        self.banner.action.clicked.connect(self._banner_action)
        self.tabs = QHBoxLayout()
        self.tabs.setContentsMargins(16, 12, 16, 4)
        self.tabs.setSpacing(0)
        self.segments = Segmented()
        self.tab_group = self.segments.group
        self.pages = QStackedWidget()
        self.entries = EntriesTab(owner)
        self.params = ParamsTab(owner)
        self.records = RecordsTab(owner)
        self.versions = VersionsTab(owner)
        for index, (name, page) in enumerate(
            (
                (N_("Entries"), self.entries),
                (N_("Parameters"), self.params),
                (N_("Records"), self.records),
                (N_("Versions"), self.versions),
            )
        ):
            tab_button = self.segments.add(tr(name), index)
            tab_button.setChecked(index == 0)
            self.pages.addWidget(_scrolling(page))
        self.tabs.addWidget(self.segments)
        self.tabs.addStretch(1)
        self.tab_group.idClicked.connect(self._switch_tab)
        tab_line = QWidget()
        tab_line.setLayout(self.tabs)
        body = self._body = QVBoxLayout()
        body.setContentsMargins(16, 0, 16, 0)
        body.addWidget(self.banner)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(tab_line)
        layout.addLayout(body)
        layout.addWidget(self.pages, 1)
        self._firmware: Firmware | None = None

    def _switch_tab(self, index: int) -> None:
        if index != self.pages.currentIndex():
            effects.fade_out(self.pages, motion.FAST)
        self.pages.setCurrentIndex(index)

    def apply_palette(self, p: Palette) -> None:
        self.segments.set_colors(p.sunken, p.raised, p.line_strong)
        self.banner.apply_palette(p)
        self.records.apply_palette(p)

    def show_firmware(
        self, status: TrackStatus, viewing: tuple[Version, Firmware] | None = None
    ) -> None:
        """`viewing`: a build version and its firmware object, shown in the banner and the
        entries (read-only) instead of the current build; the other tabs stay the
        firmware's."""
        firmware = status.firmware
        self._firmware = firmware
        if viewing is not None:
            version, shown = viewing
            text = tr(
                f"Viewing version #{version.seq} <b>{html.escape(version.name)}</b> (read-only)"
            )
            other = self._other_target(shown, firmware)
            self.banner.show_text(
                f"{text} {other}" if other else text,
                tr("Back to current build"),
                "leave_version",
            )
            self.banner.action.setEnabled(True)
            self.entries.show_firmware(shown, {}, viewing=True)
        else:
            if firmware.source.tracking:
                self._tracking_banner(status)
            else:
                self._fixed_banner(status)
            self.banner.action.setEnabled(not self._owner.is_locked(firmware.id))
            self.entries.show_firmware(firmware, status.marks, status.entry_notes, status.removed)
            self.entries.show_backup(status)
        self.params.show_firmware(firmware)
        self.records.show_firmware(firmware)
        self._show_versions(status)
        # the gap above a banner only while one is shown: the page has its own top margin
        self._body.setContentsMargins(16, 0 if self.banner.isHidden() else 8, 16, 0)

    def _other_target(self, shown: Firmware, firmware: Firmware) -> str:
        """For the banner of a viewed version: what it and the current build are built for,
        when the two differ (flashing it puts another build on the board); else ""."""
        context = self._owner.context
        separator = tr(ITEM_SEPARATOR)
        old = separator.join(m.label for m in firmware_mcus(context, shown))
        now = separator.join(m.label for m in firmware_mcus(context, firmware))
        if not old or not now or old == now:
            return ""
        return tr(f"It is built for {old}, the current build for {now}.")

    def _show_versions(self, status: TrackStatus) -> None:
        """Only tracking firmware have versions: for others the tab is hidden, and when it
        was the open one the page goes back to Entries."""
        tab = self.tab_group.button(VERSIONS_TAB)
        tracking = status.firmware.source.tracking
        tab.setVisible(tracking)
        if tracking:
            self.versions.show_firmware(status)
        elif self.pages.currentIndex() == VERSIONS_TAB:
            self.tab_group.button(0).setChecked(True)
            self.pages.setCurrentIndex(0)

    def _fixed_banner(self, status: TrackStatus) -> None:
        entries = status.firmware.entries
        missing = [
            html.escape(e.name) for e in entries if status.marks.get(e.id) == EntryMark.MISSING
        ]
        changed = [
            html.escape(e.name) for e in entries if status.marks.get(e.id) == EntryMark.CHANGED
        ]
        if missing:
            self.banner.show_text(
                tr(
                    f"Files missing: {', '.join(missing)}. Re-locate them (right-click an entry) "
                    "or remove the entries; flashing is blocked until then."
                )
            )
        elif changed:
            self.banner.show_text(
                tr(
                    f"File contents changed on disk since the last check: {', '.join(changed)}. "
                    "Flashing is blocked until you confirm the list below."
                ),
                tr("Confirm entries"),
                "confirm",
            )
        else:
            self.banner.hide()

    def _tracking_banner(self, status: TrackStatus) -> None:
        firmware = status.firmware
        # joined with the translated separator: a placeholder takes in no "; " list
        problems = html.escape(tr(LIST_SEPARATOR).join(tr(p) for p in status.problems))
        rebuild = (
            tr("Rebuild the env in PlatformIO")
            if firmware.source == Source.PIO_BUILD
            else tr("Run <code>idf.py build</code>")
        )
        if status.env_gone:  # offer the one env it may have been renamed to
            env = html.escape((firmware.build_ref.env if firmware.build_ref else None) or "")
            text = tr(f"platformio.ini no longer declares [env:{env}]. It may have been renamed.")
            candidates = self._owner.library.tracker.env_candidates(firmware.id)
            if len(candidates) == 1:
                self.banner.show_text(text, tr(f"Follow env {candidates[0]}"), "follow_env")
            else:
                self.banner.show_text(text, tr("Change build folder…"), "directory")
        elif status.state == ResolveState.TARGET_SWITCHED:
            self.banner.show_text(
                tr(
                    f"Target switched, rebuild needed: the configuration targets "
                    f"<b>{chipinfo.display_name(status.configured_target or '')}</b>, the build "
                    f"output is still <b>{chipinfo.display_name(firmware.chip or '')}</b>. "
                    f"{rebuild}; flashing, archiving and merging are blocked until then."
                )
            )
        elif status.state == ResolveState.INCOMPLETE:
            self.banner.show_text(
                tr(
                    f"Build incomplete: {problems}. Wait for the build to finish or rebuild; "
                    "flashing is blocked."
                )
            )
        elif status.state == ResolveState.BUILDING:
            self.banner.show_text(tr("The build output is being written; checking again shortly."))
        elif status.state == ResolveState.MISSING:
            resolved = (firmware.last_resolved or {}).get("resolved_at")
            when = str(resolved).replace("T", " ")
            self.banner.show_text(
                tr(
                    f"{problems}. Last resolved {when}; the entries below are that snapshot and "
                    "cannot be flashed until the build folder exists again."
                )
                if resolved
                else tr(
                    f"{problems}. Never resolved; flashing is blocked until the build folder "
                    "exists again."
                ),
                tr("Change build folder…"),
                "directory",
            )
        elif status.state == ResolveState.NEEDS_CONFIRMATION:
            first = [c for c in status.changes if c.kind != ChangeKind.GROUP_HINT]
            lines = "".join(f"<br>•&nbsp;{html.escape(tr(c.message))}" for c in first[:8])
            more = tr(f"<br>…and {len(first) - 8} more") if len(first) > 8 else ""
            hint = (
                tr("<br>The group may need adjusting.")
                if any(c.kind == ChangeKind.GROUP_HINT for c in status.changes)
                else ""
            )
            self.banner.show_text(
                tr(
                    f"The build output changed since it was last confirmed:{lines}{more}{hint}"
                    "<br>Flashing is blocked until you confirm."
                ),
                tr("Confirm entries"),
                "confirm",
            )
        else:
            self.banner.hide()

    def _banner_action(self) -> None:
        if self.banner.mode == "leave_version":
            self._owner.leave_version()
            return
        firmware = self._firmware
        if firmware is None:
            return
        if self.banner.mode in ("directory", "follow_env"):
            self._owner.firmware_action(self.banner.mode)
            return
        try:
            self._owner.library.confirm_entries(firmware.id)
        except ValueError:  # the build changed again since the banner was shown
            self._owner.note("note", f"[entries] {firmware.name}: nothing left to confirm")
        else:
            self._owner.note("ok", f"[entries] {firmware.name}: entries confirmed")
        self._owner.changed()


def _scrolling(page: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setObjectName("pane")
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    holder = QWidget()
    layout = QVBoxLayout(holder)
    layout.setContentsMargins(16, 12, 16, 16)
    layout.addWidget(page)
    area.setWidget(holder)
    return area
