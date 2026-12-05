"""The quick start guide: its pictures, when it opens by itself, and the dialog."""

import sys
from collections.abc import Iterator
from importlib.resources import files
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QElapsedTimer, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QImage, QMovie
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QWidget

from embr import __version__
from embr.core.storage.settings import Settings
from embr.i18n import Language, current, set_language
from embr.ui import dialogs, motion
from embr.ui.dialogs import guide
from embr.ui.theme import DARK, LIGHT, Palette
from embr.ui.window import EmbrWindow

# pyright: reportPrivateUsage=false

LANGUAGES = (Language.ENGLISH, Language.ZH_CN)
PICTURES = Path(str(files("embr.resources").joinpath("guide")))


@pytest.fixture
def english() -> Iterator[None]:
    saved = current()
    set_language(Language.ENGLISH)
    yield
    set_language(saved)


def _settings(tmp_path: Path, seen: str | None = None) -> Settings:
    settings = Settings(tmp_path / "settings.ini", tmp_path / "backup")
    if seen is not None:
        settings.set("ui", guide.SEEN_KEY, seen)
    return settings


# ---- pictures -------------------------------------------------------------------------------


def test_every_page_has_a_picture_for_each_theme_and_language_and_no_other() -> None:
    wanted = {
        guide.picture_name(index, dark, language)
        for index in range(len(guide.PAGES))
        for dark in (False, True)
        for language in LANGUAGES
    }
    assert {p.name for p in PICTURES.glob("*.webp")} == wanted
    neutral = [i for i, page in enumerate(guide.PAGES) if page.neutral]
    assert all(
        guide.picture_name(i, True, Language.ENGLISH) == guide.picture_name(i, True, Language.ZH_CN)
        for i in neutral
    )


def test_the_pictures_are_twice_the_picture_area_and_play_once(qapp: QCoreApplication) -> None:
    for path in sorted(PICTURES.glob("*.webp")):
        movie = QMovie(str(path))
        assert movie.isValid(), path.name
        assert movie.jumpToNextFrame(), path.name
        assert movie.currentImage().size() == guide.HERO * guide.PICTURE_RATIO, path.name
        assert movie.loopCount() == 0, path.name  # 0: no repeat
        assert movie.frameCount() > 1, path.name


# ---- when it opens by itself ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("seen", "due"),
    [
        (None, True),
        ("", True),
        ("0.1.1", True),
        ("0.2", True),
        ("not a version", True),
        (guide.GUIDE_REVISION, False),
        ("0.2.1", False),
        ("1.0.0", False),
    ],
)
def test_the_guide_is_due_until_its_revision_was_seen(
    tmp_path: Path, seen: str | None, due: bool
) -> None:
    assert guide.guide_due(_settings(tmp_path, seen)) is due


def test_seen_is_saved_at_once(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "0.1.1")
    guide.mark_seen(settings)
    again = Settings(tmp_path / "settings.ini", tmp_path / "backup")
    assert again.get("ui", guide.SEEN_KEY) == guide.GUIDE_REVISION
    assert not guide.guide_due(again)


def test_the_revision_is_not_newer_than_this_version() -> None:
    """Else the guide would open at every start."""
    revision = guide._revision(guide.GUIDE_REVISION)
    version = guide._revision(__version__.split("+")[0])
    assert revision is not None and version is not None and revision <= version


# ---- prompts --------------------------------------------------------------------------------


def test_the_prompts_name_the_install_guide_of_this_embr(english: None) -> None:
    path = guide.install_guide()
    assert Path(path).is_file() and path.endswith("/skills/embr/INSTALL.md")
    assert "\\" not in path
    assert guide.prompt_text("install") == f"Install the Embr skill by following {path}."
    assert guide.prompt_text("migrate") == (
        f"Install the Embr skill by following {path}, and move the data of my earlier Embr "
        "folder here."
    )
    set_language(Language.ZH_CN)
    assert guide.prompt_text("install") == f"请按照 {path} 安装 Embr 的 skill。"
    assert guide.prompt_text("migrate") == (
        f"请按照 {path} 安装 Embr 的 skill，并把我旧版 Embr 文件夹里的数据迁移过来。"  # noqa: RUF001
    )


def test_frozen_the_install_guide_is_beside_the_program(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "Embr" / "Embr.exe"))
    expected = (tmp_path / "Embr" / "skills" / "embr" / "INSTALL.md").resolve().as_posix()
    assert guide.install_guide() == expected


# ---- the dialog -----------------------------------------------------------------------------


@pytest.fixture
def dialog(qapp: QCoreApplication, english: None) -> Iterator[guide.GuideDialog]:
    shown = guide.GuideDialog(None, LIGHT)
    shown.show()
    yield shown
    shown.close()
    shown.deleteLater()


def _last_image(path: Path) -> QImage:
    movie = QMovie(str(path))
    image = QImage()
    while movie.jumpToNextFrame():
        image = movie.currentImage()
    return image


def test_it_opens_at_the_first_page(dialog: guide.GuideDialog) -> None:
    assert dialog.index == 0
    assert dialog.windowTitle() == "Quick start guide"
    assert dialog.step.text() == f"1 / {len(guide.PAGES)}"
    assert dialog.title.text() == "Welcome to Embr"
    assert not dialog.back.isVisible()
    assert dialog.skip.isVisible()
    assert dialog.next.text() == "Next"
    assert not dialog.prompt_row.isVisible()


def test_next_back_and_the_last_page(dialog: guide.GuideDialog) -> None:
    dialog.next.click()
    assert dialog.index == 1 and dialog.back.isVisible()
    dialog.back.click()
    assert dialog.index == 0
    last = len(guide.PAGES) - 1
    dialog.go(last)
    assert dialog.step.text() == f"{last + 1} / {len(guide.PAGES)}"
    assert dialog.next.text() == "Get started"
    assert not dialog.skip.isVisible()
    dialog.next.click()
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_skip_and_escape_close_it(dialog: guide.GuideDialog) -> None:
    dialog.skip.click()
    assert dialog.result() == QDialog.DialogCode.Rejected
    again = guide.GuideDialog(None, DARK)
    again.show()
    QTest.keyClick(again, Qt.Key.Key_Escape)
    assert not again.isVisible()
    again.deleteLater()


def test_arrow_keys_turn_the_page(dialog: guide.GuideDialog) -> None:
    """Shortcuts of the window: a focused button would take the arrow keys itself."""
    dialog.activateWindow()
    assert QTest.qWaitForWindowActive(dialog)
    dialog.next.setFocus()
    QTest.keyClick(dialog, Qt.Key.Key_Right)
    QTest.keyClick(dialog, Qt.Key.Key_Right)
    assert dialog.index == 2
    QTest.keyClick(dialog, Qt.Key.Key_Left)
    assert dialog.index == 1
    dialog.go(0)
    QTest.keyClick(dialog, Qt.Key.Key_Left)  # nothing before the first page
    assert dialog.index == 0


def test_a_dot_opens_its_page(dialog: guide.GuideDialog) -> None:
    dots = dialog.dots
    for index in (4, 0, len(guide.PAGES) - 1):
        span = dots._spans()[index]
        QTest.mouseClick(dots, Qt.MouseButton.LeftButton, pos=span.center().toPoint())
        assert dialog.index == index


def test_the_dialog_keeps_its_size_on_every_page(dialog: guide.GuideDialog) -> None:
    QApplication.processEvents()
    size = dialog.size()
    assert size.width() == guide.HERO.width()
    for index in range(len(guide.PAGES)):
        dialog.go(index)
        QApplication.processEvents()
        assert dialog.size() == size, index
        layout = dialog.text.layout()
        assert layout is not None
        assert layout.totalHeightForWidth(dialog.width()) <= dialog.text.height(), index


def test_prompt_pages_show_their_prompt_and_copy_it(dialog: guide.GuideDialog) -> None:
    prompts = {i: page.prompt for i, page in enumerate(guide.PAGES) if page.prompt}
    assert set(prompts.values()) == {"install", "migrate"}
    for index, kind in prompts.items():
        dialog.go(index)
        assert dialog.prompt_row.isVisible()
        assert dialog.prompt.full_text() == guide.prompt_text(kind)
        dialog.copy.click()
        assert QGuiApplication.clipboard().text() == guide.prompt_text(kind)
        assert dialog.copy.text() == "Copied"
    dialog.go(0)
    assert not dialog.prompt_row.isVisible()
    assert dialog.copy.text() == "Copy"


def test_copied_goes_back_to_copy(dialog: guide.GuideDialog) -> None:
    dialog.go(next(i for i, page in enumerate(guide.PAGES) if page.prompt))
    dialog._copied.setInterval(10)
    dialog.copy.click()
    QTest.qWait(50)
    assert dialog.copy.text() == "Copy"


def test_without_animations_a_page_shows_its_last_frame(dialog: guide.GuideDialog) -> None:
    for index in range(len(guide.PAGES)):
        dialog.go(index)
        frame = dialog.hero.frame()
        assert frame is not None, index
        path = guide.picture_path(index, False, Language.ENGLISH)
        assert frame.toImage().convertToFormat(QImage.Format.Format_ARGB32) == _last_image(
            path
        ).convertToFormat(QImage.Format.Format_ARGB32), index
        assert not dialog.hero.playing()


def test_a_picture_plays_once_and_keeps_its_last_frame(dialog: guide.GuideDialog) -> None:
    motion.set_override(True)
    index = 5
    dialog.go(index)
    assert dialog.hero.playing()
    clock = QElapsedTimer()
    clock.start()
    while dialog.hero.playing() and clock.elapsed() < 15000:
        QTest.qWait(50)
    assert not dialog.hero.playing()
    frame = dialog.hero.frame()
    assert frame is not None
    last = _last_image(guide.picture_path(index, False, Language.ENGLISH))
    fmt = QImage.Format.Format_ARGB32
    assert frame.toImage().convertToFormat(fmt) == last.convertToFormat(fmt)


def test_the_pictures_follow_the_theme_and_the_language(qapp: QCoreApplication) -> None:
    saved = current()
    try:
        set_language(Language.ZH_CN)
        shown = guide.GuideDialog(None, DARK)
        assert shown.windowTitle() == "快速入门"
        assert shown._language == Language.ZH_CN and shown._dark
        shown.deleteLater()
    finally:
        set_language(saved)


# ---- in the window --------------------------------------------------------------------------


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[Palette]:
    """The palettes the guide was opened with, instead of opening it."""
    calls: list[Palette] = []

    def record(_parent: QWidget, tokens: Palette) -> None:
        calls.append(tokens)

    monkeypatch.setattr(dialogs, "quick_start", record)
    return calls


def test_the_window_offers_the_guide_once(window: EmbrWindow, opened: list[Palette]) -> None:
    settings = window.context.settings
    assert dialogs.guide_due(settings)
    window.offer_guide()
    assert opened == [window.appearance.palette]
    assert settings.get("ui", guide.SEEN_KEY) == guide.GUIDE_REVISION
    assert Settings(settings.path, settings.path.parent).get("ui", guide.SEEN_KEY) == (
        guide.GUIDE_REVISION
    )
    window.offer_guide()
    assert len(opened) == 1


def test_the_guide_waits_for_an_open_dialog(window: EmbrWindow, opened: list[Palette]) -> None:
    window.show()
    other = QDialog(window)
    other.setModal(True)
    other.open()
    QApplication.processEvents()
    assert QApplication.activeModalWidget() is other
    window.offer_guide()
    assert opened == []
    other.close()
    QTest.qWait(700)
    assert len(opened) == 1


def test_the_window_menu_reopens_the_guide(window: EmbrWindow, opened: list[Palette]) -> None:
    window.show()
    texts: list[str] = []

    def pick() -> None:
        menu = QApplication.activePopupWidget()
        assert isinstance(menu, QMenu)
        texts.extend(a.text() for a in menu.actions())
        action = next(a for a in menu.actions() if a.text() == "Quick start guide")
        menu.close()
        action.trigger()

    QTimer.singleShot(0, pick)
    window.appearance.window_menu()
    assert texts.index("Quick start guide") == texts.index("About Embr") - 1
    assert len(opened) == 1
    assert not dialogs.guide_due(window.context.settings)
