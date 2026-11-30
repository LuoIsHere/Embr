"""`--worker`: the flashing job process, started by the GUI (Embr.exe) and by the command
line (embr-cli.exe) alike. runner.worker_command() starts `<this executable> --worker` when
frozen, so both entry points hand that argument to run_worker() before parsing anything.
Only the standard library is imported at the top: a worker must not load the GUI."""

import io
import os
import sys
from importlib.resources import files


def esptool_config_path() -> str:
    """Bundled esptool.cfg, so user-level esptool configs cannot change behaviour."""
    return str(files("embr.resources").joinpath("esptool.cfg"))


def run_worker() -> int:
    """Run one job read from stdin, events to stdout (core.flasher.worker)."""
    # esptool.loader reads esptool.cfg once, when it is first imported, and the worker
    # package imports esptool; so the bundled config must be set before that import
    os.environ["ESPTOOL_CFGFILE"] = esptool_config_path()
    from embr.core.flasher.worker import run

    # pipes default to block buffering and the ANSI code page; events need neither
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", line_buffering=True)
    return run(sys.stdin, sys.stdout)
