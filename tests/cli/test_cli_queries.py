"""embr-cli list, show, check, versions and command: naming a firmware, what is printed,
and that nothing the GUI keeps is written."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from cli_testkit import Ran, app_moved, gui_data, idf_copy, rebuilt

from embr.app import versions as app_versions
from embr.app.sorting import SortMode
from embr.cli import select
from embr.cli.output import display_width
from embr.core.serial import ConnectionType, PortInfo
from embr.core.storage.paths import AppPaths
from embr.core.versions import Origin

BRIDGE = PortInfo(
    "COM7", 0x1A86, 0x55D3, None, "USB-SERIAL CH343", ConnectionType.UART_BRIDGE, None
)


@pytest.fixture(autouse=True)
def no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def read_state(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)


@pytest.fixture(autouse=True)
def one_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(select, "list_ports", lambda: [BRIDGE])


@dataclass(frozen=True)
class Setup:
    tracked: str
    loose: str
    build: Path
    toml: Path


@pytest.fixture
def setup(root: AppPaths, tmp_path: Path) -> Setup:
    """Project Station, group board: the tracking firmware "hello" (an ESP-IDF build);
    standalone: the empty fixed firmware "loose"."""
    build = idf_copy(tmp_path / "hello")
    with gui_data(root) as gui:
        library = gui.library
        project = library.create_project("Station")
        library.add_group(project.id, "board")
        tracked = library.import_idf(build, name="hello", project_id=project.id, device="board")
        loose = library.create_firmware("loose")
    return Setup(tracked.id, loose.id, build, root.firmwares / f"{tracked.id}.toml")


def _unchanged(root: AppPaths, setup: Setup) -> Callable[[], None]:
    """A check that the firmware file and settings.ini are as they are now."""
    toml = setup.toml.read_bytes()
    settings = root.settings.read_bytes() if root.settings.exists() else None

    def check() -> None:
        assert setup.toml.read_bytes() == toml
        assert (root.settings.read_bytes() if root.settings.exists() else None) == settings

    return check


# ---- naming a firmware -------------------------------------------------------------------


def test_a_firmware_by_id_path_or_build_folder(run: Callable[..., Ran], setup: Setup) -> None:
    for named in (
        [setup.tracked],
        ["Station/board/hello"],
        ["station/BOARD/Hello"],  # case ignored
        ["--build-dir", str(setup.build)],
    ):
        ran = run("check", *named, "--json")
        assert ran.code == 0, ran.err
        assert ran.json["data"]["id"] == setup.tracked
        assert ran.json["data"]["path"] == "Station/board/hello"
    assert run("check", "loose", "--json").json["data"]["id"] == setup.loose


def test_a_firmware_not_found_lists_similar_ones(run: Callable[..., Ran], setup: Setup) -> None:
    ran = run("show", "Station/hello", "--json")  # it is in a group
    assert ran.code == 2
    error = ran.json["error"]
    assert error["code"] == "not_found"
    assert error["candidates"] == [{"id": setup.tracked, "path": "Station/board/hello"}]
    assert run("show", "--build-dir", str(setup.build.parent)).code == 2
    both = run("show", "loose", "--build-dir", str(setup.build), "--json")
    assert (both.code, both.json["error"]["code"]) == (2, "usage")
    assert run("show").code == 2


def test_two_firmware_of_the_same_path_are_ambiguous(
    run: Callable[..., Ran], root: AppPaths, setup: Setup
) -> None:
    with gui_data(root) as gui:
        # names from an Embr that did not limit them: "A/b" + "c" and "A" + "b/c"
        context = gui.context
        first = context.projects.create("A/b")
        second = context.projects.create("A")
        one = context.projects.create_firmware(context.firmware, first.id, "c")
        other = context.projects.create_firmware(context.firmware, second.id, "b/c")
    ran = run("show", "A/b/c", "--json")
    assert (ran.code, ran.json["error"]["code"]) == (2, "ambiguous")
    assert {c["id"] for c in ran.json["error"]["candidates"]} == {one.id, other.id}
    assert run("show", one.id).code == 0  # the id always names one


# ---- list --------------------------------------------------------------------------------


def test_list(run: Callable[..., Ran], setup: Setup) -> None:
    ran = run("list")
    assert ran.out.splitlines() == [
        "PATH                 SOURCE     CHIP     ID",
        "-------------------  ---------  -------  --------------------------",
        f"Station/board/hello  idf_build  esp32s3  {setup.tracked}",
        f"loose                manual     -        {setup.loose}",
    ]
    data = run("list", "--json").json["data"]
    assert [p["name"] for p in data["projects"]] == ["Station"]
    assert data["projects"][0]["groups"] == ["board"]
    assert data["firmware"][0] == {
        "id": setup.tracked,
        "name": "hello",
        "path": "Station/board/hello",
        "project": "Station",
        "group": "board",
        "source": "idf_build",
        "chip": "esp32s3",
    }
    only = run("list", "--project", "station", "--json").json["data"]["firmware"]
    assert [f["id"] for f in only] == [setup.tracked]
    missing = run("list", "--project", "nope", "--json")
    assert (missing.code, missing.json["error"]["code"]) == (2, "not_found")


def test_list_gives_the_chip_of_a_build_imported_from_the_command_line(
    run: Callable[..., Ran], setup: Setup, tmp_path: Path
) -> None:
    build = idf_copy(tmp_path / "other")
    assert run("import", "--build-dir", str(build), "--name", "other").code == 0
    listed = {f["name"]: f["chip"] for f in run("list", "--json").json["data"]["firmware"]}
    assert listed["other"] == "esp32s3"  # its file holds no chip: the command line saves none


def test_list_keeps_the_dragged_order_whatever_the_window_sorts_by(
    run: Callable[..., Ran], root: AppPaths
) -> None:
    """The window's sort is a view of its own; the command line lists the order the
    firmware were dragged into, so scripts see the same order every time."""
    with gui_data(root) as gui:
        library = gui.library
        ids = {name: library.create_firmware(name).id for name in ("beta", "alpha", "gamma")}
        library.set_firmware_order([ids["gamma"], ids["alpha"], ids["beta"]])
        library.set_sort_mode(SortMode.NAME)
    before = root.settings.read_bytes()
    names = [f["name"] for f in run("list", "--json").json["data"]["firmware"]]
    assert names == ["gamma", "alpha", "beta"]
    assert root.settings.read_bytes() == before  # the command line never writes it


# ---- show and check ----------------------------------------------------------------------


def test_show(run: Callable[..., Ran], root: AppPaths, setup: Setup) -> None:
    unchanged = _unchanged(root, setup)
    ran = run("show", "Station/board/hello")
    lines = ran.out.splitlines()
    assert lines[0] == f"Firmware   hello ({setup.tracked})"
    assert lines[1] == "Path       Station/board/hello"
    assert lines[2].startswith("Source     idf_build, ") and lines[2].endswith("/hello/build")
    assert "ADDRESS  KIND" in ran.out and "hello_esp32s3.bin" in ran.out
    data = run("show", setup.tracked, "--json").json["data"]
    assert (data["source"], data["chip"], data["group"]) == ("idf_build", "esp32s3", "board")
    assert data["build_dir"] == setup.build.resolve().as_posix()
    app = next(e for e in data["entries"] if e["kind"] == "app")
    assert (app["name"], app["address"]) == ("hello_esp32s3.bin", 0x10000)
    unchanged()


def test_show_says_where_the_erase_setting_applies(
    run: Callable[..., Ran], root: AppPaths, setup: Setup
) -> None:
    """flash erases only with --erase-all; the firmware's own setting is the window's."""
    assert "Erase all  no\n" in run("show", setup.tracked).out
    with gui_data(root) as gui:
        gui.library.set_param(setup.tracked, "erase_all", True)
    ran = run("show", setup.tracked)
    assert "Erase all  yes, in the window (flash here needs --erase-all)\n" in ran.out
    assert run("show", setup.tracked, "--json").json["data"]["erase_all"] is True


def test_check_follows_a_new_build_without_saving_it(
    run: Callable[..., Ran], root: AppPaths, setup: Setup
) -> None:
    unchanged = _unchanged(root, setup)
    assert run("check", setup.tracked).out == "hello: ok\n"
    rebuilt(setup.build)
    ran = run("check", setup.tracked)
    assert (ran.code, ran.out.splitlines()[0]) == (
        0,
        f"hello: updated ({'the build changed; followed automatically'})",
    )
    data = run("check", setup.tracked, "--json").json["data"]
    assert (data["state"], data["flashable"]) == ("updated", True)
    unchanged()  # the GUI accepts and saves it itself, as without the command line


def test_check_of_a_change_that_needs_confirming_ends_with_0(
    run: Callable[..., Ran], setup: Setup
) -> None:
    app_moved(setup.build, 0x20000)
    ran = run("check", setup.tracked)
    assert ran.code == 0
    assert ran.out.splitlines()[0] == "hello: needs_confirmation (changes need confirmation)"
    assert ran.out.splitlines()[-1] == "Confirm the changes in the Embr window before flashing."
    data = run("check", setup.tracked, "--json").json["data"]
    assert (data["state"], data["flashable"]) == ("needs_confirmation", False)
    assert data["changes"]


# ---- versions ----------------------------------------------------------------------------


def test_versions(run: Callable[..., Ran], root: AppPaths, setup: Setup) -> None:
    empty = run("versions", setup.tracked)
    assert empty.out == "No versions yet.\n", (empty.code, empty.err)
    with gui_data(root) as gui:
        backups, store = gui.library.versions, gui.context.versions
        first = backups.backup(setup.tracked, origin=Origin.MANUAL)
        store.rename(first.id, "客户演示版")
        rebuilt(setup.build)
        second = backups.backup(setup.tracked, origin=Origin.CLI, note="from a hook")
        store.set_pinned(second.id, True)
    lines = run("versions", setup.tracked).out.splitlines()
    assert lines[0].split() == [
        "#",
        "Name",
        "Created",
        "Git",
        "PROJECT_VER",
        "Framework",
        "Origin",
        "Changes",
        "Flashed",
        "Pinned",
    ]
    # no git here: #2 is named after its PROJECT_VER, "1"; the wide name lines up as two
    # columns a character
    assert lines[2].startswith("2  1           ") and lines[2].endswith("  yes")
    assert "  CLI  " in lines[2] and "hello_esp32s3.bin" in lines[2]  # changed since #1
    assert lines[3].startswith("1  客户演示版  ")
    before_date = [display_width(line[: line.index(" 20")]) for line in lines[2:4]]
    assert before_date[0] == before_date[1]  # the Created column starts at one place
    data = run("versions", setup.tracked, "--json").json["data"]["versions"]
    assert [(v["seq"], v["origin"], v["pinned"], v["note"]) for v in data] == [
        (2, "CLI", True, "from a hook"),
        (1, "manual", False, ""),
    ]
    assert data[0]["changes"] == "hello_esp32s3.bin"
    assert data[1]["changes"] is None
    assert data[0]["framework"].startswith("ESP-IDF ")
    assert {e["kind"] for e in data[0]["entries"]} >= {"bootloader", "app"}


# ---- command -----------------------------------------------------------------------------


def test_command(run: Callable[..., Ran], setup: Setup) -> None:
    ran = run("command", "Station/board/hello", "--port", "COM7")
    assert ran.code == 0, ran.err
    line = ran.out.strip()
    # the GUI's command bar shows the same line
    assert line.startswith("esptool --chip esp32s3 -p COM7 -b 460800 ")
    assert "hello_esp32s3.bin" in line
    assert "--erase-all" not in line  # only when asked for
    asked = run("command", setup.tracked, "--port", "COM7", "--erase-all", "--baud", "460800")
    assert asked.code == 0, asked.err
    assert "--erase-all" in asked.out and "-b 460800" in asked.out
    data = run("command", setup.tracked, "--port", "COM7", "--json").json["data"]
    assert (data["command"], data["chip"]) == (line, "esp32s3")


def test_command_of_a_version_and_of_an_unconfirmed_build(
    run: Callable[..., Ran], root: AppPaths, setup: Setup
) -> None:
    with gui_data(root) as gui:
        gui.library.versions.backup(setup.tracked, origin=Origin.MANUAL)
    app_moved(setup.build, 0x20000)
    refused = run("command", setup.tracked, "--port", "COM7", "--json")
    assert (refused.code, refused.json["status"]) == (3, "refused")
    assert refused.json["error"]["code"] == "needs_confirmation"
    assert refused.json["error"]["changes"]
    version = run("command", setup.tracked, "--port", "COM7", "--version", "1")
    assert version.code == 0 and "archive" in version.out  # the stored files, not the build
    missing = run("command", setup.tracked, "--port", "COM7", "--version", "9", "--json")
    assert (missing.code, missing.json["error"]["code"]) == (2, "not_found")
