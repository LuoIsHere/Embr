"""While another Embr process (a command line) flashes a firmware, the window does not delete
it, its versions or its project: the job reads their files. The window learns of such a job
from the port locks, right before the change."""

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

from embr.app import versions as app_versions
from embr.app.operations import JOB_NOTE_SEPARATOR
from embr.core.storage.lock import FileLock
from embr.core.storage.paths import port_lock_path
from embr.core.versions import Origin
from embr.ui import dialogs
from embr.ui.window import EmbrWindow

# pyright: reportPrivateUsage=false

SAMPLE = Path(__file__).parents[1] / "fixtures" / "idf" / "esp32s3_hello"


@pytest.fixture(autouse=True)
def no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def read_state(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Titles of the dialogs shown; every confirmation is answered yes."""
    titles: list[str] = []

    def notice(_parent: object, title: str, _lines: list[str]) -> None:
        titles.append(title)

    def confirm(
        _parent: object, title: str, *_args: object, **_kwargs: object
    ) -> tuple[bool, bool]:
        titles.append(title)
        return True, True

    monkeypatch.setattr(dialogs, "notice", notice)
    monkeypatch.setattr(dialogs, "confirm", confirm)

    def clean_versions(*_args: object, **_kwargs: object) -> list[str]:
        return ["all"]

    monkeypatch.setattr(dialogs, "clean_versions", clean_versions)
    return titles


@pytest.fixture
def tracked(window: EmbrWindow, tmp_path: Path) -> str:
    shutil.copytree(SAMPLE, tmp_path / "hello")
    project = window.library.create_project("Station")
    firmware = window.library.import_idf(tmp_path / "hello" / "build", project_id=project.id)
    window.library.versions.backup(firmware.id, origin=Origin.MANUAL)
    window.select_firmware(firmware.id)
    return firmware.id


@pytest.fixture
def flashing(window: EmbrWindow, tracked: str) -> Iterator[None]:
    """A held port lock naming the firmware stands in for another process's job: a second
    FileLock refuses in this process too."""
    lock = FileLock(port_lock_path(window.context.paths, "COM7"))
    assert lock.acquire()
    lock.write_note(f"{tracked}{JOB_NOTE_SEPARATOR}COM7")
    yield
    lock.release()


def test_nothing_is_deleted_while_a_command_line_flashes_it(
    window: EmbrWindow, tracked: str, flashing: None, asked: list[str]
) -> None:
    library = window.library
    (version,) = window.context.versions.for_firmware(tracked)
    project_id = library.firmware(tracked).project_id
    assert project_id is not None

    window.library_actions.firmware_action("delete")
    window.library_actions.version_action("delete", version.id)
    window.library_actions.clean_versions(tracked)
    window.select_project(project_id)
    window.project_view._delete()

    assert asked == ["Being flashed"] * 4  # refused before asking to confirm
    assert library.firmware(tracked).id == tracked
    assert [v.id for v in window.context.versions.for_firmware(tracked)] == [version.id]
    assert library.project(project_id).id == project_id


def test_without_such_a_job_the_firmware_is_deleted(
    window: EmbrWindow, tracked: str, asked: list[str]
) -> None:
    window.library_actions.firmware_action("delete")
    assert asked == ["Delete firmware"]
    with pytest.raises(KeyError):
        window.library.firmware(tracked)
