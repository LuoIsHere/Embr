"""core/storage: data layout, file locks, ids, embr.sqlite, TOML documents and
settings.ini."""

import hashlib
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path
from typing import Any

import pytest
import tomli_w
from embr_testkit import FIXTURES, REPO

from embr.core.history import History, Operation, RecordEntry
from embr.core.storage import database
from embr.core.storage.atomic import write_whole
from embr.core.storage.database import (
    DB_SCHEMA_VERSION,
    NewerSchemaError,
    SchemaMismatchError,
    open_database,
    schema_version,
)
from embr.core.storage.documents import Document, damage_reason, load_document, save_document
from embr.core.storage.ids import is_id, new_id, unique_name
from embr.core.storage.lock import FileLock, is_locked, read_note
from embr.core.storage.paths import (
    DIR_LOCK,
    AppPaths,
    clear_temp,
    cli_temp,
    is_writable,
    port_lock_path,
    prepare,
)
from embr.core.storage.settings import ReadOnlySettingsError, Settings

CROCKFORD_ULID = re.compile(r"[0-9A-HJKMNP-TV-Z]{26}")


def _backup_files(backup_root: Path) -> list[Path]:
    return [p for p in backup_root.rglob("*") if p.is_file()] if backup_root.exists() else []


# --- paths -------------------------------------------------------------------------------


def test_is_writable_creates_missing_folder(tmp_path: Path) -> None:
    assert is_writable(tmp_path)
    root = tmp_path / "portable"
    assert is_writable(root)
    assert root.is_dir()


def test_prepare_creates_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # prepare() redirects tempfile; restore it (and the variables it may read) afterwards
    monkeypatch.setattr(tempfile, "tempdir", tempfile.tempdir)
    for var in ("TMP", "TEMP", "TMPDIR"):
        if var in os.environ:
            monkeypatch.setenv(var, os.environ[var])
        else:
            monkeypatch.delenv(var, raising=False)
    paths = AppPaths(tmp_path)
    prepare(paths)
    for folder in (paths.projects, paths.firmwares, paths.archive, paths.backup):
        assert folder.is_dir()
    assert paths.logs.is_dir()
    assert paths.temp.is_dir()
    assert Path(tempfile.gettempdir()).resolve() == paths.temp.resolve()


def test_clear_temp_keeps_lock_data_and_logs(tmp_path: Path) -> None:
    paths = AppPaths(tmp_path)
    for folder in (paths.data, paths.logs, paths.temp / "nested"):
        folder.mkdir(parents=True)
    paths.lock_file.write_bytes(b"")
    (paths.temp / "leftover.bin").write_bytes(b"x")
    (paths.temp / "nested" / "deep.txt").write_text("x")
    (paths.data / "keep.toml").write_text("a = 1")
    (paths.logs / "keep.log").write_text("log")

    clear_temp(paths)

    assert sorted(paths.temp.iterdir()) == [paths.lock_file]
    assert (paths.data / "keep.toml").read_text() == "a = 1"
    assert (paths.logs / "keep.log").read_text() == "log"


def test_clear_temp_keeps_what_another_process_has_locked(tmp_path: Path) -> None:
    paths = AppPaths(tmp_path)
    running, ended, plain = (paths.temp / n for n in ("cli-100", "cli-200", "nested"))
    for folder in (running, ended, plain):
        folder.mkdir(parents=True)
    (running / "job.json").write_text("{}")
    (ended / DIR_LOCK).write_bytes(b"")
    (ended / "job.json").write_text("{}")
    (plain / "deep.txt").write_text("x")
    busy, free = port_lock_path(paths, "COM7"), port_lock_path(paths, "COM250")
    free.parent.mkdir(parents=True)
    free.write_bytes(b"")
    # FileLock refuses a second holder in the same process too, so these stand in for
    # a running command line and a job on COM7
    with FileLock(running / DIR_LOCK) as held_dir, FileLock(busy) as held_port:
        assert held_dir and held_port
        clear_temp(paths)
        assert sorted(running.iterdir()) == [running / DIR_LOCK, running / "job.json"]
        assert sorted(paths.ports.iterdir()) == [busy]
        assert not ended.exists()
        assert not plain.exists()
    # released: the next start clears them
    clear_temp(paths)
    assert not running.exists()
    assert list(paths.ports.iterdir()) == []


def test_a_lock_note(tmp_path: Path) -> None:
    path = tmp_path / "port-com7.lock"
    assert read_note(path) == ""
    first = FileLock(path)
    assert first.acquire()
    first.write_note("01JDFXRMWARE00000000000000\tCOM7")
    first.write_note("short")  # replaced, not overwritten in place
    # read while held: another FileLock stands in for another process
    assert is_locked(path) and read_note(path) == "short"
    first.release()
    assert read_note(path) == "short"


def test_is_locked(tmp_path: Path) -> None:
    path = tmp_path / "port-com7.lock"
    assert not is_locked(path)
    assert not path.exists()  # trying a missing file does not create it
    path.write_bytes(b"")
    assert not is_locked(path)
    with FileLock(path):
        assert is_locked(path)
    assert not is_locked(path)


# --- lock --------------------------------------------------------------------------------

_LOCK_PROBE = (
    "import sys; from pathlib import Path; from embr.core.storage.lock import FileLock; "
    "print(FileLock(Path(sys.argv[1])).acquire())"
)


def _other_process_acquires(path: Path) -> bool:
    """Try the lock from a separate process (locks are per process); a hang fails the test."""
    proc = subprocess.run(
        [sys.executable, "-c", _LOCK_PROBE, str(path)],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=REPO,
        check=True,
    )
    return proc.stdout.strip() == "True"


def test_file_lock_is_exclusive_until_released(tmp_path: Path) -> None:
    path = tmp_path / "embr.lock"
    lock = FileLock(path)
    assert lock.acquire()
    try:
        assert lock.held
        assert not _other_process_acquires(path)
        # a second copy of Embr in another folder uses another file
        assert _other_process_acquires(tmp_path / "other.lock")
    finally:
        lock.release()
    assert not lock.held
    lock.release()  # safe to call twice
    assert _other_process_acquires(path)


def test_file_lock_excludes_a_second_holder_in_the_same_process(tmp_path: Path) -> None:
    path = tmp_path / "ports" / "port-com7.lock"
    first, second = FileLock(path), FileLock(path)
    with first as taken:
        assert taken
        assert first.acquire()  # the holder asking again keeps it
        started = time.monotonic()
        assert not second.acquire()
        assert time.monotonic() - started < 1  # refused at once, no waiting
        assert not second.held
    assert second.acquire()
    second.release()


def test_port_lock_path(tmp_path: Path) -> None:
    paths = AppPaths(tmp_path)
    assert paths.ports == tmp_path / "temp" / "ports"
    assert port_lock_path(paths, "COM7") == paths.ports / "port-com7.lock"
    assert port_lock_path(paths, "com7") == port_lock_path(paths, "COM7")
    assert port_lock_path(paths, "COM250").name == "port-com250.lock"
    name = port_lock_path(paths, "rfc2217://Host:4000").name
    assert name == "port-rfc2217___host_4000.lock"


# --- ids ---------------------------------------------------------------------------------


def test_new_id_format_and_order() -> None:
    ids = [new_id() for _ in range(200)]
    assert all(CROCKFORD_ULID.fullmatch(i) for i in ids)
    assert all(is_id(i) for i in ids)
    assert ids == sorted(ids)
    assert len(set(ids)) == len(ids)
    assert not is_id("")
    assert not is_id("not-a-ulid")
    assert not is_id("U" * 26)


def test_unique_name_suffixes() -> None:
    assert unique_name("App", []) == "App"
    assert unique_name("App", ["App"]) == "App (2)"
    assert unique_name("App", ["App", "App (2)", "App (4)"]) == "App (3)"
    assert unique_name("app", ["App"]) == "app"


# --- database ----------------------------------------------------------------------------


def _make_db(path: Path, version: int) -> bytes:
    connection = sqlite3.connect(path)
    connection.execute(f"PRAGMA user_version = {version}")
    connection.commit()
    connection.close()
    return path.read_bytes()


def test_open_database_creates_current_schema(tmp_path: Path) -> None:
    connection = open_database(tmp_path / "embr.sqlite", tmp_path / "backup")
    try:
        assert schema_version(connection) == DB_SCHEMA_VERSION
        rows = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        tables = {str(row[0]) for row in rows}
    finally:
        connection.close()
    assert {
        "flash_records",
        "record_entries",
        "archive_files",
        "archive_names",
        "versions",
        "version_entries",
        "version_counters",
    } <= tables
    assert _backup_files(tmp_path / "backup") == []


def test_open_database_waits_for_another_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The GUI and the command line share embr.sqlite; a write waits for the other
    process's transaction instead of failing at once."""
    timeouts: list[object] = []
    connect = sqlite3.connect

    def spy(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        if "uri" not in kwargs:  # the read-only probe of an existing file is not the one
            timeouts.append(kwargs.get("timeout"))
        return connect(*args, **kwargs)

    monkeypatch.setattr(database.sqlite3, "connect", spy)
    open_database(tmp_path / "embr.sqlite", tmp_path / "backup").close()
    assert timeouts == [5]


def test_open_database_migrates_old_file_with_backup(tmp_path: Path) -> None:
    path = tmp_path / "embr.sqlite"
    original = _make_db(path, 0)
    connection = open_database(path, tmp_path / "backup")
    try:
        assert schema_version(connection) == DB_SCHEMA_VERSION
    finally:
        connection.close()
    backups = _backup_files(tmp_path / "backup")
    assert [b.read_bytes() for b in backups] == [original]


def test_open_database_in_a_folder_named_with_uri_characters(tmp_path: Path) -> None:
    """Embr keeps its data next to Embr.exe, wherever the user put it."""
    folder = tmp_path / "C# tools 100%"
    for _ in range(2):  # the second start probes the existing file read-only
        connection = open_database(folder / "embr.sqlite", folder / "backup")
        try:
            assert schema_version(connection) == DB_SCHEMA_VERSION
        finally:
            connection.close()
    assert sorted(p.name for p in tmp_path.iterdir()) == [folder.name]  # no stray "C"


def test_a_migration_step_stopped_half_way_keeps_the_old_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "embr.sqlite"
    _make_db(path, 0)
    connection = open_database(path, tmp_path / "backup")  # to the current version
    connection.close()
    connection = sqlite3.connect(path)
    connection.execute(f"PRAGMA user_version = {DB_SCHEMA_VERSION - 1}")
    connection.commit()
    connection.close()
    broken = {DB_SCHEMA_VERSION - 1: "CREATE TABLE half_done (x); NOT SQL;"}
    monkeypatch.setattr(database, "_MIGRATIONS", broken)
    with pytest.raises(sqlite3.Error):
        open_database(path, tmp_path / "backup")

    connection = sqlite3.connect(path)
    try:
        assert schema_version(connection) == DB_SCHEMA_VERSION - 1
        tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_master")}
    finally:
        connection.close()
    assert "half_done" not in tables


def test_open_database_refuses_newer_schema(tmp_path: Path) -> None:
    path = tmp_path / "embr.sqlite"
    original = _make_db(path, DB_SCHEMA_VERSION + 1)
    with pytest.raises(NewerSchemaError):
        open_database(path, tmp_path / "backup")
    assert path.read_bytes() == original


V1_DB = FIXTURES / "db" / "embr_v1.sqlite"


def _v1_source() -> dict[str, Any]:
    return tomllib.loads((FIXTURES / "db" / "SOURCE.toml").read_text(encoding="utf-8"))


def _copy_v1(tmp_path: Path) -> tuple[Path, bytes]:
    source = _v1_source()
    original = V1_DB.read_bytes()
    assert hashlib.sha256(original).hexdigest() == source["file"]["sha256"]  # still the v1 file
    path = tmp_path / "embr.sqlite"
    shutil.copyfile(V1_DB, path)
    return path, original


def test_v1_database_migrates_with_backup(tmp_path: Path) -> None:
    assert DB_SCHEMA_VERSION == 3
    path, original = _copy_v1(tmp_path)
    connection = open_database(path, tmp_path / "backup")
    try:
        assert schema_version(connection) == 3
        rows = connection.execute(
            "SELECT id, operation, origin, version_id FROM flash_records"
        ).fetchall()
    finally:
        connection.close()
    assert rows == [(_v1_source()["record"]["id"], "flash", "gui", None)]
    backups = _backup_files(tmp_path / "backup")
    assert [b.read_bytes() for b in backups] == [original]


def test_v1_record_reads_back_after_migration(tmp_path: Path) -> None:
    path, _ = _copy_v1(tmp_path)
    expected = _v1_source()
    connection = open_database(path, tmp_path / "backup")
    try:
        record = History(connection).get(expected["record"]["id"])
    finally:
        connection.close()
    assert record.operation is Operation.FLASH
    for field, value in expected["record"].items():
        assert getattr(record, field) == value, field
    assert record.refuse_reason is None
    assert record.entries == (RecordEntry(**expected["entry"]),)
    assert record.origin == "gui"
    assert record.version_id is None


def _make_v2(path: Path, monkeypatch: pytest.MonkeyPatch) -> bytes:
    """A version 2 database as v0.1.0 and v0.1.1 leave it, holding one record."""
    with monkeypatch.context() as patch:
        patch.setattr(database, "DB_SCHEMA_VERSION", 2)
        connection = open_database(path, path.parent / "unused-backup")
    try:
        with connection:
            connection.execute(
                "INSERT INTO flash_records (id, timestamp, result, operation)"
                " VALUES ('R1', '2026-11-01T10:00:00', 'ok', 'erase')"
            )
    finally:
        connection.close()
    return path.read_bytes()


def test_v2_database_migrates_with_backup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "embr.sqlite"
    original = _make_v2(path, monkeypatch)
    connection = open_database(path, tmp_path / "backup")
    try:
        assert schema_version(connection) == DB_SCHEMA_VERSION
        rows = connection.execute(
            "SELECT id, operation, origin, version_id FROM flash_records"
        ).fetchall()
        tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_master")}
    finally:
        connection.close()
    assert rows == [("R1", "erase", "gui", None)]
    assert {
        "versions",
        "version_entries",
        "version_counters",
        "flash_records_version",
        "firmware_selections",
    } <= tables
    assert [b.read_bytes() for b in _backup_files(tmp_path / "backup")] == [original]


def test_version_tables_keep_their_rules(tmp_path: Path) -> None:
    connection = open_database(tmp_path / "embr.sqlite", tmp_path / "backup")
    try:
        with connection:
            connection.execute(
                "INSERT INTO versions (id, firmware_id, seq, name, created_at, origin, digest,"
                " params) VALUES ('V1', 'F1', 1, 'v1', '2026-11-25T10:00:00', 'manual', 'd',"
                " '{}')"
            )
            connection.execute(
                "INSERT INTO version_entries (version_id, position, name, kind, address,"
                " sha256, size, enabled) VALUES ('V1', 0, 'app.bin', 'app', 65536, 'a', 1, 1)"
            )
        with pytest.raises(sqlite3.IntegrityError), connection:  # seq is unique per firmware
            connection.execute(
                "INSERT INTO versions (id, firmware_id, seq, name, created_at, origin, digest,"
                " params) VALUES ('V2', 'F1', 1, 'v2', '2026-11-25T10:00:00', 'manual', 'd',"
                " '{}')"
            )
        with pytest.raises(sqlite3.IntegrityError), connection:  # one entry per position
            connection.execute(
                "INSERT INTO version_entries (version_id, position, name, kind, sha256, size,"
                " enabled) VALUES ('V1', 0, 'other.bin', 'app', 'b', 1, 1)"
            )
        with connection:  # entries go with their version
            connection.execute("DELETE FROM versions WHERE id = 'V1'")
        left = connection.execute("SELECT COUNT(*) FROM version_entries").fetchone()[0]
    finally:
        connection.close()
    assert left == 0


# --- documents ---------------------------------------------------------------------------

SAMPLE: Document = {"name": "Demo", "tags": ["a", "b"], "nested": {"value": 3, "on": True}}


def _without_version(data: Document) -> Document:
    return {k: v for k, v in data.items() if k != "schema_version"}


def test_document_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "doc.toml"
    save_document(path, SAMPLE, current=2)
    assert tomllib.loads(path.read_text(encoding="utf-8"))["schema_version"] == 2
    assert list(tmp_path.iterdir()) == [path]  # no temporary file left behind
    loaded = load_document(path, current=2, migrations={}, backup_root=tmp_path / "backup")
    assert _without_version(loaded.data) == SAMPLE
    assert not loaded.read_only
    assert loaded.migrated_from is None


def test_a_failed_write_leaves_the_old_file_and_no_partial_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Documents, settings, the archive and saved images all write through write_whole()."""
    path = tmp_path / "folder" / "doc.toml"
    write_whole(path, b"old")
    assert list(path.parent.iterdir()) == [path]

    def refused(src: object, dst: object) -> None:
        raise PermissionError("in use")

    monkeypatch.setattr(os, "replace", refused)
    with pytest.raises(PermissionError):
        write_whole(path, b"new")
    assert path.read_bytes() == b"old"
    assert list(path.parent.iterdir()) == [path]


def test_document_migrates_step_by_step_with_backup(tmp_path: Path) -> None:
    path = tmp_path / "doc.toml"
    path.write_text(tomli_w.dumps({"schema_version": 1, "old": "x"}), encoding="utf-8")
    original = path.read_bytes()

    def v1_to_v2(doc: Document) -> Document:
        return {k: v for k, v in doc.items() if k != "old"} | {"mid": doc["old"]}

    def v2_to_v3(doc: Document) -> Document:
        return doc | {"added": True}

    backup = tmp_path / "backup"
    loaded = load_document(
        path, current=3, migrations={1: v1_to_v2, 2: v2_to_v3}, backup_root=backup
    )
    assert _without_version(loaded.data) == {"mid": "x", "added": True}
    assert loaded.migrated_from == 1
    assert not loaded.read_only
    assert [b.read_bytes() for b in _backup_files(backup)] == [original]
    on_disk = tomllib.loads(path.read_text(encoding="utf-8"))
    assert on_disk["schema_version"] == 3
    assert on_disk["mid"] == "x"


def test_newer_document_is_read_only_and_untouched(tmp_path: Path) -> None:
    path = tmp_path / "doc.toml"
    path.write_text(tomli_w.dumps({"schema_version": 9, "future": 1}), encoding="utf-8")
    original = path.read_bytes()
    loaded = load_document(path, current=1, migrations={}, backup_root=tmp_path / "backup")
    assert loaded.read_only
    assert loaded.data["future"] == 1
    assert path.read_bytes() == original


@pytest.mark.parametrize("version", [0, 1], ids=["below 1", "no migration"])
def test_a_document_that_cannot_be_migrated_is_not_backed_up(tmp_path: Path, version: int) -> None:
    path = tmp_path / "doc.toml"
    path.write_text(tomli_w.dumps({"schema_version": version}), encoding="utf-8")
    original = path.read_bytes()
    backup = tmp_path / "backup"
    for _ in range(2):  # read again on the next refresh: still no backup
        with pytest.raises(ValueError, match="schema_version") as raised:
            load_document(path, current=2, migrations={}, backup_root=backup)
        assert damage_reason(raised.value) == "empty, or not an Embr project or firmware file"
    assert not backup.exists()
    assert path.read_bytes() == original


# --- settings ----------------------------------------------------------------------------


def test_settings_round_trip_keeps_case_and_percent(tmp_path: Path) -> None:
    path = tmp_path / "settings.ini"
    settings = Settings(path, tmp_path / "backup")
    settings.set("window", "SideBarWidth", "240")
    settings.set("window", "geometry", "AdnQyw%3D%25 100%")
    settings.set("baud", "10c4:ea60", "921600")
    assert not path.exists()  # only save() writes
    settings.save()

    reloaded = Settings(path, tmp_path / "backup")
    assert reloaded.keys("window") == ["SideBarWidth", "geometry"]
    assert reloaded.get("window", "SideBarWidth") == "240"
    assert reloaded.get("window", "geometry") == "AdnQyw%3D%25 100%"
    assert reloaded.get("baud", "10c4:ea60") == "921600"
    assert reloaded.get("window", "missing") is None
    assert reloaded.get("missing", "SideBarWidth") is None


def test_settings_missing_file_is_empty(tmp_path: Path) -> None:
    settings = Settings(tmp_path / "settings.ini", tmp_path / "backup")
    assert settings.keys("window") == []
    assert settings.get("window", "SideBarWidth") is None
    assert list(tmp_path.iterdir()) == []


def test_invalid_settings_file_is_backed_up_and_replaced(tmp_path: Path) -> None:
    path = tmp_path / "settings.ini"
    path.write_bytes(b"not an ini [")
    backup = tmp_path / "backup"
    settings = Settings(path, backup)
    assert settings.keys("window") == []
    backups = _backup_files(backup)
    assert [b.read_bytes() for b in backups] == [b"not an ini ["]
    assert backups[0].parent.parent == backup  # backup_root/<timestamp>/

    settings.set("window", "SideBarWidth", "240")
    settings.save()
    assert Settings(path, backup).get("window", "SideBarWidth") == "240"


def test_removing_last_key_drops_section(tmp_path: Path) -> None:
    path = tmp_path / "settings.ini"
    settings = Settings(path, tmp_path / "backup")
    settings.set("window", "SideBarWidth", "240")
    settings.set("window", "LogHeight", "180")
    settings.set("baud", "10c4:ea60", "921600")
    settings.remove("window", "SideBarWidth")
    settings.remove("window", "absent")  # no error
    assert settings.keys("window") == ["LogHeight"]
    settings.remove("window", "LogHeight")
    settings.save()

    assert "[window]" not in path.read_text(encoding="utf-8")
    reloaded = Settings(path, tmp_path / "backup")
    assert reloaded.keys("window") == []
    assert reloaded.keys("baud") == ["10c4:ea60"]


# --- the command line beside the GUI -----------------------------------------------------


@pytest.mark.parametrize("offset", [-1, 1], ids=["older", "newer"])
def test_open_database_without_migrating_refuses_another_version(
    tmp_path: Path, offset: int
) -> None:
    path, backup = tmp_path / "embr.sqlite", tmp_path / "backup"
    original = _make_db(path, DB_SCHEMA_VERSION + offset)
    stamp = path.stat().st_mtime_ns
    with pytest.raises(SchemaMismatchError) as raised:
        open_database(path, backup, migrate=False)
    assert (raised.value.found, raised.value.expected) == (
        DB_SCHEMA_VERSION + offset,
        DB_SCHEMA_VERSION,
    )
    assert path.read_bytes() == original
    assert path.stat().st_mtime_ns == stamp
    assert _backup_files(backup) == []


def test_open_database_without_migrating_opens_the_current_or_a_new_file(tmp_path: Path) -> None:
    path = tmp_path / "embr.sqlite"
    open_database(path, tmp_path / "backup", migrate=False).close()  # created from nothing
    connection = open_database(path, tmp_path / "backup", migrate=False)
    try:
        assert schema_version(connection) == DB_SCHEMA_VERSION
    finally:
        connection.close()


def test_read_only_settings_never_write(tmp_path: Path) -> None:
    path, backup = tmp_path / "settings.ini", tmp_path / "backup"
    path.write_text("not [valid", encoding="utf-8")
    settings = Settings(path, backup, read_only=True)
    assert settings.keys("window") == []  # read as empty, as usual
    assert _backup_files(backup) == []  # but not backed up: nothing is written
    settings.set("window", "width", "800")
    with pytest.raises(ReadOnlySettingsError):
        settings.save()
    assert path.read_text(encoding="utf-8") == "not [valid"


def test_cli_temp_is_kept_by_clear_temp_while_in_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tempfile, "tempdir", "before")
    monkeypatch.setenv("TMP", "tmp-before")
    monkeypatch.delenv("TEMP", raising=False)
    paths = AppPaths(tmp_path)
    with cli_temp(paths) as folder:
        assert folder == paths.temp / f"cli-{os.getpid()}"
        assert (tempfile.tempdir, os.environ["TMP"], os.environ["TEMP"]) == (str(folder),) * 3
        handle, job = tempfile.mkstemp(suffix=".json")  # as runner.start() makes job files
        os.close(handle)
        assert Path(job).parent == folder
        clear_temp(paths)  # a GUI starting now
        assert Path(job).is_file()
    assert not folder.exists()
    assert (tempfile.tempdir, os.environ["TMP"]) == ("before", "tmp-before")
    assert "TEMP" not in os.environ
