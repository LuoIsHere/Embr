"""embr-cli firmware and build-version: the paths and names actually given, --dry-run
changing nothing, what deleting frees, and the refusals: a firmware another Embr process is
flashing (firmware_busy), one a newer Embr wrote, a missing version."""

import tomllib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
import tomli_w
from cli_testkit import Ran, gui_data, idf_copy, rebuilt

from embr.app import versions as app_versions
from embr.app.operations import JOB_NOTE_SEPARATOR
from embr.core.firmware.model import FIRMWARE_SCHEMA_VERSION
from embr.core.storage.lock import FileLock
from embr.core.storage.paths import AppPaths, port_lock_path
from embr.core.versions import Origin


@pytest.fixture(autouse=True)
def no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def read_state(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)


@dataclass(frozen=True)
class Setup:
    firmware: str
    """hello, tracking, in Station/board, with versions #1 and #2."""
    station: str


@pytest.fixture
def setup(root: AppPaths, tmp_path: Path) -> Setup:
    with gui_data(root) as gui:
        library = gui.library
        station = library.create_project("Station")
        library.add_group(station.id, "board")
        build = idf_copy(tmp_path / "hello")
        firmware = library.import_idf(build, name="hello", project_id=station.id, device="board")
        library.create_project("Lab")
        library.versions.backup(firmware.id, origin=Origin.MANUAL, note="first")
        rebuilt(build)  # #2 has another app; the other files are the same
        library.versions.backup(firmware.id, origin=Origin.MANUAL, note="second")
    return Setup(firmware.id, station.id)


@pytest.fixture
def flashing(root: AppPaths, setup: Setup) -> Iterator[None]:
    """Another process flashing hello on COM7: a second FileLock refuses in this process
    too, so holding one stands in for it."""
    lock = FileLock(port_lock_path(root, "COM7"))
    assert lock.acquire()
    lock.write_note(f"{setup.firmware}{JOB_NOTE_SEPARATOR}COM7")
    yield
    lock.release()


def test_rename_notes_and_tags(run: Callable[..., Ran], setup: Setup) -> None:
    ran = run("firmware", "rename", "Station/board/hello", "S3 main")
    assert (ran.code, ran.out) == (0, "Renamed Station/board/hello to Station/board/S3 main\n")
    ran = run("firmware", "notes", setup.firmware, "bench unit", "--json")
    assert ran.json["data"]["notes"] == "bench unit"
    ran = run("firmware", "tags", "station/board/s3 main", "--set", " a, b,,", "--json")
    data = ran.json["data"]
    assert (data["path"], data["tags"], data["group"]) == (
        "Station/board/S3 main",
        ["a", "b"],
        "board",
    )
    assert run("firmware", "tags", setup.firmware, "--set", "").out == (
        "Cleared the tags of Station/board/S3 main\n"
    )
    bad = run("firmware", "rename", setup.firmware, "a/b", "--json")
    assert (bad.code, bad.json["error"]["code"]) == (2, "usage")


def test_move(run: Callable[..., Ran], setup: Setup) -> None:
    ran = run("firmware", "move", setup.firmware, "--project", "lab", "--group", "s3")
    assert (ran.code, ran.out) == (0, "Moved Station/board/hello to Lab/s3/hello\n")
    assert run("list", "--project", "Lab", "--json").json["data"]["projects"][0]["groups"] == ["s3"]
    ran = run("firmware", "move", setup.firmware, "--standalone", "--json")
    assert (ran.json["data"]["path"], ran.json["data"]["project"]) == ("hello", None)
    for args in (
        ("--standalone", "--group", "x"),
        ("--project", "Lab", "--standalone"),
        (),
    ):
        ran = run("firmware", "move", setup.firmware, *args, "--json")
        assert (ran.code, ran.json["error"]["code"]) == (2, "usage"), args
    missing = run("firmware", "move", setup.firmware, "--project", "Nowhere", "--json")
    assert (missing.code, missing.json["error"]["code"]) == (2, "not_found")


def test_move_into_a_new_group_checks_its_name(run: Callable[..., Ran], setup: Setup) -> None:
    """A group is a part of PROJECT/GROUP/NAME: a new one follows the name rule, as for
    project add-group; nothing is moved or added when it does not."""
    bad = run("firmware", "move", setup.firmware, "--project", "Lab", "--group", "x/y", "--json")
    assert (bad.code, bad.json["error"]["code"]) == (2, "usage"), bad.out
    projects = run("list", "--json").json["data"]["projects"]
    assert next(p for p in projects if p["name"] == "Lab")["groups"] == []
    assert run("show", setup.firmware, "--json").json["data"]["path"] == ("Station/board/hello")
    ran = run("firmware", "move", setup.firmware, "--project", "Station", "--group", "board")
    assert ran.code == 0, ran.out


def test_move_finds_an_existing_group_ignoring_case(run: Callable[..., Ran], setup: Setup) -> None:
    """Names ignore case on the command line: --group BOARD is the group board, not a new
    one beside it."""
    run("firmware", "move", setup.firmware, "--standalone")
    ran = run("firmware", "move", setup.firmware, "--project", "station", "--group", "BOARD")
    assert (ran.code, ran.out) == (0, "Moved hello to Station/board/hello\n")
    projects = run("list", "--json").json["data"]["projects"]
    assert next(p for p in projects if p["name"] == "Station")["groups"] == ["board"]


def test_a_blank_version_note_is_no_note(run: Callable[..., Ran], setup: Setup) -> None:
    """As in the window: white space around a note is dropped, so a blank one clears it
    (a note keeps a version from the automatic clean-up)."""
    ran = run("build-version", "note", setup.firmware, "1", "  fixed boot  ", "--json")
    assert ran.json["data"]["version"]["note"] == "fixed boot"
    ran = run("build-version", "note", setup.firmware, "1", "   ")
    assert ran.out == "Cleared the note of version #1 of Station/board/hello\n"
    shown = run("versions", setup.firmware, "--json").json["data"]["versions"]
    assert next(v for v in shown if v["seq"] == 1)["note"] == ""


def test_versions(run: Callable[..., Ran], setup: Setup) -> None:
    ran = run("build-version", "rename", "Station/board/hello", "1", "v1.3", "--json")
    assert ran.code == 0, ran.out
    data = ran.json["data"]
    assert (data["firmware"]["id"], data["version"]["seq"]) == (setup.firmware, 1)
    assert (data["version"]["name"], data["version"]["note"]) == ("v1.3", "first")
    assert run("build-version", "note", setup.firmware, "1", "").out == (
        "Cleared the note of version #1 of Station/board/hello\n"
    )
    assert run("build-version", "pin", setup.firmware, "2").out == (
        "Pinned version #2 of Station/board/hello\n"
    )
    ran = run("build-version", "pin", setup.firmware, "2", "--off", "--json")
    assert ran.json["data"]["version"]["pinned"] is False
    missing = run("build-version", "note", setup.firmware, "9", "x", "--json")
    assert (missing.code, missing.json["error"]["code"]) == (2, "not_found")


def test_deleting_a_version(run: Callable[..., Ran], setup: Setup) -> None:
    unconfirmed = run("build-version", "delete", setup.firmware, "1", "--json")
    assert (unconfirmed.code, unconfirmed.json["error"]["code"]) == (2, "usage")
    dry = run("build-version", "delete", setup.firmware, "1", "--dry-run", "--json")
    deleted = dry.json["data"]["deleted"]
    assert [(d["kind"], d["path"]) for d in deleted] == [("version", "Station/board/hello #1")]
    freed = dry.json["data"]["freed_bytes"]
    assert 0 < freed < sum(e["size"] for e in _entries(run, setup, 1))  # only its own app
    ran = run("build-version", "delete", setup.firmware, "1", "--yes")
    assert ran.code == 0 and ran.out.startswith("Deleted version #1 of Station/board/hello (")
    seqs = [v["seq"] for v in run("versions", setup.firmware, "--json").json["data"]["versions"]]
    assert seqs == [2]


def test_deleting_a_firmware(run: Callable[..., Ran], root: AppPaths, setup: Setup) -> None:
    dry = run("firmware", "delete", setup.firmware, "--dry-run", "--json")
    data = dry.json["data"]
    assert (data["versions"], data["dry_run"]) == (2, True)
    assert data["freed_bytes"] > 0
    assert run("list", "--json").json["data"]["firmware"] != []
    ran = run("firmware", "delete", "Station/board/hello", "--yes")
    assert ran.code == 0 and ran.out.startswith(
        "Deleted firmware Station/board/hello with 2 versions ("
    )
    assert run("list", "--json").json["data"]["firmware"] == []
    assert list(root.archive.rglob("*.bin")) == []


@pytest.mark.usefixtures("flashing")
def test_a_firmware_being_flashed_is_not_changed(run: Callable[..., Ran], setup: Setup) -> None:
    for args in (
        ("firmware", "rename", setup.firmware, "x"),
        ("firmware", "tags", setup.firmware, "--set", "a"),
        ("firmware", "move", setup.firmware, "--standalone"),
        ("firmware", "delete", setup.firmware, "--yes"),
        ("build-version", "pin", setup.firmware, "1"),
        ("build-version", "delete", setup.firmware, "1", "--yes"),
        ("project", "delete", "Station", "--with-firmware", "--yes"),
        ("group", "rename", "Station", "board", "main"),
        ("group", "remove", "Station", "board", "--yes"),
    ):
        ran = run(*args, "--json")
        assert (ran.code, ran.json["error"]["code"]) == (1, "firmware_busy"), args
        assert ran.json["error"]["port"] == "COM7"
    dry = run("firmware", "delete", setup.firmware, "--dry-run")  # changes nothing: allowed
    assert dry.code == 0
    listed = run("list", "--json").json["data"]
    assert [f["path"] for f in listed["firmware"]] == ["Station/board/hello"]


def test_a_firmware_of_a_newer_embr_is_not_changed(
    run: Callable[..., Ran], root: AppPaths, setup: Setup
) -> None:
    path = root.firmwares / f"{setup.firmware}.toml"
    doc = tomllib.loads(path.read_text(encoding="utf-8"))
    doc["schema_version"] = FIRMWARE_SCHEMA_VERSION + 1
    path.write_text(tomli_w.dumps(doc), encoding="utf-8")
    before = path.read_bytes()
    for args in (
        ("firmware", "notes", setup.firmware, "x"),
        ("firmware", "delete", setup.firmware, "--yes"),
        ("build-version", "rename", setup.firmware, "1", "x"),
    ):
        ran = run(*args, "--json")
        assert (ran.code, ran.json["error"]["code"]) == (1, "failed"), args
    assert path.read_bytes() == before


def _entries(run: Callable[..., Ran], setup: Setup, seq: int) -> list[dict[str, int]]:
    listed = run("versions", setup.firmware, "--json").json["data"]["versions"]
    return next(v["entries"] for v in listed if v["seq"] == seq)
