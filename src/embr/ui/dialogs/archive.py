"""Archiving a version, backing up a build, cleaning the archive and cleaning versions."""

import html
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import date

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QDateEdit,
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QRadioButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from embr.app.archiving import ArchiveUsage
from embr.core.firmware.files import local_file
from embr.core.firmware.model import Entry
from embr.core.versions import Origin, Version, is_renamed, minute
from embr.i18n import ITEM_SEPARATOR, N_, Language, current, tr
from embr.ui.dialogs.base import Dialog
from embr.ui.dialogs.device import size_text
from embr.ui.widgets import label, limit_name, plain_table


def archive_version(
    parent: QWidget, source_name: str, default_name: str, entries: list[Entry]
) -> tuple[str, str] | None:
    dialog = Dialog(parent, tr("Archive this version"), tr("Archive"), danger=False)
    name = limit_name(QLineEdit(default_name), clean=True)
    dialog.field(tr("Name"), name)
    notes = QLineEdit()
    dialog.field(tr("Notes"), notes)
    copied = [e for e in entries if local_file(e) is not None]
    lines = "".join("<br>•&nbsp;" + tr(f"{html.escape(e.name)} ({e.size:,} bytes)") for e in copied)
    dialog.text(
        tr(
            f"A new archived firmware is created next to <b>{html.escape(source_name)}</b>, which "
            f"stays as it is. Files copied into data/archive/:{lines}"
        )
    )
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return name.text().strip(), notes.text().strip()


def backup_build(parent: QWidget, firmware_name: str) -> str | None:
    """The note for a new version of the firmware's current build ("" for none), or None
    when cancelled."""
    dialog = Dialog(parent, tr("Back up this build"), tr("Back up"), danger=False)
    dialog.text(
        tr(
            f"The current build of <b>{html.escape(firmware_name)}</b> is copied into "
            "data/archive/ and added to its versions."
        )
    )
    note = QLineEdit()
    dialog.field(tr("Note"), note)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return note.text().strip()


def clean_archive(
    parent: QWidget,
    usage: list[ArchiveUsage],
    names: Mapping[str, str],
    show_firmware: Callable[[str], None],
) -> list[str]:
    """What the archive holds and why files are kept; returns the hashes to delete (the
    unreferenced ones, after confirming), else []. `names`: firmware id -> name. A firmware
    name is a link that closes the dialog and shows that firmware."""
    unused = [u.file for u in usage if not u.firmware_ids]
    kept = [u for u in usage if u.firmware_ids]
    dialog = Dialog(
        parent,
        tr("Clean archive"),
        tr("Delete files") if unused else tr("Close"),
        danger=bool(unused),
    )
    if not unused:
        dialog.cancel.hide()
    total = sum(u.file.size for u in usage)
    dialog.text(
        tr(f"The archive holds 1 file ({total:,} bytes).")
        if len(usage) == 1
        else tr(f"The archive holds {len(usage)} files ({total:,} bytes).")
    )
    if kept:
        users: dict[str, int] = {}
        for u in kept:
            for firmware_id in u.firmware_ids:
                users[firmware_id] = users.get(firmware_id, 0) + 1

        def user(firmware_id: str, count: int) -> str:
            link = (
                f'<a href="{html.escape(firmware_id)}">'
                f"{html.escape(names.get(firmware_id, firmware_id))}</a>"
            )
            return tr(f"{link} (1 file)") if count == 1 else tr(f"{link} ({count} files)")

        ordered = sorted(users.items(), key=lambda item: names.get(item[0], ""))
        links = tr(ITEM_SEPARATOR).join(user(fid, count) for fid, count in ordered)
        kept_text = dialog.text(
            tr(
                f"1 file is kept because firmware or their versions use it: {links}. Delete "
                "the listed firmware or clean their versions to free it."
            )
            if len(kept) == 1
            else tr(
                f"{len(kept)} files are kept because firmware or their versions use them: "
                f"{links}. Delete the listed firmware or clean their versions to free them."
            )
        )
        chosen: list[str] = []

        def show(firmware_id: str) -> None:
            chosen.append(firmware_id)
            dialog.reject()

        kept_text.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
        kept_text.linkActivated.connect(show)
    else:
        chosen = []
    if unused:
        size = sum(f.size for f in unused)
        lines = "".join(
            "<br>•&nbsp;"
            + tr(f"{f.sha256[:12]}… {f.size:,} bytes, archived {f.first_archived[:10]}")
            for f in unused[:12]
        )
        more = tr(f"<br>…and {len(unused) - 12} more") if len(unused) > 12 else ""
        dialog.text(
            tr(
                f"<b>Delete 1 file ({size:,} bytes) that no firmware refers to?</b> "
                f"This cannot be undone.{lines}"
            )
            if len(unused) == 1
            else tr(
                f"<b>Delete {len(unused)} files ({size:,} bytes) that no firmware refers to?</b> "
                f"This cannot be undone.{lines}{more}"
            )
        )
    else:
        dialog.text(tr("<b>Nothing to clean:</b> every archived file is in use."))
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    if chosen:
        show_firmware(chosen[0])
    return [f.sha256 for f in unused] if accepted and unused else []


# ---- Clean versions -------------------------------------------------------------------------

ORIGIN_LABELS = {Origin.MANUAL: N_("manual"), Origin.AUTO: N_("auto"), Origin.CLI: "CLI"}
"""The Origin column of versions."""

_SLOT = "\x00"
"""Stands for the field inside a translated sentence ("Keep the latest {0}")."""


def _around(sentence: str) -> tuple[str, str]:
    """The text before and after the field of a translated sentence made with _SLOT."""
    before, _, after = sentence.partition(_SLOT)
    return before.strip(), after.strip()


def version_marks(version: Version, flashed: Collection[str]) -> str:
    """The Marks column: what would keep the version from the automatic clean-up besides
    its origin and pin (renamed, note, flashed), in the current language."""
    marks = [
        tr(text)
        for text, on in (
            (N_("renamed"), is_renamed(version)),
            (N_("note"), bool(version.note)),
            (N_("flashed"), version.id in flashed),
        )
        if on
    ]
    return ("\u3001" if current() == Language.ZH_CN else ", ").join(marks)


@dataclass(frozen=True)
class CleanChoices:
    """What the Clean versions dialog needs from the window."""

    keep_auto: int
    flashed: Collection[str]
    """Ids of the versions flashed (VersionStore.flash_counts)."""
    candidates: Callable[[int | None, str | None], tuple[list[Version], list[Version]]]
    """BuildVersions.clean_candidates(firmware_id, keep_latest=, before=)."""
    freed_by: Callable[[list[str]], int]


def clean_versions(parent: QWidget, choices: CleanChoices, today: date) -> list[str]:
    """Clean versions: keep the latest N, or remove those older than a date (one of the two);
    lists what would go and the space freed; pinned versions are never listed. Returns the
    ids to delete, or [] when cancelled or nothing matches."""
    dialog = Dialog(parent, tr("Clean versions"), tr("Remove 1 version"), danger=True)
    dialog.setMinimumWidth(620)
    keep = QRadioButton()
    count = QSpinBox()
    count.setRange(0, 9999)
    count.setValue(choices.keep_auto)
    older = QRadioButton()
    since = QDateEdit(QDate(today.year, today.month, today.day).addDays(-30))
    since.setCalendarPopup(True)
    since.setDisplayFormat("yyyy-MM-dd")
    keep.setChecked(True)
    group = QButtonGroup(dialog)
    for row_widgets, sentence in (
        ((keep, count), tr(f"Keep the latest {_SLOT}")),
        ((older, since), tr(f"Older than {_SLOT}")),
    ):
        radio, field = row_widgets
        group.addButton(radio)
        before, after = _around(sentence)
        radio.setText(before)
        line = QHBoxLayout()
        line.setSpacing(6)
        line.addWidget(radio)
        line.addWidget(field)
        if after:
            line.addWidget(label(after, tone="2"))
        line.addStretch(1)
        dialog.body.addLayout(line)
    table = QTableWidget(0, 5)
    table.setHorizontalHeaderLabels(["#", tr("Name"), tr("Created"), tr("Origin"), tr("Marks")])
    plain_table(table, 26)
    table.horizontalHeader().setStretchLastSection(True)
    table.setMinimumHeight(180)
    dialog.body.addWidget(table)
    empty = label(tr("No versions match."), tone="3")
    dialog.body.addWidget(empty)
    summary = label("", tone="2")
    dialog.body.addWidget(summary)
    pinned_note = label("", tone="3", wrap=True)
    dialog.body.addWidget(pinned_note)
    chosen: list[str] = []

    def refresh() -> None:
        if keep.isChecked():
            removed, pinned = choices.candidates(count.value(), None)
        else:
            removed, pinned = choices.candidates(None, since.date().toString("yyyy-MM-dd"))
        chosen[:] = [v.id for v in removed]
        table.setRowCount(len(removed))
        for row, version in enumerate(removed):
            cells = (
                f"#{version.seq}",
                version.name,
                minute(version.created_at),
                tr(ORIGIN_LABELS[version.origin]),
                version_marks(version, choices.flashed),
            )
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                item.setToolTip(text if column in (1, 4) else "")
                table.setItem(row, column, item)
        table.resizeColumnsToContents()
        table.setVisible(bool(removed))
        empty.setVisible(not removed)
        size = size_text(choices.freed_by(chosen)) if removed else ""
        summary.setText(
            tr(f"1 version, {size} freed")
            if len(removed) == 1
            else tr(f"{len(removed)} versions, {size} freed")
        )
        summary.setVisible(bool(removed))
        pinned_note.setText(
            tr("1 pinned version is kept; unpin it first to remove it.")
            if len(pinned) == 1
            else tr(f"{len(pinned)} pinned versions are kept; unpin them first to remove them.")
        )
        pinned_note.setVisible(bool(pinned))
        dialog.ok.setText(
            tr("Remove versions")  # disabled: nothing matches
            if not removed
            else tr("Remove 1 version")
            if len(removed) == 1
            else tr(f"Remove {len(removed)} versions")
        )
        dialog.ok.setEnabled(bool(removed))

    count.valueChanged.connect(refresh)
    since.dateChanged.connect(refresh)
    keep.toggled.connect(refresh)
    refresh()
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return []
    return list(chosen)
