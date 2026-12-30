"""One resumable Queue job for a metadata-only library walk."""

from contextlib import closing
import multiprocessing
import os
import threading
from pathlib import Path
import queue
import time

from osii.domain.storage.filesystem import filesystem_path

from .directory_scan import reader, stop_reader
from .jobs import scan_progress
from .scan_inventory import finish_directory, open_inventory, record_batch

STALL_SECONDS = 60


def _watch_parent():
    # A crashed worker cannot clean up its child, which might be blocked
    # waiting for a request or trying to publish to a full queue.
    multiprocessing.parent_process().join()
    os._exit(0)


def _serve(root, requests, output):
    """Reuse one killable reader across folders, including on Windows."""
    threading.Thread(target=_watch_parent, daemon=True).start()
    try:
        path = filesystem_path(Path(root))
        info = path.stat()
        if path.is_symlink() or path.resolve() != path or not path.is_dir():
            raise ValueError("Verify the library folder and retry.")
    except (ValueError, OSError) as exc:
        output.put(("error", f"Library folder unavailable ({exc}). Reconnect it and retry.", None))
        return
    source = {"id": 1, "root": str(path), "device": str(info.st_dev), "inode": str(info.st_ino)}
    output.put(("source", source["device"], source["inode"]))
    options = {"show_hidden": False, "birth_time": True, "stop_on_source_error": True}
    while True:
        reader(source, requests.get(), options, output)


def _walk(job, db, requests, output, process):
    next_check = next_update = 0
    deadline = time.monotonic() + STALL_SECONDS
    folder = None
    while True:
        now = time.monotonic()
        if now >= next_check:
            progress = None
            if now >= next_update:
                progress = dict(db.execute("SELECT * FROM totals").fetchone())
                next_update = now + 1
            if not scan_progress(job, progress):
                return
            next_check = now + 0.25
        try:
            kind, value, extra = output.get(timeout=0.25)
        except queue.Empty:
            if not process.is_alive():
                raise RuntimeError("Metadata reader stopped. Retry to continue from saved folders.")
            if time.monotonic() >= deadline:
                raise TimeoutError("The library stopped responding. Check the connection and retry to continue.")
            continue

        if kind == "source_error":
            raise ValueError(value)
        with db:
            # Check the lease after acquiring the snapshot writer lock. A
            # recovered worker must never be overtaken by a stalled reader.
            db.execute("BEGIN IMMEDIATE")
            if not scan_progress(job):
                return
            if folder is None:
                if kind != "source":
                    raise ValueError(value)
                saved = db.execute("SELECT device,inode FROM source").fetchone()
                if saved is None:
                    db.execute("INSERT INTO source VALUES (?,?)", (value, extra))
                elif tuple(saved) != (value, extra):
                    raise ValueError("Library folder identity changed. Restore the original folder or start a new scan.")
                db.execute("UPDATE folders SET state='pending', error=NULL WHERE state='error'")
            elif kind == "batch":
                record_batch(db, folder["id"], value, extra)
            else:
                error = value if kind == "error" else "Some file metadata was unavailable." if extra else None
                finish_directory(db, folder["id"], value, error)
        if kind != "batch":
            if not scan_progress(job):
                return
            folder = db.execute("SELECT id,path FROM folders WHERE state='pending' ORDER BY id LIMIT 1").fetchone()
            if folder is None:
                break
            requests.put(folder["path"])
        deadline = time.monotonic() + STALL_SECONDS


def execute_scan(job, root):
    if not scan_progress(job, {}):
        return
    with closing(open_inventory(root, job["run_id"])) as db:
        context = multiprocessing.get_context("spawn")
        requests = context.Queue(maxsize=1)
        output = context.Queue(maxsize=2)
        process = context.Process(target=_serve, args=(job["payload"]["source"], requests, output), daemon=True)
        process.start()
        try:
            _walk(job, db, requests, output, process)
        finally:
            requests.close()
            requests.cancel_join_thread()
            if not stop_reader(process, output):
                raise RuntimeError("A filesystem reader is still blocked. Reconnect the library before retrying.")
            progress = dict(db.execute("SELECT * FROM totals").fetchone())
            owned = scan_progress(job, progress, final=True)
        if owned and progress["issues"]:
            raise RuntimeError("Incomplete coverage. Review folder issues and retry to scan only unfinished folders.")
