"""settings.ini: preferences, remembered baud rates, window sizes.

Plain configparser INI; no QSettings, no registry. Qt types are converted to text by the
UI adapters before they reach this module.
"""

import configparser
import io
import shutil
from pathlib import Path

from embr.core.storage.atomic import write_whole
from embr.core.storage.documents import backup_folder


class ReadOnlySettingsError(RuntimeError):
    """save() on settings opened read-only."""


class Settings:
    """settings.ini held in memory. Keys keep their case, values are stored as written (no
    interpolation, so "%" is safe). Changes reach the disk only on save()."""

    def __init__(self, path: Path, backup_root: Path, *, read_only: bool = False) -> None:
        """Read `path` if it exists; a missing file means no settings. A file that is not
        valid INI is copied to backup_root/<timestamp>/ and Embr starts with no settings
        (the next save() replaces it). read_only (the command line, while the GUI may hold
        and later save the whole file): nothing is ever written, not even that backup, and
        save() raises ReadOnlySettingsError so an unintended save shows up at once."""
        self.path = path
        self.read_only = read_only
        self._parser = _new_parser()
        if not path.is_file():
            return
        try:
            self._parser.read_string(path.read_text(encoding="utf-8"), source=str(path))
        except (configparser.Error, UnicodeDecodeError):
            if not read_only:
                shutil.copy2(path, backup_folder(backup_root) / path.name)
            self._parser = _new_parser()

    def get(self, section: str, key: str) -> str | None:
        """The stored value, or None when the section or key is absent."""
        return self._parser.get(section, key, fallback=None)

    def set(self, section: str, key: str, value: str) -> None:
        """Store a value, creating the section if needed."""
        if not self._parser.has_section(section):
            self._parser.add_section(section)
        self._parser.set(section, key, value)

    def remove(self, section: str, key: str) -> None:
        """Delete a key; no error if it is absent. A section left empty is dropped."""
        if not self._parser.has_section(section):
            return
        self._parser.remove_option(section, key)
        if not self._parser.options(section):
            self._parser.remove_section(section)

    def keys(self, section: str) -> list[str]:
        """Keys of a section in file order; empty if the section is absent."""
        return self._parser.options(section) if self._parser.has_section(section) else []

    def save(self) -> None:
        """Write the file atomically (temporary file in the same folder, then replace).
        ReadOnlySettingsError when opened read_only."""
        if self.read_only:
            raise ReadOnlySettingsError(f"{self.path} is open read-only")
        text = io.StringIO()
        self._parser.write(text)
        write_whole(self.path, text.getvalue().encode("utf-8"))


def read_value(path: Path, section: str, key: str) -> str | None:
    """One value of a settings.ini, read as Settings reads it but without opening it as
    Settings: nothing is written or backed up (for the messages shown before the data is
    open). None when the file, section or key is missing or the file is not valid INI."""
    parser = _new_parser()
    try:
        parser.read_string(path.read_text(encoding="utf-8"), source=str(path))
    except (OSError, UnicodeDecodeError, configparser.Error):
        return None
    return parser.get(section, key, fallback=None)


def _new_parser() -> configparser.RawConfigParser:
    # "=" only: keys such as "10c4:ea60" (baud per VID:PID) contain the default ":" delimiter
    parser = configparser.RawConfigParser(interpolation=None, delimiters=("=",))
    parser.optionxform = str  # pyright: ignore[reportAttributeAccessIssue]  # keep key case
    return parser
