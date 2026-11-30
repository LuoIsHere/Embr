"""Characters a project, group or firmware name cannot contain.

"/" separates project, group and name when the command line names a firmware by its path;
the others are not allowed in Windows file names, and a name becomes the default file name
of a merged image or an export. Build version names are not limited (the command line
names a version by its number).
"""

FORBIDDEN = '/\\:*?"<>|'
"""Shown to the user as they are, in this order."""


def _forbidden(char: str) -> bool:
    return char in FORBIDDEN or ord(char) < 0x20 or ord(char) == 0x7F


def invalid_characters(name: str) -> str:
    """The characters of `name` a name cannot contain, each once, in order of appearance;
    "" for a valid name."""
    found: list[str] = []
    for char in name:
        if _forbidden(char) and char not in found:
            found.append(char)
    return "".join(found)


def check_name(name: str) -> str:
    """`name` unchanged; ValueError naming the characters it cannot contain."""
    bad = invalid_characters(name)
    if bad:
        shown = " ".join(c if c.isprintable() else f"U+{ord(c):04X}" for c in bad)
        raise ValueError(f"a name cannot contain {shown}")
    return name


def clean_name(name: str) -> str:
    """`name` with every character a name cannot contain replaced by "_": for names that
    come from a build or a package, not typed by the user."""
    return "".join("_" if _forbidden(char) else char for char in name)
