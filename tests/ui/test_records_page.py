"""The Records tab builds the newest records only; a button below them shows earlier ones,
a page at a time, without building the shown rows again."""

from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from embr.core.history import FlashRecord, Operation, RecordResult
from embr.core.storage.ids import new_id
from embr.ui.widgets import IconLabel
from embr.ui.window import EmbrWindow
from embr.ui.workspace.records import CLI_TAG, PAGE, RESULT_ICONS


def _add(window: EmbrWindow, firmware_id: str, count: int, start: int = 0) -> None:
    for n in range(start, start + count):
        window.context.history.add(
            FlashRecord(
                id=new_id(),
                operation=Operation.FLASH,
                timestamp=f"2026-01-01T{n // 60:02d}:{n % 60:02d}:00",
                result=RecordResult.OK,
                firmware_id=firmware_id,
                port="COM7",
            )
        )


def _widgets(window: EmbrWindow) -> list[QWidget]:
    rows = window.firmware_view.records.list
    return [w for i in range(rows.count()) if (item := rows.itemAt(i)) and (w := item.widget())]


def _more(window: EmbrWindow) -> QPushButton | None:
    found = [w for w in _widgets(window) if isinstance(w, QPushButton)]
    return found[0] if found else None


def _records(window: EmbrWindow) -> list[QWidget]:
    return [w for w in _widgets(window) if not isinstance(w, QPushButton)]


def test_earlier_records_come_a_page_at_a_time(window: EmbrWindow) -> None:
    firmware = window.library.create_firmware("fw").id
    _add(window, firmware, PAGE * 2 + 20)
    window.select_firmware(firmware)

    assert len(_records(window)) == PAGE
    more = _more(window)
    assert more is not None and more.text() == f"Show {PAGE} earlier records"
    first = _records(window)

    more.click()
    QApplication.processEvents()
    assert _records(window)[:PAGE] == first  # the shown rows stay
    assert len(_records(window)) == PAGE * 2
    more = _more(window)
    assert more is not None and more.text() == "Show 20 earlier records"

    more.click()
    QApplication.processEvents()
    assert len(_records(window)) == PAGE * 2 + 20
    assert _more(window) is None


def test_a_new_record_keeps_the_rows_opened_and_another_firmware_starts_again(
    window: EmbrWindow,
) -> None:
    firmware = window.library.create_firmware("fw").id
    other = window.library.create_firmware("other").id
    _add(window, firmware, PAGE + 1)
    window.select_firmware(firmware)
    more = _more(window)
    assert more is not None and more.text() == "Show 1 earlier record"
    more.click()
    QApplication.processEvents()

    _add(window, firmware, 1, start=PAGE + 1)  # a job ended
    window.changed()
    assert len(_records(window)) == PAGE + 1
    more = _more(window)
    assert more is not None and more.text() == "Show 1 earlier record"

    window.select_firmware(other)
    window.select_firmware(firmware)
    assert len(_records(window)) == PAGE


def test_a_record_from_the_command_line_has_a_cli_tag(window: EmbrWindow) -> None:
    firmware = window.library.create_firmware("fw").id
    for origin, minute in (("gui", 1), ("cli", 2)):
        window.context.history.add(
            FlashRecord(
                id=new_id(),
                operation=Operation.FLASH,
                timestamp=f"2026-01-01T10:0{minute}:00",
                result=RecordResult.OK,
                firmware_id=firmware,
                port="COM7",
                log_file="2026-01-01.cli.log" if origin == "cli" else "2026-01-01.log",
                origin=origin,
            )
        )
    window.select_firmware(firmware)

    newest, oldest = _records(window)  # newest first: the command line's record

    def tags(row: QWidget) -> list[str]:
        return [w.text() for w in row.findChildren(QLabel) if w.property("tag")]

    assert (tags(newest), tags(oldest)) == ([CLI_TAG, "Done"], ["Done"])


def test_each_result_has_its_own_icon(window: EmbrWindow) -> None:
    """OK, failed, refused and cancelled read apart at a glance: four shapes, four colours,
    the result as the accessible name."""
    assert set(RESULT_ICONS) == set(RecordResult)
    assert len({shape for shape, _ in RESULT_ICONS.values()}) == len(RESULT_ICONS)
    assert len({color for _, color in RESULT_ICONS.values()}) == len(RESULT_ICONS)
    firmware = window.library.create_firmware("fw").id
    for n, result in enumerate(RecordResult):
        window.context.history.add(
            FlashRecord(
                id=new_id(),
                operation=Operation.FLASH,
                timestamp=f"2026-01-01T10:0{n}:00",
                result=result,
                firmware_id=firmware,
                port="COM7",
            )
        )
    window.select_firmware(firmware)
    shown = [
        mark.accessibleName()
        for row in _records(window)
        for mark in row.findChildren(IconLabel)
        if mark.accessibleName()
    ]
    assert sorted(shown) == sorted(r.value for r in RecordResult)
