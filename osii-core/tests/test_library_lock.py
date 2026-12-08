from pathlib import Path
import subprocess
import sys

import pytest

from osii.library_lock import LibraryLock


def test_missing_library_is_not_created_by_ownership_check(tmp_path):
    root = tmp_path / "missing-library"
    with pytest.raises(RuntimeError, match="unavailable"):
        LibraryLock(root).acquire()
    assert not root.exists()


def test_another_launcher_cannot_own_the_same_library(tmp_path):
    command = [sys.executable, "-c", "from pathlib import Path; from osii.library_lock import LibraryLock; "
               "lock=LibraryLock(Path(__import__('sys').argv[1])).acquire()", str(tmp_path)]
    with LibraryLock(tmp_path):
        result = subprocess.run(command, capture_output=True, text=True)
        assert result.returncode != 0
        assert "already open" in result.stderr
    assert subprocess.run(command, capture_output=True).returncode == 0


def test_crashed_owner_releases_the_os_lock(tmp_path):
    code = ("from pathlib import Path; import os,sys; from osii.library_lock import LibraryLock; "
            "lock=LibraryLock(Path(sys.argv[1])).acquire(); os._exit(17)")
    assert subprocess.run([sys.executable, "-c", code, str(tmp_path)]).returncode == 17
    with LibraryLock(tmp_path):
        with pytest.raises(RuntimeError, match="already open"):
            LibraryLock(tmp_path).acquire()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows byte-range locks")
@pytest.mark.parametrize("lock_kind", ["processing", "product"])
def test_writer_waits_when_another_handle_owns_the_lock(tmp_path, monkeypatch, lock_kind):
    from concurrent.futures import ThreadPoolExecutor
    import msvcrt
    from threading import Event

    from osii.domain.artifacts.products import _lock as product_lock
    from osii.domain.storage.sidecar_commits import _lock as processing_lock

    lock = processing_lock if lock_kind == "processing" else product_lock
    requested = Event()
    locking = msvcrt.locking

    def observe_lock(handle, mode, count):
        if mode == msvcrt.LK_LOCK:
            requested.set()
        return locking(handle, mode, count)

    def write():
        with lock(tmp_path):
            return "saved"

    with ThreadPoolExecutor(max_workers=1) as pool:
        with lock(tmp_path):
            monkeypatch.setattr(msvcrt, "locking", observe_lock)
            future = pool.submit(write)
            assert requested.wait(5), "The waiting writer failed before attempting to lock"
            assert not future.done()
        assert future.result(timeout=5) == "saved"


def test_concurrent_embedding_writer_gets_a_retryable_error(tmp_path):
    from osii.domain.storage.embedding_snapshot import embedding_writer

    with embedding_writer(tmp_path):
        with pytest.raises(RuntimeError, match="Another embedding writer is active"):
            with embedding_writer(tmp_path):
                pytest.fail("Two handles acquired the embedding writer lock")
    with embedding_writer(tmp_path):
        pass
