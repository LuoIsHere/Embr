"""The window's minimum and first size follow the screen's free area; a restored geometry
larger than the screen shrinks to fit."""

from PySide6.QtCore import QRect, QSize

from embr.ui.frame import CONTENT_MIN, PREFERRED_MIN, fit_inside, min_size
from embr.ui.window import EmbrWindow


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
