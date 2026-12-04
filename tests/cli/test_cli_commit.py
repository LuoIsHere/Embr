"""Naming a stored build version by its git commit (--commit HASH): command, merge, versions
and build-version. One commit can have several versions; none is picked for the user."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from cli_testkit import Ran, gui_data, idf_copy, rebuilt

from embr.app import versions as app_versions
from embr.cli import select
from embr.core.serial import ConnectionType, PortInfo
from embr.core.storage.paths import AppPaths
from embr.core.vcs import GitState
from embr.core.versions import Origin

BRIDGE = PortInfo(
    "COM7", 0x1A86, 0x55D3, None, "USB-SERIAL CH343", ConnectionType.UART_BRIDGE, None
)
TAGGED = "a1b2c3d4e5" + "0" * 30
"""Version #1: built exactly on a tag, so its describe text shows no hash."""
WORK = "b7" * 20
"""Versions #2 and #3: two builds of uncommitted changes on one commit."""


@pytest.fixture(autouse=True)
def one_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(select, "list_ports", lambda: [BRIDGE])


@dataclass(frozen=True)
class Setup:
    firmware: str
    out: Path


@pytest.fixture
def setup(root: AppPaths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Setup:
    """The tracking firmware "hello" with versions #1 (TAGGED, clean) and #2, #3 (WORK,
    dirty)."""
    states = [
        GitState(commit=TAGGED, describe="v1.0", dirty=False),
        GitState(commit=WORK, describe="v1.0-1-gb7b7b7b-dirty", dirty=True),
        GitState(commit=WORK, describe="v1.0-1-gb7b7b7b-dirty", dirty=True),
    ]

    def read_state(*_args: object, **_kwargs: object) -> GitState:
        return states.pop(0)

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)
    build = idf_copy(tmp_path / "hello")
    with gui_data(root) as gui:
        library = gui.library
        firmware = library.import_idf(build, name="hello")
        for _ in range(3):
            library.versions.backup(firmware.id, origin=Origin.MANUAL)
            rebuilt(build)
    assert not states  # every backup read the git state
    out = tmp_path / "out"
    out.mkdir()
    return Setup(firmware.id, out)


def test_a_commit_names_its_version(run: Callable[..., Ran], setup: Setup) -> None:
    by_number = run("command", "hello", "--port", "COM7", "--version", "1")
    for commit in (TAGGED[:4], TAGGED[:7].upper(), TAGGED):
        ran = run("command", "hello", "--port", "COM7", "--commit", commit)
        assert ran.code == 0, ran.err
        assert ran.out == by_number.out  # the stored files of #1
    image = setup.out / "v.bin"
    merged = run("merge", "hello", "--commit", TAGGED[:7], "-o", str(image), "--json")
    assert merged.code == 0, merged.err
    assert (merged.json["data"]["version"], merged.json["data"]["git_commit"]) == (1, TAGGED)


def test_several_versions_of_one_commit_are_ambiguous(
    run: Callable[..., Ran], setup: Setup
) -> None:
    ran = run("command", "hello", "--port", "COM7", "--commit", WORK[:7], "--json")
    assert (ran.code, ran.json["status"]) == (2, "usage")
    error = ran.json["error"]
    assert error["code"] == "ambiguous"
    assert "--version N" in error["message"]
    candidates = error["candidates"]
    assert [c["seq"] for c in candidates] == [3, 2]
    assert all(c["git_commit"] == WORK and c["git_dirty"] for c in candidates)
    assert {"name", "git_describe", "created_at", "note"} <= set(candidates[0])


def test_an_unknown_commit_lists_the_stored_ones(run: Callable[..., Ran], setup: Setup) -> None:
    ran = run("merge", "hello", "--commit", "ffff", "-o", str(setup.out / "x.bin"), "--json")
    assert (ran.code, ran.json["error"]["code"]) == (2, "not_found")
    assert [c["seq"] for c in ran.json["error"]["candidates"]] == [3, 2, 1]
    assert not (setup.out / "x.bin").exists()


@pytest.mark.parametrize(
    "options",
    [
        ["--commit", "abc"],  # too short
        ["--commit", "a1b2g3"],  # not hex
        ["--commit", "a" * 65],  # too long
        ["--version", "1", "--commit", TAGGED[:7]],  # one or the other
    ],
)
def test_bad_commit_options(run: Callable[..., Ran], setup: Setup, options: list[str]) -> None:
    ran = run("command", "hello", "--port", "COM7", *options, "--json")
    assert (ran.code, ran.json["status"]) == (2, "usage")


def test_versions_of_a_commit(run: Callable[..., Ran], setup: Setup) -> None:
    data = run("versions", "hello", "--commit", WORK[:6], "--json").json["data"]
    assert [v["seq"] for v in data["versions"]] == [3, 2]
    assert data["versions"][1]["changes"]  # still compared with #1, which is not listed
    none = run("versions", "hello", "--commit", "ffff")
    assert none.out == "No version made from ffff.\n"
    lines = run("versions", "hello").out.splitlines()
    rows = {line.split()[0]: line for line in lines[2:]}
    assert "v1.0 (a1b2c3d)" in rows["1"]  # on a tag: the describe text shows no hash
    assert "v1.0-1-gb7b7b7b-dirty " in rows["3"] and "(b7b7b7b)" not in rows["3"]


def test_build_version_by_commit(run: Callable[..., Ran], setup: Setup) -> None:
    pinned = run("build-version", "pin", "hello", "--commit", TAGGED[:7], "--json")
    assert pinned.code == 0, pinned.err
    assert (pinned.json["data"]["version"]["seq"], pinned.json["data"]["version"]["pinned"]) == (
        1,
        True,
    )
    noted = run("build-version", "note", "hello", "--commit", TAGGED[:7], "42", "--json")
    assert noted.json["data"]["version"]["note"] == "42"
    ambiguous = run("build-version", "rename", "hello", "--commit", WORK[:7], "x", "--json")
    assert ambiguous.json["error"]["code"] == "ambiguous"
    for words in (["note", "hello", "text"], ["note", "hello", "1", "--commit", "a1b2", "t"]):
        ran = run("build-version", *words, "--json")
        assert (ran.code, ran.json["error"]["code"]) == (2, "usage")
        assert ran.json["error"]["message"] == "Name one version: N or --commit HASH."


def test_a_number_with_options_between_the_arguments(run: Callable[..., Ran], setup: Setup) -> None:
    """N may be left out, yet options between the arguments still leave N in its place."""
    noted = run("build-version", "note", "hello", "2", "--json", "text")
    assert noted.code == 0, noted.err
    assert noted.json["data"]["version"]["note"] == "text"
    pinned = run("build-version", "pin", "hello", "--json", "3")
    assert pinned.json["data"]["version"]["seq"] == 3
