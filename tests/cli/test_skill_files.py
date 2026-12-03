"""The skill files shipped with Embr (SKILL.md, INSTALL.md): the template keeps its
placeholders and nothing machine-specific, and every command they name exists."""

import re
import subprocess
from importlib.resources import files
from pathlib import Path

import pytest

from embr.cli import build_parser, skill
from embr.cli.output import CliError

REPO = Path(__file__).resolve().parents[2]
NAMES = ("SKILL.md", "INSTALL.md")
SKILL_VERSION = re.compile(r"^- Skill version: (\d+\.\d+\.\d+) ", re.MULTILINE)
VERSION = re.compile(r"\b\d+\.\d+\.\d+\b")
ABSOLUTE = re.compile(r"\b[A-Za-z]:[\\/]|/Users/|/home/")
SPAN = re.compile(r"`([^`\n]+)`")
EXECUTABLE = re.compile(r'^"[^"]*"\s+')
"""A quoted command line in front of a command: "{{EMBR_CLI}}" or "<Embr folder>/embr-cli.exe"."""
SAMPLES = {"N": "1"}
"""Sample values for placeholders the parser checks (--version N takes a number)."""


def text(name: str) -> str:
    return files("embr.resources").joinpath(*skill.SKILL_DIR, name).read_text(encoding="utf-8")


def mentioned_commands(document: str) -> list[list[str]]:
    """Code spans that name a command: an optional quoted command line, then a lowercase
    command word followed by arguments (`check FW --json`, `skill show`)."""
    found: list[list[str]] = []
    for span in SPAN.findall(document):
        words = EXECUTABLE.sub("", span).split()
        if len(words) >= 2 and words[0].isalpha() and words[0].islower():
            found.append(words)
    return found


def test_template_keeps_its_placeholders() -> None:
    template = text("SKILL.md")
    for placeholder in skill.PLACEHOLDERS:
        assert placeholder in template
    assert ".exe" not in template


@pytest.mark.parametrize("name", NAMES)
def test_files_are_plain_ascii_without_local_paths(name: str) -> None:
    document = text(name)
    assert document.isascii()
    assert not ABSOLUTE.search(document)


def test_only_the_skill_version_line_holds_a_version() -> None:
    template = text("SKILL.md")
    assert len(SKILL_VERSION.findall(template)) == 1
    assert not VERSION.search(SKILL_VERSION.sub("", template))
    assert not VERSION.search(text("INSTALL.md"))


@pytest.mark.parametrize("name", NAMES)
def test_named_commands_parse(name: str) -> None:
    """Each command as written (with sample values) is one the parser accepts; a span may
    leave out required options it does not discuss (`flash FW --version N`)."""
    mentioned = mentioned_commands(text(name))
    assert mentioned
    for words in mentioned:
        args = [SAMPLES.get(word, word) for word in words]
        try:
            build_parser().parse_args(args)
        except CliError as exc:
            if "arguments are required" in str(exc):
                continue
            pytest.fail(f"{' '.join(words)}: {exc}")


def test_there_is_one_copy_of_the_skill_files() -> None:
    try:
        listed = subprocess.run(
            ["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True
        ).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    copies = sorted(path for path in listed if Path(path).name in NAMES)
    assert copies == [f"src/embr/resources/skills/embr/{name}" for name in sorted(NAMES)]
