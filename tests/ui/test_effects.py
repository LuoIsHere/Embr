"""The ends of jobs on the progress line, the switch, and fades while animations are off."""

from PySide6.QtCore import QCoreApplication

from embr.ui import motion
from embr.ui.effects import css_color
from embr.ui.widgets import ProgressLine, Switch


def test_a_success_fades_back_to_idle_and_a_failure_stays(qapp: QCoreApplication) -> None:
    line = ProgressLine()
    line.setValue(100)
    line.set_result("ok")
    line._keep.timeout.emit()  # pyright: ignore[reportPrivateUsage]  # the 2 s are up
    assert line._result == "" and line._idle  # pyright: ignore[reportPrivateUsage]

    line.setValue(40)
    line.set_result("bad")
    assert not line._keep.isActive()  # pyright: ignore[reportPrivateUsage]
    assert line._result == "bad"  # pyright: ignore[reportPrivateUsage]


def test_the_switch_knob_follows_the_state(qapp: QCoreApplication) -> None:
    switch = Switch()
    switch.setChecked(True)
    assert switch._position == 1.0  # pyright: ignore[reportPrivateUsage]
    switch.setChecked(False)
    assert switch._position == 0.0  # pyright: ignore[reportPrivateUsage]


def test_a_switch_set_with_signals_blocked_is_drawn_in_its_state(
    qapp: QCoreApplication,
) -> None:
    """A stored setting is shown without signals; the knob must still be drawn on."""
    switch = Switch()
    switch.resize(switch.sizeHint())
    switch.blockSignals(True)
    switch.setChecked(True)
    switch.blockSignals(False)
    switch.grab()  # paints
    assert switch._position == 1.0  # pyright: ignore[reportPrivateUsage]


def test_fades_are_off_in_tests_and_short_when_the_system_turns_animations_off() -> None:
    assert motion.fade(motion.SLOW) == 0  # the tests' override
    motion.set_override(None)
    try:
        motion._system = False  # pyright: ignore[reportPrivateUsage]
        assert motion.fade(motion.SLOW) == motion.FADE_OFF
        assert motion.duration(motion.SLOW) == 0
    finally:
        motion.system_changed()
        motion.set_override(False)


def test_scrim_colours_are_read_with_their_alpha() -> None:
    color = css_color("rgba(0, 0, 0, 0.28)")
    assert (color.red(), color.alpha()) == (0, round(0.28 * 255))
    assert css_color("#ffffff").name() == "#ffffff"


def test_without_animations_a_busy_line_shows_the_track_alone(qapp: QCoreApplication) -> None:
    line = ProgressLine()
    line.set_colors("#dddddd", "#ff0000", "#00ff00", "#0000ff")
    line.resize(200, ProgressLine.HEIGHT)
    line.set_busy(True)  # animations are off in tests: no sweep runs
    image = line.grab().toImage()
    colors = {image.pixelColor(x, ProgressLine.HEIGHT // 2).name() for x in range(5, 195)}
    assert "#ff0000" not in colors
