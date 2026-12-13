"""embr-cli project and group: the names actually given, the refusals (--yes, a project with
firmware without --with-firmware, a taken group name, a project of a newer Embr), --dry-run
changing nothing, and what deleting a project with firmware takes along and frees."""

import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest
import tomli_w
from cli_testkit import Ran, gui_data, idf_copy

from embr.app import versions as app_versions
from embr.core.project import PROJECT_SCHEMA_VERSION
from embr.core.storage.paths import AppPaths
from embr.core.versions import Origin


@pytest.fixture(autouse=True)
def no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def read_state(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)


def _listed(run: Callable[..., Ran]) -> dict[str, object]:
    return run("list", "--json").json["data"]


def test_new_rename_and_notes(run: Callable[..., Ran]) -> None:
    ran = run("project", "new", "Station", "--notes", "bench", "--json")
    assert ran.code == 0, ran.out
    created = ran.json["data"]
    assert (created["name"], created["notes"], created["groups"]) == ("Station", "bench", [])
    taken = run("project", "new", "Station")  # a taken name gets a suffix
    assert taken.code == 0 and taken.out.startswith("Created project Station (2) (")
    ran = run("project", "rename", "station", "Lab")  # names ignore case
    assert (ran.code, ran.out) == (0, "Renamed project Station to Lab\n")
    ran = run("project", "rename", created["id"], "Station (2)")
    assert ran.out == "Renamed project Lab to Station (2) (2)\n"
    assert run("project", "notes", "Station (2) (2)", "").out == (
        "Cleared the notes of project Station (2) (2)\n"
    )
    bad = run("project", "rename", "Station (2)", "a/b", "--json")
    assert (bad.code, bad.json["error"]["code"]) == (2, "usage")
    missing = run("project", "notes", "Nowhere", "x", "--json")
    assert (missing.code, missing.json["error"]["code"]) == (2, "not_found")
    assert len(missing.json["error"]["candidates"]) == 2


def test_groups(run: Callable[..., Ran], root: AppPaths, tmp_path: Path) -> None:
    with gui_data(root) as gui:
        project = gui.library.create_project("Station")
        gui.library.add_group(project.id, "board")
        gui.library.import_idf(idf_copy(tmp_path / "hello"), project_id=project.id, device="board")
    assert run("group", "add", "Station", "spare").out == "Added group spare to Station\n"
    taken = run("group", "add", "Station", "board", "--json")
    assert (taken.code, taken.json["error"]["code"]) == (2, "usage")
    ran = run("group", "rename", "station", "BOARD", "main", "--json")  # names ignore case
    assert ran.code == 0, ran.out
    assert ran.json["data"]["groups"] == ["main", "spare"]
    paths = [f["path"] for f in _listed(run)["firmware"]]  # type: ignore[index]
    assert paths == ["Station/main/hello_esp32s3"]
    taken = run("group", "rename", "Station", "main", "spare", "--json")
    assert (taken.code, taken.json["error"]["code"]) == (2, "usage")
    missing = run("group", "rename", "Station", "nope", "x", "--json")
    assert (missing.code, missing.json["error"]["code"]) == (2, "not_found")


def test_removing_a_group(run: Callable[..., Ran], root: AppPaths, tmp_path: Path) -> None:
    with gui_data(root) as gui:
        project = gui.library.create_project("Station")
        gui.library.add_group(project.id, "board")
        gui.library.import_idf(idf_copy(tmp_path / "hello"), project_id=project.id, device="board")
    unconfirmed = run("group", "remove", "Station", "board", "--json")
    assert (unconfirmed.code, unconfirmed.json["error"]["code"]) == (2, "usage")
    dry = run("group", "remove", "Station", "board", "--dry-run")
    assert dry.out.splitlines() == [
        "Would remove group board from Station; 1 firmware would become ungrouped",
        "  Station/board/hello_esp32s3",
    ]
    assert _listed(run)["projects"][0]["groups"] == ["board"]  # type: ignore[index]
    ran = run("group", "remove", "Station", "board", "--yes", "--json")
    assert ran.code == 0, ran.out
    data = ran.json["data"]
    assert (data["project"]["groups"], data["dry_run"]) == ([], False)
    assert [f["path"] for f in data["ungrouped"]] == ["Station/board/hello_esp32s3"]
    paths = [f["path"] for f in _listed(run)["firmware"]]  # type: ignore[index]
    assert paths == ["Station/hello_esp32s3"]


def test_deleting_a_project(run: Callable[..., Ran], root: AppPaths, tmp_path: Path) -> None:
    with gui_data(root) as gui:
        empty = gui.library.create_project("Empty")
        project = gui.library.create_project("Station")
        firmware = gui.library.import_idf(idf_copy(tmp_path / "hello"), project_id=project.id)
        version = gui.library.versions.backup(firmware.id, origin=Origin.MANUAL)
        kept = gui.library.import_idf(idf_copy(tmp_path / "other"), name="other")
        size = sum(e.size for e in version.entries)
    assert kept.project_id is None
    ran = run("project", "delete", "Empty", "--yes", "--json")
    assert ran.code == 0, ran.out
    assert ran.json["data"] == {
        "deleted": [{"kind": "project", "id": empty.id, "path": "Empty"}],
        "versions": 0,
        "freed_bytes": 0,
        "dry_run": False,
    }
    refused = run("project", "delete", "Station", "--yes", "--json")
    assert (refused.code, refused.json["error"]["code"]) == (2, "usage")
    assert [f["id"] for f in refused.json["error"]["firmware"]] == [firmware.id]
    dry = run("project", "delete", "Station", "--with-firmware", "--dry-run", "--json")
    data = dry.json["data"]
    assert (data["versions"], data["dry_run"]) == (1, True)
    assert data["freed_bytes"] == size > 0
    assert len(list(root.archive.rglob("*.bin"))) > 0
    ran = run("project", "delete", "Station", "--with-firmware", "--yes")
    assert ran.code == 0, ran.err
    assert ran.out.startswith("Deleted project Station with 1 firmware and 1 version (")
    listed = _listed(run)
    assert listed["projects"] == [] and [f["id"] for f in listed["firmware"]] == [kept.id]  # type: ignore[index]
    with gui_data(root) as gui:
        assert gui.context.versions.for_firmware(firmware.id) == []


def test_deleting_a_project_but_keeping_its_firmware(
    run: Callable[..., Ran], root: AppPaths, tmp_path: Path
) -> None:
    """--keep-firmware, the window's default: the firmware become standalone with their
    versions; a taken standalone name gets a suffix, shown in the result."""
    with gui_data(root) as gui:
        project = gui.library.create_project("Station")
        gui.library.add_group(project.id, "board")
        firmware = gui.library.import_idf(
            idf_copy(tmp_path / "hello"), name="hello", project_id=project.id, device="board"
        )
        gui.library.versions.backup(firmware.id, origin=Origin.MANUAL)
        gui.library.create_firmware("hello")  # standalone, same name
    both = run("project", "delete", "Station", "--with-firmware", "--keep-firmware", "--yes")
    assert both.code == 2
    dry = run("project", "delete", "Station", "--keep-firmware", "--dry-run")
    assert dry.out.splitlines() == [
        "Would delete project Station; 1 firmware would become standalone",
        "  Station/board/hello",
    ]
    ran = run("project", "delete", "Station", "--keep-firmware", "--yes", "--json")
    assert ran.code == 0, ran.out
    data = ran.json["data"]
    assert data["deleted"] == [{"kind": "project", "id": project.id, "path": "Station"}]
    assert [(f["id"], f["path"]) for f in data["standalone"]] == [(firmware.id, "hello (2)")]
    listed = _listed(run)
    assert listed["projects"] == []
    with gui_data(root) as gui:
        assert len(gui.context.versions.for_firmware(firmware.id)) == 1


def test_a_project_of_a_newer_embr_is_not_changed(run: Callable[..., Ran], root: AppPaths) -> None:
    with gui_data(root) as gui:
        project = gui.library.create_project("Future")
    path = root.projects / f"{project.id}.toml"
    doc = tomllib.loads(path.read_text(encoding="utf-8"))
    doc["schema_version"] = PROJECT_SCHEMA_VERSION + 1
    path.write_text(tomli_w.dumps(doc), encoding="utf-8")
    before = path.read_bytes()
    for args in (
        ("project", "rename", "Future", "Past"),
        ("project", "delete", "Future", "--yes"),
        ("group", "add", "Future", "board"),
    ):
        ran = run(*args, "--json")
        assert (ran.code, ran.json["error"]["code"]) == (1, "failed"), args
    assert path.read_bytes() == before
