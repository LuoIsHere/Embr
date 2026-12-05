# PyInstaller spec: one onedir build with two exes sharing _internal: Embr.exe (GUI subsystem)
# and embr-cli.exe (console); `<either> --worker` runs the worker.
# Build with: uv run pyinstaller Embr.spec --noconfirm
import datetime
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

sys.path.insert(0, "src")
from embr.cli import PROG  # noqa: E402  the command line's executable name

# the build time shown in About (embr.build); a source checkout has no build.txt
build_file = Path("build/embr_build/build.txt")
build_file.parent.mkdir(parents=True, exist_ok=True)
build_file.write_text(
    datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d %H:%M UTC") + "\n", encoding="utf-8"
)

datas = [
    (str(build_file), "embr/resources"),
    ("src/embr/resources/esptool.cfg", "embr/resources"),
    ("src/embr/resources/logo/*.svg", "embr/resources/logo"),
    ("src/embr/resources/icons/*.svg", "embr/resources/icons"),  # style sheet images
    ("src/embr/resources/fonts/*", "embr/resources/fonts"),  # HarmonyOS Sans + license
    ("src/embr/resources/guide/*.webp", "embr/resources/guide"),  # made by scripts/guide/
]
datas += collect_data_files("esptool")  # stub flasher images
datas += collect_data_files("esp_pylib")

# both exes run the worker from their own archive (`--worker`), so both need its imports;
# pyserial imports URL handlers (rfc2217://, socket://) by name at runtime
hiddenimports = (
    collect_submodules("esptool.targets")
    + collect_submodules("serial.urlhandler")
    + ["embr.core.flasher.worker.jobs"]
)
a = Analysis(
    ["src/embr/__main__.py"],
    pathex=["src"],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter"],
)
cli = Analysis(
    ["src/embr/cli/__main__.py"],
    pathex=["src"],
    hiddenimports=hiddenimports,
    excludes=["tkinter", "PySide6", "shiboken6"],  # the command line never loads Qt
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,
    name="Embr",
    console=False,
    icon="src/embr/resources/logo/embr.ico",  # made by scripts/make_icon.py
    upx=False,
)
cli_exe = EXE(
    PYZ(cli.pure),
    cli.scripts,
    exclude_binaries=True,
    name=PROG,
    console=True,
    icon="src/embr/resources/logo/embr.ico",
    upx=False,
)
coll = COLLECT(
    exe, a.binaries, a.datas, cli_exe, cli.binaries, cli.datas, name="Embr", upx=False
)
