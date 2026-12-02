"""embr-cli skill show: the skill template filled in with this Embr's folder, command line and
version, as plain text; nothing in the data folder is opened."""

import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from cli_testkit import Ran

from embr import __version__
from embr.cli import skill
from embr.core.storage.paths import AppPaths

TEMPLATE = (
    "Folder: {{EMBR_DIR}}\n"
    'Run: "{{EMBR_CLI}}" version --json\n'
    "Written for {{EMBR_VERSION}}; again {{EMBR_VERSION}}.\n"
)


@pytest.fixture
def template(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A template in place of the package resource (run from source)."""
    path = tmp_path / "template" / "SKILL.md"
    path.parent.mkdir()
    path.write_text(TEMPLATE, encoding="utf-8")
    monkeypatch.setattr(skill, "template_path", lambda: path)
    return path


def test_show_fills_in_this_embr(run: Callable[..., Ran], root: AppPaths, template: Path) -> None:
    ran = run("skill", "show")
    assert ran.code == 0
    cli = (Path(sys.executable).parent.resolve() / "embr-cli.exe").as_posix()
    assert ran.out == (
        f"Folder: {root.root.resolve().as_posix()}\n"
        f'Run: "{cli}" version --json\n'
        f"Written for {__version__}; again {__version__}.\n"
    )
    assert "{{" not in ran.out and "\\" not in ran.out
    assert not root.root.exists()  # the data folder is never opened


def test_show_is_plain_text_also_with_json(
    run: Callable[..., Ran], root: AppPaths, template: Path
) -> None:
    assert run("skill", "show", "--json").out == run("skill", "show").out


def test_frozen_reads_the_program_folder_copy(
    run: Callable[..., Ran], root: AppPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe = root.root / "embr-cli.exe"
    copy = root.root / "skills" / "embr" / "SKILL.md"
    copy.parent.mkdir(parents=True)
    copy.write_text(TEMPLATE, encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    ran = run("skill", "show")
    assert ran.code == 0
    assert f'Run: "{exe.resolve().as_posix()}" version --json' in ran.out
    assert f"Folder: {root.root.resolve().as_posix()}" in ran.out


def test_a_missing_template_fails(
    run: Callable[..., Ran], root: AppPaths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(skill, "template_path", lambda: tmp_path / "none" / "SKILL.md")
    ran = run("skill", "show")
    assert (ran.code, ran.out) == (1, "")
    assert "The skill template is missing" in ran.err
    error = run("skill", "show", "--json").json["error"]
    assert error["code"] == "failed"


def test_skill_needs_an_action(run: Callable[..., Ran], root: AppPaths) -> None:
    ran = run("skill", "--json")
    assert ran.code == 2 and ran.json["error"]["code"] == "usage"
