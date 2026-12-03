"""`skill show`: the agent skill of this Embr, filled in with its folder, its command line and
its version. The template is SKILL.md in skills/embr/ next to the executables when frozen,
else the package resource; the agent saves the output as its own skill file (Embr writes
nothing outside its folder). Nothing in the data folder is opened."""

import argparse
import re
import sys
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path

from embr import __version__
from embr.cli.output import AddCommand, CliError, Output
from embr.core.storage import paths as storage_paths

SKILL_DIR = ("skills", "embr")
"""Where the skill files are: below the program folder when frozen, below embr.resources
when run from source."""
TEMPLATE = "SKILL.md"
SKILL_FILES = (TEMPLATE, "INSTALL.md")
"""The files of the skill; the release package carries them in skills/embr/."""
PLACEHOLDERS = ("{{EMBR_DIR}}", "{{EMBR_CLI}}", "{{EMBR_VERSION}}")
SKILL_VERSION = re.compile(r"^- Skill version: (\d+\.\d+\.\d+) ", re.MULTILINE)
"""The version of the skill text, written by hand in the template (not a placeholder);
it changes only when the text does, so an agent can tell its own edits from new text."""


def add(command: AddCommand) -> None:
    skill = command("skill", "the agent skill of this Embr")
    actions = skill.add_subparsers(dest="skill_command", metavar="ACTION", parser_class=type(skill))
    actions.required = True
    summary = "print SKILL.md filled in for this Embr folder (plain text, never JSON)"
    show = actions.add_parser("show", help=summary, description=summary)
    show.add_argument("--json", action="store_true", help="errors as one JSON object")
    show.set_defaults(run=run_show)


def template_path() -> Traversable:
    """SKILL.md in skills/embr/ of the program folder when frozen (the copy users see),
    else the package resource."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent.joinpath(*SKILL_DIR, TEMPLATE)
    return files("embr.resources").joinpath(*SKILL_DIR, TEMPLATE)


def cli_executable() -> Path:
    """The command line agents call: this executable when frozen; from source, the
    embr-cli.exe that installing the project puts next to the Python interpreter."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve()
    from embr.cli import PROG  # the one place the program name is defined

    return Path(sys.executable).parent.resolve() / f"{PROG}.exe"


def filled(template: str) -> str:
    """The template with the Embr folder, the command line (absolute, forward slashes)
    and the version in place of PLACEHOLDERS."""
    values = (
        storage_paths.default_root().resolve().as_posix(),
        cli_executable().as_posix(),
        __version__,
    )
    for placeholder, value in zip(PLACEHOLDERS, values, strict=True):
        template = template.replace(placeholder, value)
    return template


def run_show(_options: argparse.Namespace, out: Output) -> int:
    path = template_path()
    try:
        template = path.read_text(encoding="utf-8")
    except OSError as exc:
        shown = str(path).replace("\\", "/")
        raise CliError("failed", f"The skill template is missing: {shown}") from exc
    return out.raw(filled(template))
