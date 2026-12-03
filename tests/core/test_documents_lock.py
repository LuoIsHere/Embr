"""The documents lock (temp/documents.lock): writes of two Embr processes to the same
project and firmware files take turns, and update() changes the latest document. Two
DocumentsLock objects on one file stand for two processes: each has its own handle, and
Windows locks are per handle."""

import threading
import time
from pathlib import Path

import pytest

from embr.core.firmware.model import Firmware
from embr.core.firmware.store import FirmwareStore
from embr.core.storage.documents import DocumentsBusyError, DocumentsLock
from embr.core.storage.lock import FileLock
from embr.core.storage.paths import AppPaths, clear_temp


def _store(tmp_path: Path, lock: DocumentsLock) -> FirmwareStore:
    return FirmwareStore(tmp_path / "firmwares", tmp_path / "backup", lock)


def test_a_waiting_acquire_gets_the_lock_once_it_is_released(tmp_path: Path) -> None:
    path = tmp_path / "x.lock"
    holder = FileLock(path)
    assert holder.acquire()
    threading.Timer(0.2, holder.release).start()
    waiter = FileLock(path)
    started = time.monotonic()
    assert not waiter.acquire()  # no waiting by default
    assert waiter.acquire(timeout=5)
    assert time.monotonic() - started >= 0.15
    waiter.release()


def test_writing_is_re_entrant_and_released_at_the_outermost_end(tmp_path: Path) -> None:
    path = tmp_path / "documents.lock"
    lock = DocumentsLock(path, timeout=0.1)
    other = DocumentsLock(path, timeout=0.1)
    with lock.writing(), lock.writing():
        pass
    with lock.writing():
        with lock.writing():
            pass
        with pytest.raises(DocumentsBusyError), other.writing():  # still held here
            pass
    with other.writing():  # released
        pass


def test_a_write_gives_up_after_the_timeout(tmp_path: Path) -> None:
    path = tmp_path / "documents.lock"
    holder, waiter = DocumentsLock(path), DocumentsLock(path, timeout=0.3)
    with holder.writing():
        started = time.monotonic()
        with pytest.raises(DocumentsBusyError, match="another Embr process"), waiter.writing():
            pass
        assert time.monotonic() - started >= 0.25
    assert isinstance(DocumentsBusyError(), OSError)  # callers that catch OSError report it


def test_update_waits_and_builds_on_the_other_write(tmp_path: Path) -> None:
    path = tmp_path / "documents.lock"
    first, second = _store(tmp_path, DocumentsLock(path)), _store(tmp_path, DocumentsLock(path))
    firmware_id = first.create("fw").id
    inside = threading.Event()

    def slow(firmware: Firmware) -> None:
        inside.set()
        time.sleep(0.3)
        firmware.notes += "first;"

    thread = threading.Thread(target=first.update, args=(firmware_id, slow))
    thread.start()
    assert inside.wait(5)
    second.update(firmware_id, lambda fw: setattr(fw, "notes", fw.notes + "second;"))
    thread.join(5)
    assert second.get(firmware_id).notes == "first;second;"


def test_update_returns_what_the_change_returned_and_saves(tmp_path: Path) -> None:
    store = _store(tmp_path, DocumentsLock(tmp_path / "documents.lock"))
    firmware_id = store.create("fw").id

    def rename(firmware: Firmware) -> str:
        firmware.name = "new"
        return "done"

    assert store.update(firmware_id, rename) == "done"
    assert store.get(firmware_id).name == "new"
    with pytest.raises(KeyError):
        store.update("missing", rename)


def test_a_failed_change_saves_nothing_and_releases_the_lock(tmp_path: Path) -> None:
    path = tmp_path / "documents.lock"
    store = _store(tmp_path, DocumentsLock(path))
    firmware_id = store.create("fw").id

    def broken(firmware: Firmware) -> None:
        firmware.name = "half done"
        raise ValueError("no")

    with pytest.raises(ValueError):
        store.update(firmware_id, broken)
    assert store.get(firmware_id).name == "fw"
    with DocumentsLock(path, timeout=0.1).writing():
        pass


def test_clear_temp_keeps_the_documents_lock(tmp_path: Path) -> None:
    paths = AppPaths(tmp_path / "Embr")
    paths.temp.mkdir(parents=True)
    paths.documents_lock.write_bytes(b"")
    (paths.temp / "leftover.tmp").write_bytes(b"x")
    clear_temp(paths)
    assert paths.documents_lock.is_file()
    assert not (paths.temp / "leftover.tmp").exists()
