"""embr-cli import: an ESP-IDF build folder as a new tracking firmware, the project and
group made when missing (and removed again when the import fails), a build followed
already, and which PlatformIO paths need --env. The PlatformIO import itself is
Library.import_pio, covered by tests/app."""

import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from cli_testkit import Ran, gui_data, idf_copy

from embr.app import versions as app_versions
from embr.core.storage.paths import AppPaths

PIO_PROJECT = Path(__file__).parents[1] / "fixtures" / "pio" / "arduino_esp32_16mb"


@pytest.fixture(autouse=True)
def no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def read_state(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)


def _projects(root: AppPaths) -> list[Path]:
    return sorted(root.projects.glob("*.toml"))


def test_import_into_a_new_project_and_group(
    run: Callable[..., Ran], root: AppPaths, tmp_path: Path
) -> None:
    build = idf_copy(tmp_path / "hello")
    args = ("import", "--build-dir", str(build), "--project", "Station", "--group", "board")
    ran = run(*args)
    assert ran.code == 0, ran.err
    first, second = ran.out.splitlines()
    assert first.startswith("Imported hello (idf_build, esp32s3) as Station/board/hello_esp32s3 (")
    assert second == "Created project Station, group board"
    listed = run("list", "--json").json["data"]["firmware"]
    assert [f["path"] for f in listed] == [first.split(" as ")[1].rsplit(" (", 1)[0]]


def test_a_build_name_a_firmware_cannot_have_is_cleaned(
    run: Callable[..., Ran], root: AppPaths, tmp_path: Path
) -> None:
    """The default name comes from the build (its project name): characters a name cannot
    hold become "_" instead of failing the import, so the path stays PROJECT/GROUP/NAME."""
    build = idf_copy(tmp_path / "hello")
    description = build / "project_description.json"
    data = json.loads(description.read_text(encoding="utf-8"))
    data["project_name"] = "hello/main:v2"
    description.write_text(json.dumps(data), encoding="utf-8")
    ran = run("import", "--build-dir", str(build), "--project", "Station", "--json")
    assert ran.code == 0, ran.out
    (firmware,) = ran.json["data"]["firmware"]
    assert (firmware["path"], firmware["name"]) == ("Station/hello_main_v2", "hello_main_v2")


def test_json_and_a_name(run: Callable[..., Ran], root: AppPaths, tmp_path: Path) -> None:
    with gui_data(root) as gui:
        project = gui.library.create_project("Station")
        gui.library.add_group(project.id, "board")
    build = idf_copy(tmp_path / "hello")
    ran = run(
        "import", "--build-dir", str(build), "--name", "main", "--project", "station",
        "--group", "board", "--json",
    )  # fmt: skip
    assert ran.code == 0, ran.out
    data = ran.json["data"]
    assert data["created"] == []
    (firmware,) = data["firmware"]
    assert (firmware["path"], firmware["name"], firmware["source"], firmware["chip"]) == (
        "Station/board/main",
        "main",
        "idf_build",
        "esp32s3",
    )
    assert firmware["build_dir"] == build.resolve().as_posix() and firmware["env"] is None


def test_a_build_followed_already(run: Callable[..., Ran], root: AppPaths, tmp_path: Path) -> None:
    build = idf_copy(tmp_path / "hello")
    assert run("import", "--build-dir", str(build)).code == 0
    ran = run("import", "--build-dir", str(build), "--project", "New", "--json")
    assert (ran.code, ran.json["error"]["code"]) == (2, "already_tracked")
    assert ran.json["error"]["firmware"]["path"] == "hello_esp32s3"
    assert _projects(root) == []  # the project made for it is gone again


def test_a_folder_that_is_no_build_fails_and_leaves_nothing(
    run: Callable[..., Ran], root: AppPaths, tmp_path: Path
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    ran = run("import", "--build-dir", str(empty), "--project", "Station", "--json")
    assert (ran.code, ran.json["error"]["code"]) == (1, "failed")
    assert _projects(root) == []
    assert list(root.firmwares.glob("*.toml")) == []


def test_which_paths_take_env(run: Callable[..., Ran], root: AppPaths, tmp_path: Path) -> None:
    pio = tmp_path / "pio"
    (pio / ".pio" / "build" / "esp32dev").mkdir(parents=True)
    (pio / "platformio.ini").write_text("[env:esp32dev]\n", encoding="utf-8")
    build = idf_copy(tmp_path / "hello")
    for args in (
        ("--build-dir", str(pio)),  # a PlatformIO project needs --env
        ("--build-dir", str(pio / ".pio" / "build" / "esp32dev"), "--env", "other"),
        ("--build-dir", str(build), "--env", "esp32dev"),  # no PlatformIO project
        ("--build-dir", str(pio), "--env", "a", "--env", "b", "--name", "x"),
        ("--build-dir", str(build), "--group", "board"),  # a group needs a project
    ):
        ran = run("import", *args, "--json")
        assert (ran.code, ran.json["error"]["code"]) == (2, "usage"), args
    assert _projects(root) == []


@pytest.mark.parametrize("kind", ["idf", "pio"])
def test_a_name_it_cannot_have_is_refused_before_anything_is_made(
    run: Callable[..., Ran], root: AppPaths, tmp_path: Path, kind: str
) -> None:
    """Checked before the import for both kinds of build: a PlatformIO firmware is named
    after it is made, which would otherwise leave it behind."""
    if kind == "idf":
        build = ("--build-dir", str(idf_copy(tmp_path / "hello")))
    else:
        project = tmp_path / "pio"
        shutil.copytree(PIO_PROJECT, project)
        build = ("--build-dir", str(project), "--env", "esp32dev")
    ran = run("import", *build, "--name", "a/b", "--project", "Station", "--json")
    assert (ran.code, ran.json["error"]["code"]) == (2, "usage"), ran.out
    assert _projects(root) == []
    assert list(root.firmwares.glob("*.toml")) == []
