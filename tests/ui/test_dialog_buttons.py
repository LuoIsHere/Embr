"""Which button Enter presses in a dialog right after it opens."""

import pytest
from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from embr.ui.dialogs.base import Dialog


@pytest.mark.parametrize(
    ("danger", "result"),
    [(True, QDialog.DialogCode.Rejected), (False, QDialog.DialogCode.Accepted)],
)
def test_enter_after_opening_cancels_only_a_danger_dialog(
    qapp: QCoreApplication, danger: bool, result: QDialog.DialogCode
) -> None:
    dialog = Dialog(None, "Delete", "Delete", danger=danger)
    dialog.show()
    assert QTest.qWaitForWindowActive(dialog)
    if danger:
        assert QApplication.focusWidget() is dialog.cancel
    QTest.keyClick(dialog, Qt.Key.Key_Return)
    assert dialog.result() == result
