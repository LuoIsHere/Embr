"""embr-cli: entry, output, exit codes, `version` and `ports`, opening the data."""

import sqlite3
import subprocess
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path

import esptool
import pytest
from cli_testkit import Ran

from embr import __version__, about, cli
from embr.cli import info, session
from embr.cli.output import CliError, display_width, table
from embr.core.serial import ConnectionType, PortInfo
from embr.core.storage.database import DB_SCHEMA_VERSION
from embr.core.storage.documents import DocumentsBusyError
from embr.core.storage.paths import AppPaths

REPO = Path(__file__).parents[2]


def test_version(run: Callable[..., Ran]) -> None:
    ran = run("version")
    assert (ran.code, ran.out, ran.err) == (
        0,
        f"{info.banner()}\n\nesptool {esptool.__version__}\n",
        "",
    )
    expected = {
        "status": "ok",
        "data": {"embr": __version__, "esptool": esptool.__version__},
        "error": None,
    }
    assert run("version", "--json").json == expected
    assert run("--json", "version").json["status"] == "ok"  # before or after the command
    for options in (["-V"], ["--version"]):
        assert run(*options).out == ran.out
        assert run(*options, "--json").json == expected
        assert run("--json", *options).json == expected
    stray = run("-V", "ports", "--json")
    assert (stray.code, stray.json["error"]["code"]) == (2, "usage")


def test_the_banner() -> None:
    """Logo, version, copyright, license, warranty and repository, printable on any
    console: ASCII only, at most 72 columns."""
    text = info.banner()
    assert text.isascii()
    assert max(len(line) for line in text.splitlines()) <= 72
    assert all(line == line.rstrip() for line in text.splitlines())
    for part in (
        f"Embr {__version__} - {about.SUMMARY}",
        about.COPYRIGHT_ASCII,
        about.LICENSE,
        "ABSOLUTELY NO WARRANTY",
        about.REPOSITORY,
    ):
        assert part in text


def test_the_summary_is_the_package_description() -> None:
    with (REPO / "pyproject.toml").open("rb") as file:
        assert tomllib.load(file)["project"]["description"] == about.SUMMARY


@pytest.mark.parametrize("double_clicked", [True, False])
def test_a_double_click_keeps_the_window_open(
    run: Callable[..., Ran], monkeypatch: pytest.MonkeyPatch, double_clicked: bool
) -> None:
    """Opened by a double-click, embr-cli alone waits for Enter after its help, as its
    console window closes with it; in a terminal it returns at once."""
    asked: list[str] = []

    def typed(*_args: object) -> str:
        asked.append("input")
        return ""

    monkeypatch.setattr(cli, "own_console", lambda: double_clicked)
    monkeypatch.setattr("builtins.input", typed)
    ran = run()
    assert ran.code == 0
    assert ran.out.endswith("\nPress Enter to close.") == double_clicked
    assert asked == (["input"] if double_clicked else [])


def test_a_console_shared_or_not_typed_in_is_not_its_own() -> None:
    """Under pytest input is not the keyboard (and a terminal would share the console)."""
    assert cli.own_console() is False


def test_the_banner_only_where_people_look(
    run: Callable[..., Ran], capsys: pytest.CaptureFixture[str]
) -> None:
    """embr-cli alone and embr-cli --help start with the banner; a command's help, a
    command's output and --json never show it."""
    alone = run()
    assert alone.code == 0
    assert alone.out.startswith(info.banner() + "\n\nusage: embr-cli ")
    with pytest.raises(SystemExit) as exited:
        cli.main(["--help"])
    assert exited.value.code == 0
    assert capsys.readouterr().out == alone.out
    with pytest.raises(SystemExit):
        cli.main(["flash", "--help"])
    assert capsys.readouterr().out.startswith("usage: embr-cli flash ")
    assert info.LOGO[1] not in run("ports").out
    assert run("--json").json["error"]["code"] == "usage"  # --json alone: still JSON


def _port(device: str, description: str, **kwargs: object) -> PortInfo:
    defaults: dict[str, object] = {
        "vid": 0x1A86,
        "pid": 0x55D3,
        "serial_number": None,
        "connection": ConnectionType.UART_BRIDGE,
        "otg_chip": None,
    }
    defaults.update(kwargs)
    return PortInfo(device=device, description=description, **defaults)  # type: ignore[arg-type]


def test_ports(run: Callable[..., Ran], monkeypatch: pytest.MonkeyPatch) -> None:
    found = [
        _port("COM7", "USB-SERIAL CH343"),
        _port("COM12", "蓝牙串口", vid=None, pid=None, connection=ConnectionType.UNKNOWN),
    ]
    monkeypatch.setattr(info, "list_ports", lambda: found)
    assert run("ports").out.splitlines() == [
        "PORT   CONNECTION   VID:PID    SERIAL  DESCRIPTION",
        "-----  -----------  ---------  ------  ----------------",
        "COM7   uart_bridge  1a86:55d3  -       USB-SERIAL CH343",
        "COM12  unknown      -          -       蓝牙串口",
    ]
    (first, second) = run("ports", "--json").json["data"]["ports"]
    assert first == {
        "device": "COM7",
        "connection": "uart_bridge",
        "vid": "1a86",
        "pid": "55d3",
        "serial_number": None,
        "description": "USB-SERIAL CH343",
        "otg_chip": None,
    }
    assert (second["vid"], second["connection"]) == (None, "unknown")
    no_ports: list[PortInfo] = []
    monkeypatch.setattr(info, "list_ports", lambda: no_ports)
    assert run("ports").out == "No serial ports.\n"


def test_a_usage_error(run: Callable[..., Ran]) -> None:
    ran = run("bogus")
    assert (ran.code, ran.out) == (2, "")
    assert ran.err.startswith("error: ") and "bogus" in ran.err
    assert run("--json").code == 2  # no command (alone, embr-cli shows its help)
    body = run("bogus", "--json")
    assert body.code == 2
    assert body.json["status"] == "usage" and body.json["error"]["code"] == "usage"


def test_an_unexpected_error_fails_with_its_trace(
    run: Callable[..., Ran], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> list[PortInfo]:
        raise RuntimeError("boom")

    monkeypatch.setattr(info, "list_ports", broken)
    ran = run("ports", "--json")
    assert ran.code == 1
    assert ran.json["error"] == {
        "code": "failed",
        "message": "Internal error: RuntimeError('boom')",
    }
    assert "Traceback" in ran.err


def test_documents_kept_locked_by_another_process_fail_without_a_trace(
    run: Callable[..., Ran], monkeypatch: pytest.MonkeyPatch
) -> None:
    def busy() -> list[PortInfo]:
        raise DocumentsBusyError

    monkeypatch.setattr(info, "list_ports", busy)
    ran = run("ports", "--json")
    assert ran.code == 1
    assert ran.json["error"]["code"] == "failed"
    assert "another Embr process" in ran.json["error"]["message"]
    assert "Traceback" not in ran.err


def test_worker_is_handed_on_before_anything_else(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "run_worker", lambda: 7)
    assert cli.main(["--worker"]) == 7


def test_the_command_line_does_not_load_the_gui() -> None:
    probe = (
        "import sys, embr.cli; embr.cli.build_parser(); "
        "print(sorted(m for m in sys.modules if m.split('.')[0] in ('PySide6', 'shiboken6')))"
    )
    done = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, timeout=120, cwd=REPO
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"


def test_table_lines_up_wide_characters_and_empty_cells() -> None:
    text = table(("A", "NAME", "Z"), [("1", "主板", None), ("22", "x", "z")])
    assert text.splitlines() == [
        "A   NAME  Z",
        "--  ----  -",
        "1   主板  -",
        "22  x     z",
    ]
    assert display_width("主板 v1") == 7


@pytest.mark.parametrize("offset", [-1, 1], ids=["older", "newer"])
def test_data_of_another_version_is_refused_untouched(root: AppPaths, offset: int) -> None:
    root.data.mkdir(parents=True)
    connection = sqlite3.connect(root.database)
    connection.execute(f"PRAGMA user_version = {DB_SCHEMA_VERSION + offset}")
    connection.commit()
    connection.close()
    before = root.database.read_bytes()
    with pytest.raises(CliError) as raised, session.opened(root):
        pass
    error = raised.value
    assert (error.code, error.status) == ("version_mismatch", "failed")
    assert error.extra == {"found": DB_SCHEMA_VERSION + offset, "expected": DB_SCHEMA_VERSION}
    assert ("upgrade" in error.message) is (offset < 0)
    assert root.database.read_bytes() == before
    assert not [p for p in root.temp.iterdir() if p.name.startswith("cli-")]


def test_a_session_opens_the_data_read_only_and_cleans_up(root: AppPaths) -> None:
    with session.opened(root) as context:
        assert context.settings.read_only
        assert [p.name for p in root.temp.iterdir() if p.name.startswith("cli-")]
    assert not [p for p in root.temp.iterdir() if p.name.startswith("cli-")]
    assert not root.settings.exists()  # nothing saved
