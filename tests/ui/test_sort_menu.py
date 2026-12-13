"""The sort menu of the sidebar: the order picked is kept and re-sorts the rows; a click on a
firmware row records when it was used, without moving the rows until the next re-sort."""

from PySide6.QtWidgets import QApplication

from embr.app.operations import JobKind, JobOutcome
from embr.app.sorting import SORT_KEY, SortMode
from embr.core.history import FlashRecord, Operation, RecordResult
from embr.core.storage.ids import new_id
from embr.ui.window import EmbrWindow


def _standalone(window: EmbrWindow) -> list[str]:
    panel = window.sidebar_panel
    names: list[str] = []
    for index in range(panel.tree.topLevelItemCount()):
        node = panel.tree.node(panel.tree.topLevelItem(index))
        if node is not None and node.firmware_id is not None:
            names.append(window.library.firmware(node.firmware_id).name)
    return names


def test_a_picked_order_is_saved_and_shown(window: EmbrWindow) -> None:
    library = window.library
    b = library.create_firmware("b").id
    a = library.create_firmware("a").id
    library.set_firmware_order([b, a])
    window.show()
    window.changed()
    QApplication.processEvents()
    assert _standalone(window) == ["b", "a"]

    window.sidebar_panel._sort_actions[SortMode.NAME].trigger()  # pyright: ignore[reportPrivateUsage]
    QApplication.processEvents()

    assert _standalone(window) == ["a", "b"]
    assert window.context.settings.get("ui", SORT_KEY) == "name"
    assert "Name" in window.sidebar_panel.sort_action.toolTip()


def test_a_click_records_use_but_rows_stay_until_a_re_sort(window: EmbrWindow) -> None:
    library = window.library
    library.create_firmware("a")
    b = library.create_firmware("b").id
    window.sidebar_panel._sort_actions[SortMode.USED].trigger()  # pyright: ignore[reportPrivateUsage]
    window.show()
    QApplication.processEvents()
    assert _standalone(window) == ["a", "b"]

    window.sidebar_panel.firmware_clicked.emit(b)
    window.changed()
    QApplication.processEvents()

    assert b in window.context.history.selections()
    assert _standalone(window) == ["a", "b"]
    window.reload_sort_times()
    QApplication.processEvents()
    assert _standalone(window) == ["b", "a"]


def test_the_end_of_a_flash_in_this_window_re_sorts(window: EmbrWindow) -> None:
    """A flash moves its firmware up in "last flashed" once the job has ended, not while
    other changes refresh the sidebar."""
    library = window.library
    library.create_firmware("a")
    b = library.create_firmware("b").id
    window.sidebar_panel._sort_actions[SortMode.FLASHED].trigger()  # pyright: ignore[reportPrivateUsage]
    window.show()
    QApplication.processEvents()
    assert _standalone(window) == ["a", "b"]

    record = new_id()
    window.context.history.add(
        FlashRecord(
            id=record,
            operation=Operation.FLASH,
            timestamp="2026-01-01T12:00:00",
            result=RecordResult.OK,
            firmware_id=b,
            port="COM7",
        )
    )
    window.changed()
    QApplication.processEvents()
    assert _standalone(window) == ["a", "b"]  # the job has not ended here yet

    outcome = JobOutcome(JobKind.FLASH, RecordResult.OK, "done", record, "", record, False)
    window.jobs._finished(outcome)  # pyright: ignore[reportPrivateUsage]
    QApplication.processEvents()
    assert _standalone(window) == ["b", "a"]
