"""The window's minimum and first size follow the screen's free area; a restored geometry
larger than the screen shrinks to fit; a narrow window folds the sidebar away; Ctrl+B slides
it."""

from collections.abc import Callable

from PySide6.QtCore import QElapsedTimer, QRect, QSize
from PySide6.QtWidgets import QApplication

from embr.ui import motion
from embr.ui.frame import AUTO_HIDE_WIDTH, CONTENT_MIN, PREFERRED_MIN, fit_inside, min_size
from embr.ui.window import EmbrWindow

# pyright: reportPrivateUsage=false


def test_minimum_follows_the_screen_down_to_the_content() -> None:
    assert min_size(QSize(1920, 1040)) == PREFERRED_MIN
    assert min_size(QSize(1097, 590)) == QSize(PREFERRED_MIN.width(), 590)  # 1080p at 175%
    assert min_size(QSize(800, 380)) == CONTENT_MIN  # smaller than that: not supported
    assert min_size(None) == CONTENT_MIN


def test_fit_inside_moves_back_onto_the_area() -> None:
    area = QRect(0, 0, 1000, 700)
    assert fit_inside(QRect(600, 500, 500, 300), area) == QRect(500, 400, 500, 300)
    assert fit_inside(QRect(-50, -20, 500, 300), area) == QRect(0, 0, 500, 300)


def test_a_restored_window_larger_than_the_screen_shrinks(window: EmbrWindow) -> None:
    area = window.screen().availableGeometry()
    window.setGeometry(0, 0, area.width() + 400, area.height() + 300)
    saved = window.saveGeometry()

    window.place(saved)

    frame = window.geometry()
    assert frame.width() <= max(area.width(), window.minimumWidth())
    assert frame.height() <= max(area.height(), window.minimumHeight())
    assert frame.top() >= area.top()


def test_first_start_is_centred_within_the_screen(window: EmbrWindow) -> None:
    area = window.screen().availableGeometry()

    window.place(None)

    frame = window.geometry()
    assert frame.height() <= area.height()
    assert abs(frame.center().y() - area.center().y()) <= 1


def test_a_window_narrower_than_the_limit_starts_with_the_sidebar_folded(
    window: EmbrWindow,
) -> None:
    """The size is set before the window is shown: its resize event comes while the window
    is being shown, when no widget counts as visible yet."""
    window.resize(AUTO_HIDE_WIDTH - 100, 700)
    window.show()
    QApplication.processEvents()
    assert window.sidebar.isHidden()
    window.resize(AUTO_HIDE_WIDTH + 100, 700)
    QApplication.processEvents()
    assert window.sidebar_visible


def _wait_for(condition: Callable[[], bool], ms: int = 2000) -> None:
    timer = QElapsedTimer()
    timer.start()
    while not condition() and timer.elapsed() < ms:
        QApplication.processEvents()
    assert condition()


def test_the_sidebar_slides_closed_and_open_to_its_width(window: EmbrWindow) -> None:
    motion.set_override(True)
    window.resize(1400, 800)
    window.show()
    QApplication.processEvents()
    width = window.columns.sizes()[0] + 30
    sizes = window.columns.sizes()
    window.columns.setSizes([width, sizes[1] - 30, sizes[2]])
    width = window.columns.sizes()[0]

    window.toggle_sidebar()  # Ctrl+B
    assert not window.sidebar_visible  # the target state at once
    assert window._cover.isVisible()  # still sliding, over the columns
    _wait_for(lambda: not window._cover.isVisible())
    assert window.sidebar.isHidden()
    sizes = window.column_sizes()
    assert sizes[0] == width and sum(sizes) == sum(window.columns.sizes())

    window.toggle_sidebar()
    assert window.sidebar_visible and window._cover.isVisible()
    _wait_for(lambda: not window._cover.isVisible())
    assert window.columns.sizes()[0] == width


def test_a_second_toggle_turns_the_sidebar_back_from_where_it_is(window: EmbrWindow) -> None:
    motion.set_override(True)
    window.resize(1400, 800)
    window.show()
    QApplication.processEvents()
    width = window.columns.sizes()[0]
    window.toggle_sidebar()
    _wait_for(lambda: 0 < window._cover.edge < width - 20)
    window.toggle_sidebar()  # back before it closed
    assert window.sidebar_visible
    _wait_for(lambda: not window._cover.isVisible())
    assert not window.sidebar.isHidden() and window.columns.sizes()[0] == width


def test_a_sidebar_folded_by_a_narrow_window_does_not_slide(window: EmbrWindow) -> None:
    motion.set_override(True)
    window.resize(1400, 800)
    window.show()
    QApplication.processEvents()
    window.resize(AUTO_HIDE_WIDTH - 100, 800)
    QApplication.processEvents()
    assert window.sidebar.isHidden() and not window._cover.isVisible()
