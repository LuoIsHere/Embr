"""Check a release package made by package_release.py (release workflow), then run the
worker check on the Embr.exe and the embr-cli.exe extracted from it.

    uv run python scripts/verify_release.py dist/release/embr_<version>_windows_x64.zip

Checks: the name, one top folder of the same name, the required files, build.txt in
"YYYY-MM-DD HH:MM UTC", the full license texts in THIRD_PARTY_NOTICES, the skill files
equal to the repository's (only in skills/embr/, with a Skill version not above this
Embr's), the .sha256 file next to the zip.
"""

import hashlib
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from embr import __version__
from embr.cli import PROG
from embr.cli.skill import SKILL_DIR, SKILL_FILES, SKILL_VERSION

SCRIPTS = Path(__file__).resolve().parent
SKILLS = SCRIPTS.parent.joinpath("src", "embr", "resources", *SKILL_DIR)
"""The skill files the package must carry unchanged."""
SKILL_PATHS = tuple("/".join((*SKILL_DIR, file)) for file in SKILL_FILES)
NAME = f"embr_{__version__}_windows_x64"
REQUIRED = (
    "Embr.exe",
    f"{PROG}.exe",
    "LICENSE",
    "THIRD_PARTY_NOTICES",
    "ESPTOOL.txt",
    "README.md",
    "CHANGELOG.md",
    "TRADEMARKS.md",
    "_internal/embr/resources/build.txt",
    "_internal/embr/resources/esptool.cfg",
    *SKILL_PATHS,
)
BUILD_TIME = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC")
FULL_TEXTS = "Full license texts"


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: verify_release.py <zip>")
        return 2
    archive = Path(sys.argv[1]).resolve()
    problems = check(archive)
    if not problems:
        with tempfile.TemporaryDirectory() as folder:
            with zipfile.ZipFile(archive) as zf:
                zf.extractall(folder)
            for exe_name in ("Embr.exe", f"{PROG}.exe"):
                exe = Path(folder) / NAME / exe_name
                worker = subprocess.run(
                    [sys.executable, str(SCRIPTS / "check_frozen_worker.py"), str(exe)],
                    check=False,
                )
                if worker.returncode != 0:
                    problems.append(f"the worker check failed on the extracted {exe_name}")
    for problem in problems:
        print(f"FAIL: {problem}")
    if problems:
        return 1
    print(f"ok: {archive.name}")
    return 0


def check(archive: Path) -> list[str]:
    """Problems of the zip and its .sha256 file, without extracting it."""
    if archive.name != f"{NAME}.zip":
        return [f"{archive.name} is not {NAME}.zip"]
    if not archive.is_file():
        return [f"{archive} not found"]
    problems: list[str] = []
    with zipfile.ZipFile(archive) as zf:
        names = set(zf.namelist())
        outside = sorted(n for n in names if not n.startswith(f"{NAME}/"))
        if outside:
            problems.append(f"entries outside {NAME}/: {', '.join(outside[:5])}")
        for file in REQUIRED:
            if f"{NAME}/{file}" not in names:
                problems.append(f"{file} missing")
        build = f"{NAME}/_internal/embr/resources/build.txt"
        if build in names:
            text = zf.read(build).decode("utf-8").strip()
            if not BUILD_TIME.fullmatch(text):
                problems.append(f"build.txt holds {text!r}, not YYYY-MM-DD HH:MM UTC")
        notices = f"{NAME}/THIRD_PARTY_NOTICES"
        if notices in names and FULL_TEXTS not in zf.read(notices).decode("utf-8"):
            problems.append(f"THIRD_PARTY_NOTICES has no {FULL_TEXTS!r} section")
        problems += skill_problems(zf, names)
    checksum = Path(f"{archive}.sha256")
    expected = f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n"
    if not checksum.is_file():
        problems.append(f"{checksum.name} missing")
    elif checksum.read_bytes().decode("utf-8") != expected:
        problems.append(f"{checksum.name} does not match the zip")
    return problems


def skill_problems(zf: zipfile.ZipFile, names: set[str]) -> list[str]:
    """The skill files equal SKILLS, the template's Skill version is not above this Embr's,
    and _internal/ holds no copy."""
    problems: list[str] = []
    for file, path in zip(SKILL_FILES, SKILL_PATHS, strict=True):
        member = f"{NAME}/{path}"
        if member in names and zf.read(member) != (SKILLS / file).read_bytes():
            problems.append(f"{path} differs from the repository")
    template = f"{NAME}/{SKILL_PATHS[0]}"
    if template in names:
        found = SKILL_VERSION.findall(zf.read(template).decode("utf-8"))
        if len(found) != 1:
            problems.append(f"{SKILL_PATHS[0]} has {len(found)} Skill version lines, not 1")
        elif _numbers(found[0]) > _numbers(__version__):
            problems.append(f"Skill version {found[0]} is above Embr {__version__}")
    inner = "/".join(SKILL_DIR) + "/"
    copies = sorted(n for n in names if n.startswith(f"{NAME}/_internal/") and inner in n)
    if copies:
        problems.append(f"skill files in _internal/: {', '.join(copies[:5])}")
    return problems


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


if __name__ == "__main__":
    sys.exit(main())
