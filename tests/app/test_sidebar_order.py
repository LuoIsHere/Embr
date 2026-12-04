"""The sidebar order of projects and groups: projects by name until
the first drag, then as dragged (settings.ini [ui] project_order) with new projects after
them; groups in the project's own order."""

import tomllib
from pathlib import Path

import pytest
import tomli_w

from embr.app.context import AppContext, open_context
from embr.app.library import PROJECT_ORDER_KEY, UI_SECTION, Library
from embr.app.sorting import SORT_KEY, SortMode, SortTimes
from embr.core.firmware.store import ReadOnlyError
from embr.core.project import PROJECT_SCHEMA_VERSION
from embr.core.storage.paths import AppPaths


def _names(library: Library) -> list[str]:
    return [p.name for p in library.tree().projects]


def _groups(library: Library, name: str) -> list[str]:
    project = next(p for p in library.tree().projects if p.name == name)
    return [g.name for g in project.groups]


def _projects(library: Library, *names: str) -> dict[str, str]:
    return {name: library.create_project(name).id for name in names}


def test_projects_are_by_name_until_dragged(context: AppContext) -> None:
    library = Library(context)
    _projects(library, "Charlie", "Alpha", "Bravo")
    assert library.project_order() == []
    assert _names(library) == ["Alpha", "Bravo", "Charlie"]


def test_the_dragged_order_is_kept_across_a_restart(paths: AppPaths, context: AppContext) -> None:
    library = Library(context)
    ids = _projects(library, "Alpha", "Bravo", "Charlie")
    library.set_project_order([ids["Charlie"], ids["Alpha"], ids["Bravo"]])
    assert _names(library) == ["Charlie", "Alpha", "Bravo"]

    reopened = open_context(paths)
    try:
        assert _names(Library(reopened)) == ["Charlie", "Alpha", "Bravo"]
    finally:
        reopened.close()


def test_new_projects_come_after_the_dragged_ones(context: AppContext) -> None:
    library = Library(context)
    ids = _projects(library, "Bravo", "Delta")
    library.set_project_order([ids["Delta"], ids["Bravo"]])
    _projects(library, "Charlie", "Alpha")
    assert _names(library) == ["Delta", "Bravo", "Alpha", "Charlie"]


def test_rename_and_delete_keep_the_order(context: AppContext) -> None:
    library = Library(context)
    ids = _projects(library, "Alpha", "Bravo", "Charlie")
    library.set_project_order([ids["Charlie"], ids["Bravo"], ids["Alpha"]])
    library.rename_project(ids["Bravo"], "Zulu")
    library.delete_project(ids["Charlie"])
    assert _names(library) == ["Zulu", "Alpha"]


@pytest.mark.parametrize("text", ["", "garbage", ",,,", "  ,x,", "ÄÖÜ;;;\t"])
def test_a_damaged_order_falls_back_to_names(context: AppContext, text: str) -> None:
    library = Library(context)
    _projects(library, "Charlie", "Alpha", "Bravo")
    context.settings.set(UI_SECTION, PROJECT_ORDER_KEY, text)
    assert _names(library) == ["Alpha", "Bravo", "Charlie"]


def test_unknown_and_repeated_ids_are_skipped(context: AppContext) -> None:
    library = Library(context)
    ids = _projects(library, "Alpha", "Bravo", "Charlie")
    order = ["GONE", ids["Bravo"], ids["Bravo"], "x", ids["Alpha"]]
    context.settings.set(UI_SECTION, PROJECT_ORDER_KEY, ",".join(order))
    assert _names(library) == ["Bravo", "Alpha", "Charlie"]


def test_the_search_keeps_the_order(context: AppContext) -> None:
    library = Library(context)
    ids = _projects(library, "Alpha one", "Bravo", "Charlie one")
    library.set_project_order([ids["Charlie one"], ids["Bravo"], ids["Alpha one"]])
    assert [p.name for p in library.tree("one").projects] == ["Charlie one", "Alpha one"]


def test_reordered_groups_show_in_the_tree(context: AppContext) -> None:
    library = Library(context)
    project = library.create_project("Station")
    for name in ("Main", "Display", "Radio"):
        library.add_group(project.id, name)
    library.create_firmware("loose", project.id)  # the Ungrouped bucket, always last
    library.reorder_groups(project.id, ["Radio", "Main", "Display"])
    assert _groups(library, "Station") == ["Radio", "Main", "Display", ""]


def test_a_newer_project_is_marked_read_only(context: AppContext, tmp_path: Path) -> None:
    library = Library(context)
    project = library.create_project("Future")
    library.add_group(project.id, "A")
    library.add_group(project.id, "B")
    file = context.paths.projects / f"{project.id}.toml"
    doc = tomllib.loads(file.read_text(encoding="utf-8"))
    doc["schema_version"] = PROJECT_SCHEMA_VERSION + 1
    file.write_text(tomli_w.dumps(doc), encoding="utf-8")

    [row] = library.tree().projects
    assert row.read_only
    with pytest.raises(ReadOnlyError):
        library.reorder_groups(project.id, ["B", "A"])
    library.set_project_order([project.id])  # its place in the sidebar is not in its file
    assert library.project_order() == [project.id]


def _firmware(library: Library, project_id: str | None = None, device: str = "") -> list[str]:
    tree = library.tree()
    if project_id is None:
        return [f.name for f in tree.standalone]
    project = next(p for p in tree.projects if p.id == project_id)
    return [f.name for g in project.groups if g.name == device for f in g.firmware]


def test_names_compare_numbers_by_value_and_ignore_case(context: AppContext) -> None:
    library = Library(context)
    for name in ("fw 10", "FW 2", "fw 1", "alpha"):
        library.create_firmware(name)
    _projects(library, "station 10", "Station 9")

    assert _firmware(library) == ["alpha", "fw 1", "FW 2", "fw 10"]
    assert _names(library) == ["Station 9", "station 10"]


def test_firmware_keep_the_dragged_order_within_their_group(context: AppContext) -> None:
    library = Library(context)
    project = library.create_project("P").id
    library.add_group(project, "Board")
    a, _, c = (library.create_firmware(n, project, "Board").id for n in ("a", "b", "c"))
    loose = [library.create_firmware(n).id for n in ("x", "y")]

    library.set_firmware_order([c, "gone", loose[1], a])

    assert library.firmware_order() == [c, "gone", loose[1], a]
    assert _firmware(library, project, "Board") == ["c", "a", "b"]  # unlisted b by name after
    assert _firmware(library) == ["y", "x"]
    assert _firmware(library, project, "Board") == [
        f.name for f in library.tree(sort=SortMode.MANUAL).projects[0].groups[0].firmware
    ]
    assert [f.name for f in library.tree(sort=SortMode.NAME).standalone] == ["x", "y"]


def test_the_sort_mode_is_kept_and_unknown_values_are_manual(context: AppContext) -> None:
    library = Library(context)
    assert library.sort_mode() is SortMode.MANUAL
    library.set_sort_mode(SortMode.FLASHED)
    assert context.settings.get(UI_SECTION, SORT_KEY) == "flashed"
    assert library.sort_mode() is SortMode.FLASHED
    context.settings.set(UI_SECTION, SORT_KEY, "sideways")
    assert library.sort_mode() is SortMode.MANUAL


def test_a_time_order_is_newest_first_with_timeless_last(context: AppContext) -> None:
    library = Library(context)
    old, new = _projects(library, "Old", "New").values()
    library.add_group(old, "G1")
    library.add_group(old, "G2")
    one = library.create_firmware("one", old, "G1").id
    two = library.create_firmware("two", old, "G2").id
    three = library.create_firmware("three", new).id
    library.create_firmware("never")
    library.create_firmware("also never")
    times = SortTimes(
        used={one: "2026-11-01T10:00:00", two: "2026-11-03T10:00:00", three: "2026-11-02T10:00:00"}
    )

    tree = library.tree(sort=SortMode.USED, times=times)

    assert [p.name for p in tree.projects] == ["Old", "New"]  # Old has the newest firmware
    assert [g.name for g in tree.projects[0].groups] == ["G2", "G1"]
    assert [f.name for f in tree.standalone] == ["also never", "never"]  # no time: by name


def test_ungrouped_stays_last_in_its_project(context: AppContext) -> None:
    library = Library(context)
    project = library.create_project("P").id
    library.add_group(project, "B")
    library.add_group(project, "A")
    library.create_firmware("loose", project)
    library.create_firmware("in b", project, "B")

    for mode in SortMode:
        groups = [g.name for g in library.tree(sort=mode).projects[0].groups]
        assert groups[-1] == "", mode
    assert [g.name for g in library.tree(sort=SortMode.NAME).projects[0].groups] == ["A", "B", ""]


def test_a_new_empty_project_is_not_last_by_added_time(context: AppContext) -> None:
    library = Library(context)
    older = library.create_project("Older").id
    library.create_firmware("fw", older)
    for firmware in context.firmware.all():
        firmware.created_at = "2026-01-01T00:00:00"
        context.firmware.save(firmware)
    for project in context.projects.all():
        project.created_at = "2026-01-01T00:00:00"
        context.projects.save(project)
    library.create_project("Zulu")  # no firmware, but created later

    assert [p.name for p in library.tree(sort=SortMode.ADDED).projects] == ["Zulu", "Older"]
