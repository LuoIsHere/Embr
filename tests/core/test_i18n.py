"""i18n: interface text translation. The Chinese table is
the real one, so tr() checks are written against whatever it holds; an empty table makes
those loops pass vacuously until the translation lands."""

import ast
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from string import Formatter

import pytest

import embr
from embr.i18n import (
    LIST_SEPARATOR,
    Language,
    current,
    effective,
    keys_in_source,
    set_language,
    table,
    template_key,
    tr,
)

UNKNOWN = ["zz no such key", "zz no such key {0} {", "zz {{x}} } {name}"]


@pytest.fixture
def restore() -> Iterator[None]:
    yield
    set_language(Language.ENGLISH)


@pytest.fixture
def english(restore: None) -> None:
    set_language(Language.ENGLISH)


@pytest.fixture
def chinese(restore: None) -> None:
    set_language(Language.ZH_CN)


def _fields(text: str) -> list[str]:
    """Placeholder names of a str.format() template; [] when text is not a valid one."""
    try:
        return [name for _, name, _, _ in Formatter().parse(text) if name is not None]
    except ValueError:
        return []


def _template_fields(key: str) -> int:
    """Number of {0}, {1}… placeholders of a template key; 0 for any other key."""
    fields = _fields(key)
    return len(set(fields)) if fields and all(f.isdigit() for f in fields) else 0


def _pattern(key: str) -> re.Pattern[str] | None:
    """Regex that matches every text the template `key` formats to."""
    try:
        parsed = list(Formatter().parse(key))
    except ValueError:
        return None
    body = "".join(
        re.escape(lit) + ("(.*?)" if name is not None else "") for lit, name, _, _ in parsed
    )
    return re.compile(body, re.DOTALL)


def _claimed_by_one_template(key: str, text: str, keys: dict[str, re.Pattern[str] | None]) -> bool:
    """True when `text` is no exact key and `key` is the only template that matches it."""
    if text in keys:
        return False
    return [k for k, p in keys.items() if p is not None and p.fullmatch(text)] == [key]


# --- effective -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ui_languages", "expected"),
    [
        (["zh-CN"], Language.ZH_CN),
        (["zh-Hans"], Language.ZH_CN),
        (["zh-Hans-CN"], Language.ZH_CN),
        (["zh_CN"], Language.ZH_CN),
        (["ZH-cn"], Language.ZH_CN),
        (["zh-CN", "en-US"], Language.ZH_CN),
        (["en-US"], Language.ENGLISH),
        (["zh-TW"], Language.ENGLISH),
        (["zh-Hant-TW"], Language.ENGLISH),
        (["ja-JP"], Language.ENGLISH),
        ([], Language.ENGLISH),
        (["en-US", "zh-CN"], Language.ENGLISH),
    ],
)
def test_system_follows_the_first_ui_language(ui_languages: list[str], expected: Language) -> None:
    assert effective(Language.SYSTEM, ui_languages) == expected


@pytest.mark.parametrize("choice", [Language.ENGLISH, Language.ZH_CN])
@pytest.mark.parametrize("ui_languages", [["zh-CN"], ["en-US"], []])
def test_explicit_choice_ignores_the_system(choice: Language, ui_languages: list[str]) -> None:
    assert effective(choice, ui_languages) == choice


# --- set_language / current / table ----------------------------------------------------


def test_english_before_any_call() -> None:
    result = subprocess.run(
        [sys.executable, "-c", "from embr.i18n import current; print(current().value)"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == Language.ENGLISH.value


def test_set_language_changes_current(restore: None) -> None:
    set_language(Language.ZH_CN)
    assert current() == Language.ZH_CN
    set_language(Language.ENGLISH)
    assert current() == Language.ENGLISH


def test_system_is_no_concrete_language(restore: None) -> None:
    with pytest.raises(ValueError):
        set_language(Language.SYSTEM)
    with pytest.raises(ValueError):
        table(Language.SYSTEM)


def test_english_table_is_empty() -> None:
    assert len(table(Language.ENGLISH)) == 0


# --- tr --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text", ["Flash", "", "Files missing: {0}. Re-locate", "{", "a }{ b", "{{x}} {name}"]
)
def test_english_returns_text_unchanged(english: None, text: str) -> None:
    assert tr(text) == text


def test_english_returns_every_chinese_key_unchanged(english: None) -> None:
    for key in table(Language.ZH_CN):
        assert tr(key) == key


@pytest.mark.parametrize("text", UNKNOWN)
def test_chinese_returns_unknown_text_unchanged(chinese: None, text: str) -> None:
    assert tr(text) == text


def test_chinese_translates_exact_keys(chinese: None) -> None:
    for key, translation in table(Language.ZH_CN).items():
        if not _fields(key):
            assert tr(key) == translation, key


def test_chinese_translates_formatted_text(chinese: None) -> None:
    zh = table(Language.ZH_CN)
    keys = {k: _pattern(k) for k in zh}
    for key, translation in zh.items():
        count = _template_fields(key)
        if not count:
            continue
        values = [f"«A{i}»" for i in range(count)]
        text = key.format(*values)
        if _claimed_by_one_template(key, text, keys):
            assert tr(text) == translation.format(*values), key


def test_chinese_translates_a_placeholder_value_that_is_a_key(chinese: None) -> None:
    zh = table(Language.ZH_CN)
    keys = {k: _pattern(k) for k in zh}
    values = [k for k, t in zh.items() if t != k and "{" not in k and "}" not in k]
    for key, translation in zh.items():
        if _template_fields(key) != 1:
            continue
        for value in values:
            text = key.format(value)
            if _claimed_by_one_template(key, text, keys):
                assert tr(text) == translation.format(zh[value])
                return
    pytest.skip("no one-placeholder template and key pair in the Chinese table yet")


def test_chinese_translates_the_parts_of_a_joined_message(chinese: None) -> None:
    """Reasons joined by LIST_SEPARATOR: each part is translated, and a template ending in a
    placeholder does not take in the parts before it."""
    zh = table(Language.ZH_CN)
    head = "Sensor node: changes need confirmation. ESP-IDF: v5.5 -> v6.1"
    text = LIST_SEPARATOR.join((head, "boot.bin: content changed", "unknown reason"))
    parts = (
        zh["{0}: {1}. {2}"].format(
            "Sensor node", zh["changes need confirmation"], tr("ESP-IDF: v5.5 -> v6.1")
        ),
        zh["{0}: content changed"].format("boot.bin"),
        "unknown reason",
    )
    assert tr(text) == zh[LIST_SEPARATOR].join(parts)


def test_chinese_keeps_a_message_whose_wording_has_the_separator(chinese: None) -> None:
    """A reason that is itself "...; ..." is one message, also inside a template."""
    zh = table(Language.ZH_CN)
    reason = next(k for k in zh if LIST_SEPARATOR in k and "{" not in k)
    text = LIST_SEPARATOR.join((f"Sensor node: {reason}. Target chip: A -> B", "unknown"))
    head = zh["{0}: {1}. {2}"].format("Sensor node", zh[reason], tr("Target chip: A -> B"))
    assert tr(text) == zh[LIST_SEPARATOR].join((head, "unknown"))


# --- table consistency -----------------------------------------------------------------


def test_translations_keep_placeholders_and_are_not_empty() -> None:
    for key, translation in table(Language.ZH_CN).items():
        assert translation, key
        assert set(_fields(translation)) == set(_fields(key)), key


def _source_keys() -> set[str]:
    """Keys of every tr() and N_() call in the package: the UI, the app layer and the core
    messages the UI shows."""
    package = Path(embr.__file__).parent
    return {key for path in sorted(package.rglob("*.py")) for key in keys_in_source(path)}


def test_every_interface_text_has_a_translation() -> None:
    assert sorted(_source_keys() - set(table(Language.ZH_CN))) == []


def test_every_translation_is_used() -> None:
    assert sorted(set(table(Language.ZH_CN)) - _source_keys()) == []


_WORD = re.compile(r"[^\W\d_]{2}")


def _text_literals(node: ast.AST) -> Iterator[tuple[int, str]]:
    """(line, value) of the string constants in an expression that end up in its value:
    call arguments and subscript indexes are skipped, since there a literal is a key, a
    name or a format (doc_str(doc, "name"), d["id"], strftime("%H:%M")), not text shown
    to the user."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.lineno, node.value
    elif isinstance(node, ast.Call):
        yield from _text_literals(node.func)
    elif isinstance(node, ast.Subscript):
        yield from _text_literals(node.value)
    else:
        for child in ast.iter_child_nodes(node):
            yield from _text_literals(child)


def test_translated_f_strings_embed_no_untranslated_text() -> None:
    """A tr() or N_() f-string must not carry text inside a {…} expression, as in
    tr(f"last resolved {resolved or 'never'}"): the key turns that part into a
    placeholder, so the literal is shown but never translated. A string constant in a
    placeholder expression counts as text when it holds two letters in a row; single
    characters, punctuation, separators and format specs pass, and so do constants
    passed as call arguments or used as subscript indexes. Such text is translated on
    its own (tr("never")) or the sentence is split into complete keys."""
    package = Path(embr.__file__).parent
    found: list[str] = []
    for path in sorted(package.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = getattr(func, "id", None) or getattr(func, "attr", None)
            if name not in ("tr", "N_"):
                continue
            for arg in node.args:
                if not isinstance(arg, ast.JoinedStr):
                    continue
                for part in arg.values:
                    if not isinstance(part, ast.FormattedValue):
                        continue
                    for line, text in _text_literals(part.value):
                        if _WORD.search(text):
                            relative = path.relative_to(package).as_posix()
                            found.append(f"{relative}:{line}: {text!r}")
    assert not found, "untranslated text inside a translated f-string:\n" + "\n".join(found)


# --- template_key ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("parts", "expected"),
    [
        (["Files missing: ", None, ". Re-locate"], "Files missing: {0}. Re-locate"),
        (["Copy ", None, " to ", None, " (", None, ")"], "Copy {0} to {1} ({2})"),
        ([None, " and ", None], "{0} and {1}"),
        (["Use {x} or ", None, "}"], "Use {{x}} or {0}}}"),
        (["Close"], "Close"),
        (["{x}"], "{{x}}"),
        ([None], "{0}"),
    ],
)
def test_template_key(parts: list[str | None], expected: str) -> None:
    assert template_key(parts) == expected


# --- keys_in_source --------------------------------------------------------------------

SOURCE = """\
from embr.i18n import N_, tr

tr("a")
N_("b")
tr(f"x {y} z")
tr("p" "q")
tr(f"{v!r:>4} left")
tr(f"{{x}} {y}")
tr(variable)
tr(call())
label("c")
label(tr("m"), tr("n"))


def later():
    return tr("a")
"""


def test_keys_in_source(tmp_path: Path) -> None:
    path = tmp_path / "screen.py"
    path.write_text(SOURCE, encoding="utf-8")

    assert keys_in_source(path) == [
        "a",
        "b",
        "x {0} z",
        "pq",
        "{0} left",
        "{{x}} {0}",
        "m",
        "n",
        "a",
    ]
