"""embr-cli entry: the entries with their IDs, an entry named by ID or file name, the address
(auto restoring the detected one), enabled and note kept for a tracking firmware across
builds as overrides, and the refusals."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from cli_testkit import Ran, gui_data, idf_copy, rebuilt

from embr.app import versions as app_versions
from embr.app.operations import JOB_NOTE_SEPARATOR
from embr.core.storage.lock import FileLock
from embr.core.storage.paths import AppPaths, port_lock_path

APP = "hello_esp32s3.bin"


@pytest.fixture(autouse=True)
def no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def read_state(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)


@dataclass(frozen=True)
class Setup:
    firmware: str
    build: Path


@pytest.fixture
def setup(root: AppPaths, tmp_path: Path) -> Setup:
    build = idf_copy(tmp_path / "hello")
    with gui_data(root) as gui:
        firmware = gui.library.import_idf(build, name="hello")
    return Setup(firmware.id, build)


def _entries(run: Callable[..., Ran], setup: Setup) -> dict[str, dict[str, Any]]:
    ran = run("entry", "list", setup.firmware, "--json")
    assert ran.code == 0, ran.out
    return {e["name"]: e for e in ran.json["data"]["entries"]}


def test_list(run: Callable[..., Ran], setup: Setup) -> None:
    entries = _entries(run, setup)
    app = entries[APP]
    assert (app["address"], app["address_source"], app["enabled"]) == (0x10000, "auto", True)
    lines = run("entry", "list", "hello").out.splitlines()
    assert lines[0].split() == [
        "ID",
        "ADDRESS",
        "SOURCE",
        "KIND",
        "NAME",
        "SIZE",
        "ENABLED",
        "NOTE",
    ]
    assert any(line.startswith(app["id"]) and "0x10000" in line for line in lines[2:])


def test_address(run: Callable[..., Ran], setup: Setup) -> None:
    app_id = _entries(run, setup)[APP]["id"]
    ran = run("entry", "address", "hello", app_id, "0x20000")
    assert (ran.code, ran.out) == (0, f"Set the address of {APP} in hello to 0x20000 (manual)\n")
    rebuilt(setup.build)  # a new build keeps the override
    assert _entries(run, setup)[APP]["address"] == 0x20000
    ran = run("entry", "address", "hello", APP.upper(), "auto", "--json")  # by file name
    assert ran.json["data"]["entry"]["address_source"] == "auto"
    assert _entries(run, setup)[APP]["address"] == 0x10000
    bad = run("entry", "address", "hello", APP, "0xZZ", "--json")
    assert (bad.code, bad.json["error"]["code"]) == (2, "usage")


def test_enabled_and_note(run: Callable[..., Ran], setup: Setup) -> None:
    assert run("entry", "disable", "hello", APP).out == f"Disabled {APP} in hello\n"
    assert run("entry", "note", "hello", APP, "from CI").out == f"Set the note of {APP} in hello\n"
    app = _entries(run, setup)[APP]
    assert (app["enabled"], app["note"]) == (False, "from CI")
    shown = {e["name"]: e for e in run("show", "hello", "--json").json["data"]["entries"]}
    assert (shown[APP]["enabled"], shown[APP]["note"]) == (False, "from CI")
    run("entry", "enable", "hello", APP)
    ran = run("entry", "note", "hello", APP, "", "--json")
    assert (ran.json["data"]["entry"]["enabled"], ran.json["data"]["entry"]["note"]) == (True, "")


def test_refusals(run: Callable[..., Ran], root: AppPaths, setup: Setup) -> None:
    missing = run("entry", "note", "hello", "nope.bin", "x", "--json")
    assert (missing.code, missing.json["error"]["code"]) == (2, "not_found")
    assert APP in {c["name"] for c in missing.json["error"]["candidates"]}
    lock = FileLock(port_lock_path(root, "COM7"))  # another process flashing hello
    assert lock.acquire()
    try:
        lock.write_note(f"{setup.firmware}{JOB_NOTE_SEPARATOR}COM7")
        busy = run("entry", "disable", "hello", APP, "--json")
        assert (busy.code, busy.json["error"]["code"]) == (1, "firmware_busy")
        assert run("entry", "list", "hello").code == 0  # reading is fine
    finally:
        lock.release()
    assert _entries(run, setup)[APP]["enabled"] is True
