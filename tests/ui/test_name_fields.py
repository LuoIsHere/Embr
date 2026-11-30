"""Project, group and firmware name fields drop the characters a name cannot contain, and
say which in their hover text."""

from collections.abc import Iterator

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit

from embr.i18n import Language, current, set_language, zh_cn
from embr.ui.widgets import NameValidator, limit_name
from embr.ui.window import EmbrWindow

RULE_KEY = "A name cannot contain {0}"
SHOWN = '/ \\ : * ? " < > |'


@pytest.fixture
def language() -> Iterator[None]:
    before = current()
    yield
    set_language(before)


def test_typed_and_pasted_characters_are_dropped(qapp: QCoreApplication) -> None:
    edit = limit_name(QLineEdit())
    QTest.keyClicks(edit, "S3/main:v1")
    assert edit.text() == "S3mainv1"
    edit.clear()
    edit.insert('board "A" <rev|2>')  # a paste goes through the validator too
    assert edit.text() == "board A rev2"
    edit.insert(" 主板 · (2)")
    assert edit.text() == "board A rev2 主板 · (2)"


@pytest.mark.parametrize("chosen", [Language.ENGLISH, Language.ZH_CN], ids=["en", "zh_CN"])
def test_the_hover_text_lists_the_characters(
    qapp: QCoreApplication, language: None, chosen: Language
) -> None:
    set_language(chosen)
    expected = (
        RULE_KEY.format(SHOWN) if chosen == Language.ENGLISH else zh_cn.TEXT[RULE_KEY].format(SHOWN)
    )
    assert limit_name(QLineEdit()).toolTip() == expected
    with_tip = QLineEdit()
    with_tip.setToolTip("earlier")
    assert limit_name(with_tip).toolTip() == f"earlier\n{expected}"


def test_a_proposed_name_is_cleaned_a_stored_one_kept(qapp: QCoreApplication) -> None:
    assert limit_name(QLineEdit("S3/main"), clean=True).text() == "S3_main"
    assert limit_name(QLineEdit("S3/main")).text() == "S3/main"  # until it is edited


def test_the_name_fields_of_the_window_are_limited(window: EmbrWindow) -> None:
    project = window.library.create_project("Station")
    window.library.add_group(project.id, "board")
    window.select_project(project.id)
    fields = window.findChildren(QLineEdit)
    limited = {f.text() for f in fields if isinstance(f.validator(), NameValidator)}
    assert {"Station", "board", ""} <= limited  # project name, a group, the new group field

    firmware = window.library.create_firmware("fw", project.id)
    window.select_firmware(firmware.id)
    params = window.firmware_view.params
    names = [f for f in params.findChildren(QLineEdit) if f.text() == "fw"]
    assert names and all(isinstance(f.validator(), NameValidator) for f in names)
