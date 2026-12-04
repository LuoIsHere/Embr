"""Column widths of the workspace tables (entries, versions), which show all their rows (the
page scrolls, not the table) and fit their columns to the width they have.

Every column gets what its content wants, or the width the user dragged it to. When that is
too wide, columns give way step by step (elided; their tooltips have the full text), never
narrower than their titles: a header section is cut off, not elided. One column, Note, takes
what is left beyond its minimum. When even the narrowest widths do not fit, the table scrolls
sideways and grows by its scroll bar, rather than hiding a column or cutting a title.
"""

from collections.abc import Callable, Mapping, Sequence

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QWidget

from embr.core.storage.settings import Settings
from embr.ui.adapters import settings as ui_settings
from embr.ui.theme import CELL_PAD_X

MIN_COLUMN = 40
"""Narrowest a user can drag a column."""


def cell_width(cell: QWidget) -> int:
    """The column width a cell widget needs to show all of itself: its size hint in its own
    font (the style sheet's, larger than the table's) and the cell's padding, which narrows
    cell widgets too. Cell widgets take no part in a table's content sizing."""
    cell.ensurePolished()
    return cell.sizeHint().width() + 2 * CELL_PAD_X


class ColumnFit(QObject):
    """Fits `table`'s columns (see the module docstring) whenever its viewport is resized
    and when fit() is called (after the rows change).

    `stretch`, `stretch_min`: the column that takes what is left, and its minimum.
    `draggable`: the columns the user may drag, in the order their widths are saved under
    settings.ini [ui] `key` (0: fitted to the content). The other columns keep the widths
    `wanted` gives them.
    `wanted()`: column -> the width its cells want, for every column but `stretch` (the
    title's width is added here).
    `steps()`: (column, width) in the order columns give way, each down to that width (a
    column may appear more than once, giving way further at a later step).
    `kept()`: column -> a width the column keeps even when the user dragged it narrower
    (what must not be cut, such as status tags)."""

    def __init__(
        self,
        table: QTableWidget,
        *,
        stretch: int,
        stretch_min: int,
        draggable: Sequence[int],
        settings: Settings,
        key: str,
        wanted: Callable[[], Mapping[int, int]],
        steps: Callable[[], Sequence[tuple[int, int]]],
        kept: Callable[[], Mapping[int, int]] = dict,
    ) -> None:
        # a child of the viewport: deleted with it, so it never filters a deleted viewport
        super().__init__(table.viewport())
        self._table = table
        self._viewport = table.viewport()
        self._stretch = stretch
        self._stretch_min = stretch_min
        self._draggable = tuple(draggable)
        self._settings = settings
        self._key = key
        self._wanted = wanted
        self._steps = steps
        self._kept = kept
        self._sizing = False
        """True while fit() sets widths (not a drag by the user)."""
        self.chosen = self._load()
        """Column -> width the user dragged it to."""
        self._auto: dict[int, int] = {}
        """Column -> width fit() last gave it while the user had not dragged it."""
        self.overflow = False
        """The columns are wider than the table: it scrolls sideways."""
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        # pixel by pixel: by whole columns the table jumps a column's width at a time
        table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        table.horizontalScrollBar().setSingleStep(16)
        header = table.horizontalHeader()
        header.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Fixed)
        header.sectionResized.connect(self._dragged)
        self._viewport.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Refit on the viewport's own resize: by then it has its final width (the page's
        resizeEvent comes before the table lays out, so the old width would be used and the
        columns would jump and miss newly gained space). The viewport is compared with the
        one kept, not asked from the table, which may be half torn down by then."""
        viewport = getattr(self, "_viewport", None)  # None on a wrapper Qt is tearing down
        if viewport is not None and watched is viewport and event.type() == QEvent.Type.Resize:
            self.fit()
        return False

    def floors(self) -> dict[int, int]:
        """Column -> the narrowest width it gives way to, at least its title's width."""
        found: dict[int, int] = {}
        for column, width in self._floor_steps():
            found[column] = min(found.get(column, width), width)
        return found

    def fit(self) -> None:
        table = self._table
        header = table.horizontalHeader()
        # a column at least as wide as its title, unless the user dragged it narrower
        widths = {c: max(w, header.sectionSizeHint(c)) for c, w in self._wanted().items()}
        widths.update(self.chosen)
        for column, width in self._kept().items():  # a dragged width does not cut these
            widths[column] = max(widths[column], width)
        spare = table.viewport().width() - sum(widths.values()) - self._stretch_min
        # columns the user did not drag give way first, so a dragged width is kept if possible
        order = sorted(self._floor_steps(), key=lambda step: step[0] in self.chosen)
        for column, floor in order:
            if spare >= 0:
                break
            give = min(widths[column] - floor, -spare)
            if give > 0:
                widths[column] -= give
                spare += give
        widths[self._stretch] = self._stretch_min + max(spare, 0)
        for column in self._draggable:
            if column not in self.chosen:
                self._auto[column] = widths[column]
        self._sizing = True
        try:
            for column, width in widths.items():
                table.setColumnWidth(column, width)
        finally:
            self._sizing = False
        overflow = spare < 0
        if overflow != self.overflow:
            self.overflow = overflow
            self.fit_height()

    def fit_height(self) -> None:
        """All rows shown, and the sideways scroll bar below them while the columns are wider
        than the table."""
        table = self._table
        height = table.horizontalHeader().sizeHint().height()
        height += table.verticalHeader().defaultSectionSize() * table.rowCount()
        if self.overflow:
            height += table.horizontalScrollBar().sizeHint().height()
        table.setFixedHeight(height + 2 * table.frameWidth())

    def _floor_steps(self) -> list[tuple[int, int]]:
        header = self._table.horizontalHeader()
        return [(c, max(width, header.sectionSizeHint(c))) for c, width in self._steps()]

    def _dragged(self, column: int, old: int, new: int) -> None:
        """The user dragged a column edge: keep the width (saved in settings.ini [ui]), taking
        the space from the stretch column first and then from what the others can give.
        With no room left a column can still be made narrower, and dragged back to the width
        it had before the user first changed it."""
        if self._sizing or column not in self._draggable:
            return
        header = self._table.horizontalHeader()
        floors = self.floors()
        others = sum(
            floors.get(c, header.sectionSize(c))
            for c in range(self._table.columnCount())
            if c not in (column, self._stretch)
        )
        widest = self._table.viewport().width() - others - self._stretch_min
        limit = max(widest, old, self._auto.get(column, 0))
        self.chosen[column] = max(MIN_COLUMN, min(new, limit))
        self._save()
        self.fit()

    def _load(self) -> dict[int, int]:
        saved = ui_settings.load_ints(self._settings, self._key) or []
        return {c: w for c, w in zip(self._draggable, saved, strict=False) if w > 0}

    def _save(self) -> None:
        values = [self.chosen.get(c, 0) for c in self._draggable]  # 0: fit to the content
        ui_settings.save_ints(self._settings, self._key, values)
