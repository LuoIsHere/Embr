"""`version` and `ports`: nothing in the data folder is opened."""

import argparse

from embr import __version__
from embr.about import COPYRIGHT_ASCII, LICENSE, REPOSITORY, SUMMARY
from embr.cli.output import AddCommand, Output, table
from embr.core.serial import list_ports

LOGO = (
    r"   (",
    r"    )\     _____           _",
    r"   (( )   | ____|_ __ ___ | |__  _ __",
    r"  ( ) ))  |  _| | '_ ` _ \| '_ \| '__|",
    r"   \__/   | |___| | | | | | |_) | |",
    r"          |_____|_| |_| |_|_.__/|_|",
)


def banner() -> str:
    """What `version`, `--help` and embr-cli alone print first: the logo, the version,
    copyright, license and repository. ASCII only, for any console code page."""
    return "\n".join(
        (
            *LOGO,
            "",
            f"Embr {__version__} - {SUMMARY}",
            f"{COPYRIGHT_ASCII}. Licensed under {LICENSE}.",
            "This program comes with ABSOLUTELY NO WARRANTY.",
            REPOSITORY,
        )
    )


def add(command: AddCommand) -> None:
    command("version", "the versions of Embr and of its esptool").set_defaults(run=run_version)
    command("ports", "the serial ports").set_defaults(run=run_ports)


def run_version(_options: argparse.Namespace, out: Output) -> int:
    import esptool

    data = {"embr": __version__, "esptool": esptool.__version__}
    return out.result(data, f"{banner()}\n\nesptool {data['esptool']}")


def _hex(value: int | None) -> str | None:
    return f"{value:04x}" if value is not None else None


def run_ports(_options: argparse.Namespace, out: Output) -> int:
    ports = list_ports()
    data = {
        "ports": [
            {
                "device": p.device,
                "connection": p.connection.value,
                "vid": _hex(p.vid),
                "pid": _hex(p.pid),
                "serial_number": p.serial_number,
                "description": p.description,
                "otg_chip": p.otg_chip,
            }
            for p in ports
        ]
    }
    if not ports:
        return out.result(data, "No serial ports.")
    rows = [
        (
            p.device,
            p.connection.value,
            f"{_hex(p.vid)}:{_hex(p.pid)}" if p.vid is not None and p.pid is not None else None,
            p.serial_number,
            p.description,
        )
        for p in ports
    ]
    text = table(("PORT", "CONNECTION", "VID:PID", "SERIAL", "DESCRIPTION"), rows)
    return out.result(data, text)
