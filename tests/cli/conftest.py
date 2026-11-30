"""Fixtures for the command line tests: an Embr folder under tmp_path that embr-cli takes as
its own, and a way to run a command and read what it printed."""

import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from cli_testkit import Ran

from embr import cli
from embr.core.storage import paths as storage_paths
from embr.core.storage.paths import AppPaths


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[AppPaths]:
    """The Embr folder of the command line under test (default_root() points at it)."""
    folder = tmp_path / "Embr"
    monkeypatch.setattr(storage_paths, "default_root", lambda: folder)
    saved = tempfile.tempdir
    yield AppPaths(folder)
    tempfile.tempdir = saved


@pytest.fixture
def run(root: AppPaths, capsys: pytest.CaptureFixture[str]) -> Callable[..., Ran]:
    def run_command(*args: str) -> Ran:
        code = cli.main(list(args))
        captured = capsys.readouterr()
        return Ran(code, captured.out, captured.err)

    return run_command
