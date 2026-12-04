"""Check boxes and combo boxes in a narrow column: the text wraps or ends in "...", it is
not cut off and does not widen the column."""

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QComboBox, QVBoxLayout, QWidget

from embr.ui.widgets import ElidedComboBox, WrapCheckBox

LONG = "Erase the whole flash before flashing"


def test_a_check_box_wraps_and_grows_in_a_narrow_column(qapp: QCoreApplication) -> None:
    box = WrapCheckBox(LONG)
    assert box.minimumSizeHint().width() < box.sizeHint().width()
    one_line = box.heightForWidth(box.sizeHint().width())
    assert box.heightForWidth(box.minimumSizeHint().width()) > one_line

    column = QWidget()
    layout = QVBoxLayout(column)
    layout.addWidget(box)
    narrow, wide = box.minimumSizeHint().width(), box.sizeHint().width()
    # a layout (a dialog's fit(), a panel) asks for the height at its width
    assert layout.totalHeightForWidth(narrow) > layout.totalHeightForWidth(wide)


def test_a_click_on_the_text_toggles_the_box(qapp: QCoreApplication) -> None:
    box = WrapCheckBox(LONG)
    box.resize(box.sizeHint())
    assert box.hitButton(box.rect().bottomRight())


def test_a_combo_box_ends_its_text_in_an_ellipsis(qapp: QCoreApplication) -> None:
    combo = ElidedComboBox()
    combo.addItem(LONG)
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(4)
    combo.resize(90, 28)
    shown = combo.shown_text()
    assert shown != LONG and shown.endswith("…")
    combo.resize(combo.fontMetrics().horizontalAdvance(LONG) + 80, 28)
    assert combo.shown_text() == LONG
