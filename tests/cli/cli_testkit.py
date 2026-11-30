"""Helpers for the command line tests."""

import json
import os
import shutil
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from embr.app.context import AppContext, open_context
from embr.app.library import Library
from embr.app.tracking import Tracker
from embr.app.versions import BuildVersions
from embr.core.storage.paths import AppPaths, prepare


@dataclass(frozen=True)
class Ran:
    code: int
    out: str
    err: str

    @property
    def json(self) -> dict[str, Any]:
        return json.loads(self.out)


SAMPLE = Path(__file__).parents[1] / "fixtures/idf/esp32s3_hello"
"""An ESP-IDF build of an ESP32-S3 hello world (build/ inside)."""


def idf_copy(folder: Path) -> Path:
    """A copy of SAMPLE in `folder` (modification times kept, so nothing looks like a build
    in progress). Returns its build folder."""
    shutil.copytree(SAMPLE, folder)
    return folder / "build"


def write_newer(path: Path, data: bytes) -> None:
    """Write `data` one second after the previous modification time (long ago)."""
    old = path.stat().st_mtime_ns
    path.write_bytes(data)
    os.utime(path, ns=(old + 10**9, old + 10**9))


def rebuilt(build: Path) -> None:
    """A new app image: only its content changed (the build is followed automatically)."""
    app = build / "hello_esp32s3.bin"
    data = bytearray(app.read_bytes())
    data[-1] ^= 0xFF
    write_newer(app, bytes(data))


def app_moved(build: Path, address: int) -> None:
    """The app at another address: a change that needs confirming."""
    path = build / "flasher_args.json"
    args = cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))
    files = cast(dict[str, str], args["flash_files"])
    key = next(k for k, v in files.items() if v == args["app"]["file"])
    files[hex(address)] = files.pop(key)
    args["app"]["offset"] = hex(address)
    write_newer(path, json.dumps(args, indent=4).encode())


@dataclass(frozen=True)
class Gui:
    context: AppContext
    library: Library


@contextmanager
def gui_data(paths: AppPaths) -> Generator[Gui]:
    """The data folder opened as the GUI opens it, to set up what a test needs."""
    prepare(paths)
    context = open_context(paths)
    try:
        tracker = Tracker(context)
        yield Gui(context, Library(context, tracker, BuildVersions(context, tracker)))
    finally:
        context.close()
