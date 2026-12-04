"""Interface text translation.

Source text stays English and is its own key. tr(text) returns the text in the current
language: the exact key, else a template key whose {0}, {1}… placeholders match the
text (so formatted strings translate: tr(f"{name}: file missing") finds the key
"{0}: file missing"); each placeholder value is passed through tr() too (exact key
or template), so a message built from other messages translates as a whole.
A message made of parts joined by LIST_SEPARATOR (reasons, problems) that no key matches as
a whole is translated part by part, each part as long as a key still matches it: a
placeholder takes in a separator only within a whole message of the table, so a template
cannot swallow the parts before it.
Text without a translation is returned unchanged, and English (the default) returns
everything unchanged. Logs never go through tr(); words that stay in English
(PASS, Flash, chip names, esptool modes…) are simply left untranslated in the table.

N_(text) marks a message made outside the UI (app layer) that the UI shows through tr();
it returns the text unchanged and exists so keys_in_source() finds it.
"""

import ast
import re
import string
from collections.abc import Mapping, Sequence
from enum import StrEnum
from pathlib import Path


class Language(StrEnum):
    SYSTEM = "system"
    ENGLISH = "en"
    ZH_CN = "zh_CN"


SETTINGS_KEY = "language"
"""settings.ini [ui] language: a Language value; anything else counts as SYSTEM."""


def effective(choice: Language, ui_languages: Sequence[str]) -> Language:
    """The language to show. SYSTEM -> ZH_CN when the first system UI language is
    Simplified Chinese (zh-CN, zh-Hans, zh-Hans-CN, zh_CN; case and "-"/"_" ignored),
    else ENGLISH; other choices are returned as they are."""
    if choice != Language.SYSTEM:
        return choice
    first = ui_languages[0].replace("_", "-").lower() if ui_languages else ""
    chinese = first in ("zh-cn", "zh-hans") or first.startswith("zh-hans-")
    return Language.ZH_CN if chinese else Language.ENGLISH


def set_language(language: Language) -> None:
    """Use `language` (ENGLISH or ZH_CN) from now on. ValueError for SYSTEM."""
    global _current, _exact, _patterns
    found = table(language)
    patterns: list[tuple[re.Pattern[str], tuple[int, ...], str, str]] = []
    placeholder = _placeholder(found)
    for key, value in found.items():
        compiled = _compile(key, placeholder)
        if compiled is not None:
            patterns.append((*compiled, value, key))
    # the most specific template first: the most fixed text (placeholders not counted)
    specific = {key: len(re.sub(r"\{\d+\}", "", key)) for key in found}
    patterns.sort(key=lambda p: -specific[p[3]])
    _current, _exact = language, found
    _patterns = [(pattern, order, value) for pattern, order, value, _ in patterns]


def current() -> Language:
    """The language set by set_language(); ENGLISH before any call."""
    return _current


def table(language: Language) -> Mapping[str, str]:
    """English key -> translation for `language`; empty for ENGLISH. ValueError for
    SYSTEM."""
    if language == Language.SYSTEM:
        raise ValueError("SYSTEM has no table; resolve it with effective() first")
    if language == Language.ENGLISH:
        return {}
    from embr.i18n.zh_cn import TEXT

    return TEXT


def tr(text: str) -> str:
    """`text` in the current language (see the module docstring)."""
    if not _exact:
        return text
    found = _translated(text)
    if found is not None:
        return found
    # the parts of a list, each as long as possible: a part may itself hold separators
    # (a message whose wording has one, a list inside a message's placeholder)
    parts = _SEPARATOR.split(text)
    if len(parts) == 1:
        return text
    shown: list[str] = []
    start = 0
    while start < len(parts):
        for end in range(len(parts), start, -1):
            piece = LIST_SEPARATOR.join(parts[start:end])
            found = _translated(piece) if end - start > 1 else tr(piece)
            if found is not None:
                shown.append(found)
                start = end
                break
    return _exact.get(LIST_SEPARATOR, LIST_SEPARATOR).join(shown)


def _translated(text: str) -> str | None:
    """`text` translated as one message (an exact key or a template); None if none fits."""
    found = _exact.get(text)
    if found is not None:
        return found
    for pattern, order, value in _patterns:
        match = pattern.fullmatch(text)
        if match is not None:
            values = [""] * len(order)
            for group, index in zip(match.groups(), order, strict=True):
                values[index] = tr(group)
            return value.format(*values)
    return None


def N_(text: str) -> str:
    """Return `text` unchanged; marks an app-layer message for keys_in_source()."""
    return text


LIST_SEPARATOR = N_("; ")
"""Between the parts of a message built from several (see the module docstring)."""
ITEM_SEPARATOR = N_(", ")
"""Between the items of a list in running text (names, options)."""


def template_key(parts: Sequence[str | None]) -> str:
    """Key of a formatted string from its literal parts and its placeholders (None):
    ["Files missing: ", None, ". Re-locate"] -> "Files missing: {0}. Re-locate".
    Literal braces are doubled, as str.format() expects."""
    out: list[str] = []
    count = 0
    for part in parts:
        if part is None:
            out.append(f"{{{count}}}")
            count += 1
        else:
            out.append(part.replace("{", "{{").replace("}", "}}"))
    return "".join(out)


def keys_in_source(path: Path) -> list[str]:
    """Keys of every tr(...) and N_(...) call in a Python file whose first argument is a
    string literal or an f-string (an f-string gives its template_key(); implicit
    concatenation is one string), in file order, duplicates kept. Other arguments
    (variables, calls) are skipped."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[tuple[int, int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        func = node.func
        name = (
            func.id
            if isinstance(func, ast.Name)
            else func.attr
            if isinstance(func, ast.Attribute)
            else ""
        )
        if name not in ("tr", "N_"):
            continue
        key = _literal_key(node.args[0])
        if key is not None:
            found.append((node.lineno, node.col_offset, key))
    return [key for _, _, key in sorted(found)]


_current = Language.ENGLISH
_exact: Mapping[str, str] = {}
_patterns: list[tuple[re.Pattern[str], tuple[int, ...], str]] = []
"""(pattern, placeholder index of each group, translation) for template keys."""


_ENTITY = r"&(?:[A-Za-z]+|#[0-9]+|#x[0-9A-Fa-f]+);"
"""An HTML entity in rich text, such as "&gt;"."""
_SEPARATOR = re.compile(
    r"(?<!&[A-Za-z]{2})(?<!&[A-Za-z]{3})(?<!&[A-Za-z]{4})(?<!&[A-Za-z]{5})(?<!&#[0-9]{2})"
    + re.escape(LIST_SEPARATOR)
)
"""LIST_SEPARATOR, but not the end of an HTML entity followed by a space ("-&gt; ")."""


def _placeholder(found: Mapping[str, str]) -> str:
    """What a placeholder matches: text without a LIST_SEPARATOR, or a whole message of the
    table that has one in its own wording (a separator there joins no list)."""
    own = sorted(
        (k for k in found if LIST_SEPARATOR in k and _compile(k, "") is None),
        key=len,
        reverse=True,  # the longest first: a key that starts another is not taken for it
    )
    words = "".join(f"{re.escape(k)}|" for k in own)
    # an HTML entity ("&gt;") is taken whole: its ";" followed by a space is no separator
    return f"((?:{words}(?:{_ENTITY}|(?!{re.escape(LIST_SEPARATOR)}).)+?))"


def _compile(key: str, placeholder: str) -> tuple[re.Pattern[str], tuple[int, ...]] | None:
    pieces: list[str] = []
    order: list[int] = []
    for literal, field, _, _ in string.Formatter().parse(key):
        pieces.append(re.escape(literal))
        if field is not None:
            if not field.isdigit():
                return None
            pieces.append(placeholder)
            order.append(int(field))
    if not order:
        return None
    return re.compile("".join(pieces), re.DOTALL), tuple(order)


def _literal_key(node: ast.expr) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts: list[str | None] = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            else:
                parts.append(None)
        return template_key(parts)
    return None
