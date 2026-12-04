"""ui/widgets ClickRow: a press anywhere on a record row reports what it stands for."""

from PySide6.QtCore import QCoreApplication, QPointF, Qt
from PySide6.QtGui import QMouseEvent

from embr.ui.widgets import ClickRow
from embr.ui.workspace import RecordRow


def _press(row: ClickRow) -> None:
    point = QPointF(5, 5)
    event = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        point,
        point,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QCoreApplication.sendEvent(row, event)


def test_rows_report_what_was_pressed(qapp: QCoreApplication) -> None:
    pressed: list[tuple[str, ...]] = []

    def on_record(log_file: str, segment_id: str) -> None:
        pressed.append((log_file, segment_id))

    record = RecordRow("2026-11-17.log", "seg-1")
    record.clicked.connect(on_record)

    _press(record)
    assert pressed == [("2026-11-17.log", "seg-1")]
    assert record.objectName() == "rec"  # styled as a row
    assert record.cursor().shape() == Qt.CursorShape.PointingHandCursor
