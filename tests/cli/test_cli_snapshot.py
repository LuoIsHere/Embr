"""embr-cli snapshot: a version of the current build (origin "cli"), nothing new for the same
content, refusals; and two command lines backing up the same firmware at once."""

import os
import time
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest
import tomli_w
from cli_testkit import Ran, app_moved, gui_data, idf_copy, rebuilt

from embr.app import versions as app_versions
from embr.app.context import open_context
from embr.app.operations import JOB_NOTE_SEPARATOR
from embr.app.tracking import SETTLE_SECONDS, Tracker
from embr.app.versions import BuildVersions, Prepared
from embr.cli import select
from embr.core.firmware.model import FIRMWARE_SCHEMA_VERSION
from embr.core.storage.lock import FileLock
from embr.core.storage.paths import AppPaths, port_lock_path
from embr.core.versions import Origin


@pytest.fixture(autouse=True)
def no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def read_state(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)


@pytest.fixture
def build(tmp_path: Path) -> Path:
    return idf_copy(tmp_path / "hello")


@pytest.fixture
def hello(root: AppPaths, build: Path) -> str:
    with gui_data(root) as gui:
        return gui.library.import_idf(build, name="hello").id


def test_a_version_of_the_current_build(
    run: Callable[..., Ran], root: AppPaths, build: Path, hello: str
) -> None:
    toml = (root.firmwares / f"{hello}.toml").read_bytes()
    ran = run("snapshot", "hello", "--note", "after build 12")
    assert (ran.code, ran.out) == (0, "Backed up hello as #1 1\n")  # named after PROJECT_VER
    again = run("snapshot", "hello", "--json")
    assert again.code == 0
    data = again.json["data"]
    assert data["created"] is False
    assert (data["version"]["seq"], data["version"]["note"]) == (1, "after build 12")
    assert run("snapshot", "hello").out == "Unchanged: the current build matches #1 1\n"

    rebuilt(build)
    second = run("snapshot", "--build-dir", str(build), "--pin", "--json").json["data"]
    assert second["created"] is True
    version = second["version"]
    assert (version["seq"], version["origin"], version["pinned"]) == (2, "CLI", True)
    assert version["changes"] == "hello_esp32s3.bin"
    assert (root.firmwares / f"{hello}.toml").read_bytes() == toml  # followed in memory only


def test_a_build_that_needs_confirming_is_refused(
    run: Callable[..., Ran], root: AppPaths, build: Path, hello: str
) -> None:
    app_moved(build, 0x20000)
    ran = run("snapshot", "hello", "--json")
    assert (ran.code, ran.json["status"], ran.json["error"]["code"]) == (
        3,
        "refused",
        "needs_confirmation",
    )
    with gui_data(root) as gui:
        assert gui.context.versions.for_firmware(hello) == []


def test_a_fixed_firmware_has_no_versions(run: Callable[..., Ran], root: AppPaths) -> None:
    with gui_data(root) as gui:
        gui.library.create_firmware("loose")
    ran = run("snapshot", "loose", "--json")
    assert (ran.code, ran.json["error"]["code"]) == (2, "usage")


def test_unchanged_content_takes_the_note_only_when_its_version_has_none(
    run: Callable[..., Ran], root: AppPaths, hello: str
) -> None:
    """--pin pins the version holding the build; --note fills an empty note and never
    replaces one (written in the window, for example)."""
    assert run("snapshot", "hello", "--json").json["data"]["version"]["note"] == ""
    data = run("snapshot", "hello", "--note", "  after build 12 ", "--json").json["data"]
    assert data["created"] is False
    assert data["version"]["note"] == "after build 12"
    data = run("snapshot", "hello", "--note", "other", "--pin", "--json").json["data"]
    assert (data["version"]["note"], data["version"]["pinned"]) == ("after build 12", True)
    with gui_data(root) as gui:
        assert [v.note for v in gui.context.versions.for_firmware(hello)] == ["after build 12"]


def test_a_firmware_being_flashed_or_read_only_is_not_backed_up(
    run: Callable[..., Ran], root: AppPaths, hello: str
) -> None:
    """The same preconditions as Back up this build in the window."""
    lock = FileLock(port_lock_path(root, "COM7"))  # another process flashing hello
    assert lock.acquire()
    try:
        lock.write_note(f"{hello}{JOB_NOTE_SEPARATOR}COM7")
        busy = run("snapshot", "hello", "--json")
        assert (busy.code, busy.json["error"]["code"]) == (1, "firmware_busy")
    finally:
        lock.release()
    toml = root.firmwares / f"{hello}.toml"
    doc = tomllib.loads(toml.read_text(encoding="utf-8"))
    doc["schema_version"] = FIRMWARE_SCHEMA_VERSION + 1
    toml.write_text(tomli_w.dumps(doc), encoding="utf-8")
    newer = run("snapshot", "hello", "--json")
    assert (newer.code, newer.json["error"]["code"]) == (1, "failed")
    with gui_data(root) as gui:
        assert gui.context.versions.for_firmware(hello) == []


def test_two_command_lines_at_once_make_one_version_of_one_build(
    root: AppPaths, build: Path, hello: str
) -> None:
    """Both see no version yet and both copy; the write transaction compares again, so
    the second gets the version the first wrote instead of a copy of it."""
    first, second = open_context(root, cli=True), open_context(root, cli=True)
    try:
        backups = [BuildVersions(c, Tracker(c, persist=False)) for c in (first, second)]
        prepared: list[Prepared] = []
        for backup in backups:
            ready = backup.prepare(hello)
            assert isinstance(ready, Prepared)  # no version yet, for either of them
            prepared.append(ready)
        copied = [b.copy(p) for b, p in zip(backups, prepared, strict=True)]
        made = [
            b.commit(p, c, origin=Origin.CLI)
            for b, p, c in zip(backups, prepared, copied, strict=True)
        ]
    finally:
        first.close()
        second.close()
    assert [v.seq for v in made] == [1, 1] and made[0].id == made[1].id
    with gui_data(root) as gui:
        assert [v.seq for v in gui.context.versions.for_firmware(hello)] == [1]


def _just_built(build: Path, seconds_ago: float) -> None:
    """The app image written `seconds_ago`: a build that may still be writing."""
    app = build / "hello_esp32s3.bin"
    data = bytearray(app.read_bytes())
    data[-1] ^= 0xFF
    app.write_bytes(bytes(data))
    stamp = time.time() - seconds_ago
    os.utime(app, (stamp, stamp))


def test_a_build_still_being_written_is_waited_for(
    run: Callable[..., Ran], build: Path, hello: str
) -> None:
    """A post-build hook runs right after the build: snapshot waits until it settles."""
    _just_built(build, seconds_ago=SETTLE_SECONDS - 1)
    started = time.monotonic()
    ran = run("snapshot", "hello", "--json")
    assert ran.code == 0, ran.err
    assert ran.json["data"]["created"] is True
    assert time.monotonic() - started >= 0.5  # it did wait


def test_a_build_that_does_not_settle_is_refused(
    run: Callable[..., Ran], build: Path, hello: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(select, "SETTLE_WAIT_S", 0.0)
    _just_built(build, seconds_ago=0)
    ran = run("snapshot", "hello", "--json")
    assert (ran.code, ran.json["error"]["code"]) == (3, "not_flashable")
    assert ran.json["error"]["state"] == "building"


def test_a_new_version_runs_the_automatic_clean_up(
    run: Callable[..., Ran], root: AppPaths, build: Path, hello: str
) -> None:
    root.settings.write_text("[versions]\nkeep_auto = 1\n", encoding="utf-8")
    assert run("snapshot", "hello", "--json").json["data"]["pruned"] == []
    rebuilt(build)
    data = run("snapshot", "hello", "--json").json["data"]
    assert (data["version"]["seq"], data["pruned"]) == (2, [1])
    assert run("snapshot", "hello", "--json").json["data"]["pruned"] == []  # unchanged
    assert run("snapshot", "hello").out.startswith("Unchanged: the current build matches #2 ")
