"""The firmware and project header (name, path, tags, notes) and the banner under it."""

import datetime

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import (
    QFontMetricsF,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from embr.app.chips import firmware_mcus
from embr.app.library import FirmwareFlag
from embr.app.locations import firmware_location
from embr.app.tracking import TrackStatus
from embr.core.firmware.files import local_file
from embr.core.firmware.model import Firmware, Source
from embr.core.firmware.tracking import ResolveState
from embr.core.versions import Version
from embr.i18n import ITEM_SEPARATOR, N_, tr
from embr.ui import icons
from embr.ui.owner import Owner
from embr.ui.theme import Palette
from embr.ui.widgets import (
    ElidedLabel,
    IconLabel,
    button,
    clear_layout,
    danger_action,
    elided,
    label,
    plain_tooltip,
    small,
    tag,
)

SOURCE_LABELS = {
    Source.MANUAL: (N_("fixed"), "gray"),
    Source.ARCHIVED: (N_("archived"), "gray"),
    Source.IDF_BUILD: (N_("tracks IDF build"), "gray"),
    Source.PIO_BUILD: (N_("tracks PIO build"), "gray"),
}
"""Neutral tags: only what needs attention is coloured."""
STATE_TAGS = {
    ResolveState.TARGET_SWITCHED: N_("target switched"),
    ResolveState.INCOMPLETE: N_("build incomplete"),
}


def crumb(owner: Owner, firmware: Firmware) -> str:
    if firmware.project_id is None:
        return tr("Standalone")
    try:
        project = owner.library.project(firmware.project_id).name
    except KeyError:
        project = "?"
    return f"{project} / {firmware.device or tr('Ungrouped')}"


class Header(QWidget):
    """Breadcrumb, name, tags (MCUs, source, the firmware's own tags, state), the ⋯ menu
    and the grey notes line."""

    def __init__(self, owner: Owner) -> None:
        super().__init__()
        self._owner = owner
        self.row = QHBoxLayout()
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(6)
        self._firmware: Firmware | None = None
        self._crumb: ElidedLabel | None = None
        self._name: ElidedLabel | None = None
        self._own_tags: list[QLabel] = []
        """The firmware's own tags in the row: the first to give way (see _share_room)."""
        self._more: QLabel | None = None
        """"+N" after them, standing for those hidden for lack of room."""
        self.notes = elided("", tone="3")  # ends in "…" at its actual width
        small(self.notes)
        self._notes_tip = ""
        self.files_updated = label("", tone="3")
        self.files_updated.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        small(self.files_updated)
        self.files_updated.hide()
        self.menu_button = button("", "ghost", tooltip=tr("Firmware actions"))
        self.menu_button.setFixedSize(28, 28)
        self.menu = QMenu(self)
        self.menu.addAction(tr("Rename…\tF2"), lambda: owner.firmware_action("rename"))
        self.menu.addAction(tr("Duplicate"), lambda: owner.firmware_action("duplicate"))
        self.menu.addAction(tr("Move to project…"), lambda: owner.firmware_action("move"))
        self.archive_action = self.menu.addAction(
            tr("Archive this version…"), lambda: owner.firmware_action("archive")
        )
        self.menu.addAction(tr("Export…"), lambda: owner.firmware_action("export"))
        self.reveal_action = self.menu.addAction(
            tr("Show in Explorer"), lambda: owner.firmware_action("reveal")
        )
        self.menu.aboutToShow.connect(self._update_reveal)
        self.menu.addSeparator()
        danger_action(self.menu, tr("Delete…"), lambda: owner.firmware_action("delete"))
        self.menu_button.clicked.connect(
            lambda: self.menu.popup(
                self.menu_button.mapToGlobal(QPoint(0, self.menu_button.height() + 4))
            )
        )
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.addLayout(self.row)
        top.addStretch(1)
        top.addWidget(self.menu_button)
        layout = self._outer = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 0)
        layout.setSpacing(4)
        layout.addLayout(top)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.setSpacing(NOTES_GAP)
        bottom.addWidget(self.files_updated)
        bottom.addWidget(self.notes, 1)
        bottom.addStretch(0)  # past the notes' maximum width, not between the two labels
        layout.addLayout(bottom)

    def apply_palette(self, p: Palette) -> None:
        self.menu_button.setIcon(icons.icon("ellipsis", p.fg_2, 16, hover_color=p.fg))

    def _update_reveal(self) -> None:
        """When the menu opens: the folder may have gone or appeared since the last refresh."""
        firmware = self._firmware
        self.reveal_action.setEnabled(firmware is not None and bool(firmware_location(firmware)))

    def show_firmware(
        self, status: TrackStatus, flag: FirmwareFlag, viewing: Version | None = None
    ) -> None:
        """`viewing`: a build version shown in place of the current build; its number and
        name follow the firmware's name."""
        firmware = status.firmware
        self._firmware = firmware
        clear_layout(self.row)
        self.menu_button.show()
        # long names end in "…" (full text in the tooltip) when the row is too narrow
        path = elided(crumb(self._owner, firmware), tone="3")
        shrink_to(path, CRUMB_MIN)
        # never wider than its text: the room left goes past the tags, not between crumb and name
        path.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.row.addWidget(path)
        self._crumb = path
        name = elided(firmware.name)
        name.setProperty("heading", "1")
        name.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        shrink_to(name, HEADING_MIN)
        lift_to_baseline(name, path)
        self.row.addWidget(name)
        self._name = name
        if viewing is not None:  # the user's words: neither translated nor read as markup
            mark = tag("", "info")
            mark.setTextFormat(Qt.TextFormat.PlainText)
            mark.setText(f"#{viewing.seq} {viewing.name}")
            self.row.addWidget(mark)
        for mcu in firmware_mcus(self._owner.context, firmware):
            self.row.addWidget(tag(mcu.label, "gray"))
        self.row.addWidget(tag(*SOURCE_LABELS[firmware.source]))
        self._own_tags = []
        for text in firmware.tags:  # the user's words: neither translated nor read as markup
            own = tag("", "gray")
            own.setTextFormat(Qt.TextFormat.PlainText)
            own.setText(text)
            self.row.addWidget(own)
            self._own_tags.append(own)
        self._more = tag("", "gray")
        self._more.hide()
        self.row.addWidget(self._more)
        if flag == FirmwareFlag.NEEDS_CONFIRMATION:
            self.row.addWidget(tag(tr("needs confirmation"), "warn"))
        elif flag == FirmwareFlag.MISSING:
            missing = N_("build output missing") if firmware.source.tracking else N_("file missing")
            self.row.addWidget(tag(missing, "bad"))
        elif flag == FirmwareFlag.BLOCKED:
            self.row.addWidget(tag(STATE_TAGS.get(status.state, "build incomplete"), "bad"))
        if status.updated_at is not None:
            self.row.addWidget(tag(tr(f"Build updated {status.updated_at:%H:%M:%S}"), "warn"))
        if firmware.read_only:
            self.row.addWidget(tag(tr("created by a newer Embr"), "warn"))
        self.notes.set_full_text(firmware.notes or tr("no note — edit on the Parameters tab"))
        self._notes_tip = firmware.notes
        self.show_files_updated(status)
        self.archive_action.setEnabled(
            status.state.flashable and any(local_file(e) for e in firmware.entries)
        )
        self._share_room()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._share_room()

    def _share_room(self) -> None:
        """When the row is too narrow, the firmware's own tags give way first, from the last
        one, into a "+N" tag whose tooltip names them, so the other tags (chips, source,
        state) are never cut. Then the breadcrumb ends in "..." while the name keeps its
        whole width, until the breadcrumb is down to CRUMB_MIN."""
        crumb, name, more = self._crumb, self._name, self._more
        if crumb is None or name is None or more is None:
            return
        margins = self._outer.contentsMargins()
        room = self.width() - margins.left() - margins.right() - self.menu_button.width()
        whole = name.sizeHint().width()
        least = crumb.minimumWidth() + min(HEADING_MIN, whole)
        shown = list(self._own_tags)
        hidden: list[QLabel] = []
        while True:
            taken = self._tags_width(shown, more if hidden else None)
            if taken + least <= room or not shown:
                break
            hidden.insert(0, shown.pop())
        room -= self._tags_width(shown, more if hidden else None)
        for own in self._own_tags:
            own.setVisible(own not in hidden)
        more.setVisible(bool(hidden))
        if hidden:
            more.setText(f"+{len(hidden)}")
            more.setToolTip(plain_tooltip(tr(ITEM_SEPARATOR).join(h.text() for h in hidden)))
        name.setMinimumWidth(max(min(whole, room - crumb.minimumWidth()), min(HEADING_MIN, whole)))

    def _tags_width(self, own: list[QLabel], more: QLabel | None) -> int:
        """Width of the row past the breadcrumb and the name (spacing included) with only
        the firmware's own tags `own` shown, and `more` when given ("+N", as wide as for
        any count under ten)."""
        width = self.row.spacing() * 2  # after the breadcrumb and after the name
        for index in range(self.row.count()):
            item = self.row.itemAt(index)
            widget = item.widget() if item is not None else None
            if widget is None or widget in (self._crumb, self._name, self._more):
                continue
            if widget in self._own_tags and widget not in own:
                continue
            width += widget.sizeHint().width() + self.row.spacing()
        if more is not None:
            more.setText("+9")
            width += more.sizeHint().width() + self.row.spacing()
        return width

    def show_files_updated(self, status: TrackStatus) -> None:
        """The grey time left of the notes, alone: a rebuild with the same content changes it
        without any reason to rebuild the workspace."""
        moment = status.files_updated
        self.files_updated.setText(tr(f"Files updated {time_text(moment)}") if moment else "")
        self.files_updated.setVisible(moment is not None)
        width = NOTES_WIDTH
        if moment is not None:
            width -= self.files_updated.sizeHint().width() + NOTES_GAP
        self.notes.setMaximumWidth(width)
        self.notes.setToolTip(self._notes_tip)

    def show_project(self, owner: Owner, project_id: str) -> None:
        self._firmware = None
        self._crumb = self._name = None
        clear_layout(self.row)
        project = owner.library.project(project_id)
        count = len(owner.library.project_firmware(project_id))
        caption = label(tr("Project"), tone="3")
        self.row.addWidget(caption)
        name = elided(project.name)
        name.setProperty("heading", "1")
        name.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        shrink_to(name, HEADING_MIN)
        lift_to_baseline(name, caption)
        self.row.addWidget(name)
        self.row.addWidget(tag(tr(f"{count} firmware"), "gray"))
        groups = len(project.devices)
        self.row.addWidget(tag(tr("1 group") if groups == 1 else tr(f"{groups} groups"), "gray"))
        if project.read_only:
            self.row.addWidget(tag(tr("created by a newer Embr"), "warn"))
        self.menu_button.hide()
        self.files_updated.hide()
        self.notes.setMaximumWidth(NOTES_WIDTH)
        self.notes.set_full_text(project.notes or tr("no note — edit below"))
        self.notes.setToolTip(project.notes)


def shrink_to(widget: ElidedLabel, narrowest: int) -> None:
    """A header text may end in "…" down to `narrowest`, but a shorter text is no wider than
    itself, so that what follows it stays next to it. Measured with the font as styled."""
    widget.ensurePolished()
    widget.setMinimumWidth(min(narrowest, widget.sizeHint().width()))


def time_text(moment: datetime.datetime, today: datetime.date | None = None) -> str:
    """HH:MM:SS today, MM-DD HH:MM on any other day."""
    if moment.date() == (today or datetime.date.today()):
        return f"{moment:%H:%M:%S}"
    return f"{moment:%m-%d %H:%M}"


def lift_to_baseline(heading: QLabel, reference: QLabel) -> None:
    """Put the baseline of `heading` (a larger font) on that of `reference`, both centred
    in the same row: a bottom margin of twice the difference of their baselines' offsets
    from the text centre (a margin moves centred text by half of it). Computed from the
    fonts as styled, so it holds for any font, size and hinting."""
    heading.ensurePolished()
    reference.ensurePolished()
    big, little = QFontMetricsF(heading.font()), QFontMetricsF(reference.font())
    offset = (big.ascent() - big.height() / 2) - (little.ascent() - little.height() / 2)
    heading.setContentsMargins(0, 0, 0, max(0, round(2 * offset)))


class Banner(QFrame):
    """Warning strip above the tabs: the text takes the width of the strip, an optional
    action button sits at its right end."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("banner")
        self.icon = IconLabel(16)
        self.icon.setObjectName("bannericon")
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.action = button("", "ghost")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 8, 8)
        layout.setSpacing(10)
        layout.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.text, 1)
        layout.addWidget(self.action, 0, Qt.AlignmentFlag.AlignVCenter)
        self.mode = ""
        self.hide()

    def apply_palette(self, p: Palette) -> None:
        self.icon.set_icon(icons.icon("triangle-alert", p.warn, 16))

    def show_text(self, text: str, action: str = "", mode: str = "") -> None:
        """`mode` tells the owner what the button does ("confirm", "directory",
        "follow_env")."""
        self.mode = mode
        self.text.setText(text)
        self.action.setText(action)
        self.action.setVisible(bool(action))
        self.show()


CRUMB_MIN = 40
"""Narrowest the header's crumb gets, unless its text is shorter."""
HEADING_MIN = 80
"""The header's name never shrinks below this, unless its text is shorter."""
NOTES_WIDTH = 900
"""Widest the header's grey line gets, with the files' time; narrower when the window
leaves less room (the notes then end in "…" where they are cut)."""
NOTES_GAP = 12
"""Between the files' time and the notes."""
