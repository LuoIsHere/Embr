"""embr-cli merge: the current build (checked first) or a stored version as one image, an
existing output file only with --force, nothing added to the library."""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from cli_testkit import Ran, app_moved, gui_data, idf_copy

from embr.app import versions as app_versions
from embr.core.storage.paths import AppPaths
from embr.core.versions import Origin


@pytest.fixture(autouse=True)
def no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def read_state(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(app_versions.vcs, "read_state", read_state)


@dataclass(frozen=True)
class Setup:
    firmware: str
    empty: str
    build: Path
    out: Path


@pytest.fixture
def setup(root: AppPaths, tmp_path: Path) -> Setup:
    build = idf_copy(tmp_path / "hello")
    with gui_data(root) as gui:
        firmware = gui.library.import_idf(build, name="hello")
        empty = gui.library.create_firmware("empty")
    out = tmp_path / "out"
    out.mkdir()
    return Setup(firmware.id, empty.id, build, out)


def _count(root: AppPaths) -> int:
    return len(list(root.firmwares.glob("*.toml")))


def test_merges_the_current_build(run: Callable[..., Ran], root: AppPaths, setup: Setup) -> None:
    before = _count(root)
    image = setup.out / "hello.bin"
    ran = run("merge", "hello", "-o", str(image), "--json")
    assert ran.code == 0, ran.out
    data = ran.json["data"]
    written = image.read_bytes()
    assert data == {
        "output": image.resolve().as_posix(),
        "size": len(written),
        "sha256": hashlib.sha256(written).hexdigest(),
        "version": None,
        "git_commit": None,
        "chip": "esp32s3",
        "offset": 0,
        "padded": False,
        "command": data["command"],
    }
    assert data["command"].startswith("esptool --chip esp32s3 merge")
    assert written[:1] == b"\xe9"  # the bootloader's image header at 0x0
    assert _count(root) == before  # nothing added to the library

    text = run("merge", "hello", "-o", str(setup.out / "again.bin"))
    size = (setup.out / "again.bin").stat().st_size
    assert (
        text.out
        == f"Merged hello into {(setup.out / 'again.bin').resolve().as_posix()} ({size:,} bytes)\n"
    )


def test_an_existing_file_needs_force(
    run: Callable[..., Ran], root: AppPaths, setup: Setup
) -> None:
    image = setup.out / "hello.bin"
    image.write_bytes(b"keep")
    ran = run("merge", "hello", "-o", str(image), "--json")
    assert ran.code == 2
    assert ran.json["error"]["code"] == "exists"
    assert image.read_bytes() == b"keep"
    assert run("merge", "hello", "-o", str(image), "--force").code == 0
    assert image.read_bytes() != b"keep"
    folder = run("merge", "hello", "-o", str(setup.out), "--json")
    assert folder.code == 2


def test_offset_and_padding(run: Callable[..., Ran], root: AppPaths, setup: Setup) -> None:
    plain = run("merge", "hello", "-o", str(setup.out / "a.bin"), "--json").json["data"]
    padded = run("merge", "hello", "-o", str(setup.out / "b.bin"), "--pad", "--json")
    assert padded.code == 0, padded.out
    flash = run("show", "hello", "--json").json["data"]["flash"]["size"]
    megabytes = int(flash.removesuffix("MB"))
    assert padded.json["data"]["size"] == megabytes * 1024 * 1024 > plain["size"]
    assert padded.json["data"]["padded"] is True
    late = run("merge", "hello", "-o", str(setup.out / "c.bin"), "--offset", "0x10000", "--json")
    assert late.code == 1  # the bootloader at 0x0 is below the start offset
    assert run("merge", "hello", "-o", str(setup.out / "d.bin"), "--offset", "x").code == 2


def test_a_stored_version(run: Callable[..., Ran], root: AppPaths, setup: Setup) -> None:
    with gui_data(root) as gui:
        version = gui.library.versions.backup(setup.firmware, origin=Origin.MANUAL)
    image = setup.out / "v.bin"
    ran = run("merge", "hello", "--version", str(version.seq), "-o", str(image))
    assert ran.code == 0, ran.err
    assert ran.out.startswith(f"Merged hello #{version.seq} into ")
    missing = run("merge", "hello", "--version", "99", "-o", str(setup.out / "x.bin"), "--json")
    assert (missing.code, missing.json["error"]["code"]) == (2, "not_found")


def test_a_build_that_needs_confirming_is_refused(
    run: Callable[..., Ran], root: AppPaths, setup: Setup
) -> None:
    app_moved(setup.build, 0x20000)
    ran = run("merge", "hello", "-o", str(setup.out / "x.bin"), "--json")
    assert (ran.code, ran.json["error"]["code"]) == (3, "needs_confirmation")
    assert not (setup.out / "x.bin").exists()


def test_nothing_to_merge_fails(run: Callable[..., Ran], root: AppPaths, setup: Setup) -> None:
    ran = run("merge", "empty", "-o", str(setup.out / "x.bin"), "--json")
    assert ran.code == 1
    assert "no enabled entries" in ran.json["error"]["message"]
