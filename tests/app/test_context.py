"""app/context: opening the portable data folder."""

import datetime
import sqlite3

import pytest

from embr.app.context import open_context
from embr.core.logs import log_file_name
from embr.core.storage.paths import AppPaths
from embr.core.storage.settings import ReadOnlySettingsError, Settings


def test_fresh_context_has_working_stores_and_close_saves_settings(paths: AppPaths) -> None:
    context = open_context(paths)
    project = context.projects.create("demo")
    firmware = context.firmware.create("fw", project_id=project.id)
    assert [f.id for f in context.firmware.in_scope(project.id)] == [firmware.id]
    assert context.history.query() == []

    context.settings.set("window", "sidebar_width", "240")
    context.close()

    assert Settings(paths.settings, paths.backup).get("window", "sidebar_width") == "240"


def test_close_closes_the_database_when_saving_settings_fails(
    paths: AppPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    context = open_context(paths)

    def fail() -> None:
        raise OSError("disk full")

    monkeypatch.setattr(context.settings, "save", fail)
    with pytest.raises(OSError, match="disk full"):
        context.close()
    with pytest.raises(sqlite3.ProgrammingError):  # closed
        context.database.execute("SELECT 1")


def test_a_command_line_context_never_writes_settings(paths: AppPaths) -> None:
    gui = open_context(paths)
    gui.settings.set("window", "sidebar_width", "240")
    gui.close()
    before = paths.settings.read_bytes()

    cli = open_context(paths, cli=True)
    assert cli.settings.get("window", "sidebar_width") == "240"  # read as usual
    cli.settings.set("window", "sidebar_width", "300")
    with pytest.raises(ReadOnlySettingsError):
        cli.settings.save()
    segment = cli.logs.open_segment("01TEST", "identify", port="COM7")
    segment.close()
    cli.close()  # does not save

    assert paths.settings.read_bytes() == before
    assert segment.file_name.endswith(".cli.log")
    assert segment.file_name == log_file_name(datetime.date.today(), "cli")
