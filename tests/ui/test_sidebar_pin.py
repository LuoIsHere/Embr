"""The sidebar pinned (in its own column while the window is wide enough) or floating over the
centre column; the pin on it; a first start wide enough for the column where the screen
allows."""

from collections.abc import Callable

from PySide6.QtCore import QElapsedTimer, QPoint, QSize, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from embr.ui import motion
from embr.ui.adapters.settings import load_flag
from embr.ui.frame import AUTO_HIDE_WIDTH, FIRST_SIZE, SIDEBAR, first_size
from embr.ui.window import EmbrWindow

# pyright: reportPrivateUsage=false

NARROW = AUTO_HIDE_WIDTH - 100
WIDE = AUTO_HIDE_WIDTH + 200


def _shown(window: EmbrWindow, width: int) -> EmbrWindow:
    window.resize(width, 800)
    window.show()
    QApplication.processEvents()
    return window


def _floating(window: EmbrWindow) -> bool:
    """Open over the centre column, no column of its own."""
    return (
        window.sidebar_visible
        and window.sidebar.isHidden()
        and window._float.isVisible()
        and window.panel.parentWidget() is window._float
    )


def _docked(window: EmbrWindow) -> bool:
    return (
        not window.sidebar.isHidden()
        and not window._float.isVisible()
        and window.panel.parentWidget() is window.sidebar
    )


def test_a_first_start_reaches_the_limit_where_the_screen_has_room() -> None:
    assert first_size(QSize(1280, 680)) == QSize(AUTO_HIDE_WIDTH, 612)  # 1920 x 1080 at 150%
    assert first_size(QSize(2560, 1400)) == FIRST_SIZE
    assert first_size(QSize(1093, 584)).width() == round(1093 * 0.9)  # too narrow anyway


def test_a_narrow_window_opens_the_sidebar_over_the_centre_column(window: EmbrWindow) -> None:
    _shown(window, NARROW)
    assert not window.sidebar_visible
    widths = window.columns.sizes()

    window.toggle_sidebar()  # Ctrl+B

    assert _floating(window)
    assert window.columns.sizes() == widths  # nothing squeezed
    assert window._float.geometry().left() == window.columns.geometry().left()


def test_the_floating_sidebar_closes_beside_it_and_on_esc(window: EmbrWindow) -> None:
    _shown(window, NARROW)
    assert QTest.qWaitForWindowActive(window)
    window.toggle_sidebar()
    right = window.right
    QTest.mouseClick(right, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
    assert not window.sidebar_visible and not window._float.isVisible()

    window.toggle_sidebar()
    QTest.keyClick(window, Qt.Key.Key_Escape)
    assert not window.sidebar_visible


def test_choosing_a_firmware_leaves_the_floating_sidebar_open(window: EmbrWindow) -> None:
    firmware = window.library.create_firmware("hello")
    window.changed()
    _shown(window, NARROW)
    window.toggle_sidebar()
    tree = window.sidebar_panel.tree
    rows = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    item = next(
        row
        for row in rows
        if row is not None
        and (node := tree.node(row)) is not None
        and node.firmware_id == firmware.id
    )
    QTest.mouseClick(
        tree.viewport(), Qt.MouseButton.LeftButton, pos=tree.visualItemRect(item).center()
    )
    assert window.selected_firmware_id() == firmware.id
    assert _floating(window)


def test_unpinning_keeps_it_open_over_the_centre_and_pinning_gives_it_its_column(
    window: EmbrWindow,
) -> None:
    _shown(window, WIDE)
    pin = window.sidebar_panel.pin_button
    assert window.sidebar_pinned and _docked(window)
    before = window.center.width()

    pin.click()
    QApplication.processEvents()
    assert not window.sidebar_pinned and _floating(window)
    assert window.center.width() > before  # the centre takes the column's room

    window.toggle_sidebar()  # closes it as a floating sidebar
    assert not window.sidebar_visible and window.sidebar.isHidden()
    window.toggle_sidebar()
    pin.click()
    assert window.sidebar_pinned and _docked(window)


def test_a_pinned_sidebar_leaves_its_column_in_a_narrow_window_and_comes_back(
    window: EmbrWindow,
) -> None:
    _shown(window, WIDE)
    window.resize(NARROW, 800)
    QApplication.processEvents()
    assert not window.sidebar_visible and window.sidebar.isHidden()
    assert window.sidebar_panel.pin_button.isEnabled()  # a pinned sidebar can be unpinned

    window.toggle_sidebar()  # floating meanwhile
    assert _floating(window)
    window.resize(WIDE, 800)
    QApplication.processEvents()
    assert window.sidebar_pinned and _docked(window)


def test_an_unpinned_sidebar_cannot_be_pinned_in_a_narrow_window(window: EmbrWindow) -> None:
    _shown(window, WIDE)
    window.set_pinned(False)
    window.resize(NARROW, 800)
    QApplication.processEvents()
    assert not window.sidebar_panel.pin_button.isEnabled()
    window.set_pinned(True)
    assert not window.sidebar_pinned


def test_the_pin_is_stored_and_a_floating_sidebar_starts_closed(window: EmbrWindow) -> None:
    _shown(window, WIDE)
    window.set_pinned(False)
    window.close()
    settings = window.context.settings
    assert not load_flag(settings, "sidebar_pinned", True)

    window.restore_sidebar(pinned=False, open_when_pinned=True)
    assert not window.sidebar_visible and window.sidebar.isHidden()
    window.restore_sidebar(pinned=True, open_when_pinned=False)
    assert window.sidebar_pinned and not window.sidebar_visible


def test_the_floating_sidebar_slides_in_and_out(window: EmbrWindow) -> None:
    motion.set_override(True)
    _shown(window, NARROW)
    window.toggle_sidebar()
    assert window._float.isVisible() and window._float_x < 0  # on its way in
    _wait_for(lambda: window._float_x == 0)
    window.toggle_sidebar()
    assert not window.sidebar_visible and window._float.isVisible()  # on its way out
    _wait_for(lambda: not window._float.isVisible())


def _wait_for(condition: Callable[[], bool], ms: int = 2000) -> None:
    timer = QElapsedTimer()
    timer.start()
    while not condition() and timer.elapsed() < ms:
        QApplication.processEvents()
    assert condition()


def test_a_narrowing_window_does_not_shrink_the_floating_sidebar(window: EmbrWindow) -> None:
    """The splitter squeezes the column before the window folds it: the sidebar floats at
    the width it had, not the squeezed one."""
    _shown(window, WIDE)
    width = window.columns.sizes()[0]
    assert width == SIDEBAR[1]
    window.resize(NARROW - 200, 800)
    QApplication.processEvents()
    window.toggle_sidebar()
    assert window._float.width() == width
