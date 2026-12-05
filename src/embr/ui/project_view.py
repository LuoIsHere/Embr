"""Project overview."""

import html

from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from embr.core.flasher.plan import AFTER_MODES, BEFORE_MODES
from embr.core.project import DuplicateGroupError, Project, ProjectDefaults
from embr.i18n import tr
from embr.ui import dialogs
from embr.ui.owner import Owner
from embr.ui.theme import FORM_WIDTH
from embr.ui.widgets import (
    ElidedComboBox,
    button,
    clear_layout,
    field_caption,
    label,
    limit_name,
    small,
    warning_label,
)
from embr.ui.workspace import NotesEdit


class ProjectView(QScrollArea):
    def __init__(self, owner: Owner) -> None:
        super().__init__()
        self._owner = owner
        self._project: Project | None = None
        self.setObjectName("pane")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        holder = QWidget()
        self.content = QVBoxLayout(holder)
        self.content.setContentsMargins(16, 12, 16, 16)
        self.content.setSpacing(16)
        self.setWidget(holder)

    def show_project(self, project_id: str) -> None:
        project = self._owner.library.project(project_id)
        self._project = project
        clear_layout(self.content)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(12)
        grid.setColumnMinimumWidth(0, 140)
        grid.setColumnStretch(1, 1)
        self._grid, self._row = grid, 0
        self._fields: list[QWidget] = []
        name = limit_name(QLineEdit(project.name))
        name.setMaximumWidth(420)
        name.editingFinished.connect(lambda: self._rename(name))
        self._add(tr("Name"), self._with_note(name, tr("unique across all projects")))
        notes = NotesEdit(project.notes, tr("hardware revision, purpose…"))
        notes.committed.connect(self._set_notes)
        self._add(tr("Notes"), notes)
        self._add(tr("Defaults for new firmware"), self._defaults(project))
        self._add(tr("Groups"), self._groups(project))
        form = QWidget()
        form.setMaximumWidth(FORM_WIDTH)  # the form stays on the left in a wide window
        form.setLayout(grid)
        self.content.addWidget(form)
        export = button(tr("Export project…"))
        export.clicked.connect(lambda: self._owner.export_project(project_id))
        delete = button(tr("Delete project…"))
        delete.clicked.connect(self._delete)
        self._wait_for_job(delete)
        row = QHBoxLayout()
        row.addWidget(export)
        row.addWidget(delete)
        row.addStretch(1)
        self.content.addLayout(row)
        self.content.addStretch(1)
        if project.read_only:  # shown, never changed
            warning = warning_label(
                tr("This project was created by a newer version of Embr and is read-only here.")
            )
            self.content.insertWidget(0, warning)
            for field in self._fields:
                field.setEnabled(False)
            export.setEnabled(False)
            delete.setEnabled(False)

    def _add(self, title: str, widget: QWidget) -> None:
        self._grid.addWidget(field_caption(title), self._row, 0)
        self._grid.addWidget(widget, self._row, 1)
        self._fields.append(widget)
        self._row += 1

    def _job_running(self) -> bool:
        """A job started after the page was built: the button is still enabled."""
        if self._owner.busy():
            self._owner.note("note", "[project] wait for the running job to finish")
            return True
        return False

    def _wait_for_job(self, action: QWidget) -> None:
        """Deleting a project or removing a group waits for a running job: a read may be
        saving its content into them. The page is rebuilt when the job ends."""
        if self._owner.busy():
            action.setEnabled(False)
            action.setToolTip(tr("Available when the running job has finished"))

    def _with_note(self, widget: QWidget, note: str) -> QWidget:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(widget, 1)  # up to its maximum width; the stretch takes the rest
        row.addWidget(label(note, tone="3"))
        row.addStretch(0)
        return box

    def _defaults(self, project: Project) -> QWidget:
        box = QWidget()
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(8)
        before = ElidedComboBox()
        before.addItems(list(BEFORE_MODES))
        before.setCurrentText(project.defaults.before)
        after = ElidedComboBox()
        after.addItems(list(AFTER_MODES))
        after.setCurrentText(project.defaults.after)

        def save() -> None:
            defaults = ProjectDefaults(before.currentText(), after.currentText())
            self._owner.library.set_project_defaults(project.id, defaults)

        before.activated.connect(save)
        after.activated.connect(save)
        for caption, widget in ((tr("Reset before"), before), (tr("Reset after"), after)):
            row.addWidget(label(caption, tone="2"))
            row.addWidget(widget)
        row.addStretch(1)
        column.addLayout(row)
        note = label(
            tr(
                "copied once when a firmware is created here; changing them later does not touch "
                "existing firmware"
            ),
            tone="3",
            wrap=True,
        )
        small(note)
        column.addWidget(note)
        return box

    def _groups(self, project: Project) -> QWidget:
        box = QWidget()
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        members = self._owner.library.project_firmware(project.id)
        if not project.devices:
            column.addWidget(label(tr("no groups yet"), tone="3"))
        for group in project.devices:
            count = sum(1 for f in members if f.device == group)
            name = limit_name(QLineEdit(group))
            name.editingFinished.connect(lambda g=group, w=name: self._rename_group(g, w))
            remove = button(
                tr("Remove"), "ibtn", tooltip=tr("Remove group (its firmware becomes ungrouped)")
            )
            remove.clicked.connect(lambda _c=False, g=group, n=count: self._remove_group(g, n))
            self._wait_for_job(remove)
            column.addLayout(
                self._group_row(name, remove, label(tr(f"{count} firmware"), tone="3"))
            )
        new = limit_name(QLineEdit())
        new.setPlaceholderText(tr("new group, e.g. Main board"))
        add = button(tr("Add"), "ibtn")
        add.clicked.connect(lambda: self._add_group(new))
        new.returnPressed.connect(lambda: self._add_group(new))
        column.addSpacing(2)
        column.addLayout(self._group_row(new, add, QLabel("")))
        note = label(
            tr(
                "Groups are display folders inside this project. Drag a firmware onto a group in "
                "the sidebar to move it there; drop it on the project name to make it ungrouped."
            ),
            tone="3",
            wrap=True,
        )
        small(note)
        note.setMaximumWidth(560)
        column.addWidget(note)
        return box

    def _group_row(self, edit: QLineEdit, action: QWidget, count: QLabel) -> QHBoxLayout:
        edit.setFixedWidth(260)
        action.setFixedWidth(80)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(edit)
        row.addWidget(action)
        row.addWidget(count)
        row.addStretch(1)
        return row

    # ---- edits ------------------------------------------------------------------------

    def _rename(self, widget: QLineEdit) -> None:
        project = self._project
        if project is None or widget.text().strip() == project.name:
            return
        try:
            renamed = self._owner.library.rename_project(project.id, widget.text())
        except ValueError:
            widget.setText(project.name)
            return
        self._owner.note("dim", f"[project] renamed '{project.name}' → '{renamed.name}'")
        self._owner.changed()

    def _set_notes(self, text: str) -> None:
        if self._project is not None:
            self._owner.library.set_project_notes(self._project.id, text)
            self._owner.changed()

    def _add_group(self, widget: QLineEdit) -> None:
        project = self._project
        name = widget.text().strip()
        if project is None or not name:
            return
        try:
            self._owner.library.add_group(project.id, name)
        except DuplicateGroupError:
            self._owner.note("error", f"[group] '{name}' already exists")
            return
        self._owner.note("dim", f"[group] added '{name}'")
        self._owner.changed()

    def _rename_group(self, old: str, widget: QLineEdit) -> None:
        project = self._project
        new = widget.text().strip()
        if project is None or not new or new == old:
            widget.setText(old)
            return
        try:
            self._owner.library.rename_group(project.id, old, new)
        except DuplicateGroupError:
            self._owner.note("error", f"[group] '{new}' already exists")
            widget.setText(old)
            return
        self._owner.note("dim", f"[group] renamed '{old}' → '{new}'")
        self._owner.changed()

    def _remove_group(self, group: str, count: int) -> None:
        project = self._project
        if project is None or self._job_running():
            return
        effect = (
            tr(
                f"{count} firmware in it will stay in the project as <b>Ungrouped</b>. "
                "Nothing is deleted."
            )
            if count
            else tr("The group is empty.")
        )
        shown, owner = html.escape(group), html.escape(project.name)
        accepted, _ = dialogs.confirm(
            self,
            tr("Remove group"),
            [
                tr(f"Remove the group <b>{shown}</b> from {owner}?"),
                effect,
            ],
            tr("Remove group"),
        )
        if accepted:
            self._owner.library.remove_group(project.id, group)
            self._owner.note(
                "warning", f"[group] removed '{group}'; {count} firmware now ungrouped"
            )
            self._owner.changed()

    def _delete(self) -> None:
        project = self._project
        if project is None or self._job_running():
            return
        members = [f.id for f in self._owner.library.project_firmware(project.id)]
        if self._owner.flashed_elsewhere(members):
            return
        count = len(members)
        shown = html.escape(project.name)
        if count == 0:  # nothing to keep or delete with it
            accepted, delete_all = dialogs.confirm(
                self, tr("Delete project"), [tr(f"Delete <b>{shown}</b>?")], tr("Delete project")
            )
        else:
            accepted, delete_all = dialogs.confirm(
                self,
                tr("Delete project"),
                [
                    tr(
                        f"Delete <b>{shown}</b>? By default its {count} firmware become standalone."
                    ),
                    tr(dialogs.ARCHIVE_KEPT),
                ],
                tr("Delete project"),
                checkbox=tr("Also delete all firmware in this project"),
            )
        if not accepted or self._owner.flashed_elsewhere(members):
            return
        self._owner.library.delete_project(project.id, delete_firmware=delete_all)
        kept = "with its firmware" if delete_all else "; firmware kept as standalone"
        self._owner.note("warning", f"[project] '{project.name}' deleted {kept}")
        self._project = None
        self._owner.changed()
