import os
from types import SimpleNamespace

import pytest

from osii.domain.processing import jobs, metadata_scan
from osii.domain.processing.directory_scan import creation_ns
from osii.domain.processing.queue_view import QueueQuery, queue_page
from osii.domain.storage.sidecar_jobs import SidecarJobStore
from osii.worker import execute_job


def _process(root, *, error=None):
    queue = SidecarJobStore(root)
    claimed = queue.claim("scan-worker")
    assert claimed
    if error:
        with pytest.raises(Exception, match=error) as caught:
            execute_job(claimed.job.native, library_root=root)
        queue.finish(claimed.lease, outcome="error", error=str(caught.value))
    else:
        execute_job(claimed.job.native, library_root=root)
        queue.finish(claimed.lease)
    return jobs.get_run(claimed.job.run_id)


def test_queue_metadata_only_snapshot(client, temp_data_root, temp_osii_root):
    folder = temp_data_root / "reports"
    folder.mkdir()
    file = folder / "report.PDF"
    file.write_bytes(b"these are not PDF bytes")
    file.chmod(0o000)
    try:
        (folder / "no extension").touch()
        (folder / ".hidden").touch()
        if os.name != "nt":
            (folder / "loop").symlink_to(temp_data_root, target_is_directory=True)
        for i in range(505):
            (temp_data_root / f"{i}.txt").touch()
        result = client.post("/api/queue/scan")
        assert result.status_code == 202, result.text
        key = result.json()["run_id"]
        assert client.post("/api/queue/scan").json() == {"run_id": key, "existing": True}
        url = f"/api/runs/{key}"
        assert client.get(url + "/inventory").json()["inventory"] is None
        assert client.post(url + "/pause").json()["status"] == "paused"
        hidden = client.get("/api/queue?stage=extraction&disposition=completed").json()
        assert hidden["total"] == 0
        assert hidden["scan_job"]["run_id"] == key
        assert hidden["scan_job"]["run_status"] == "paused"
        assert hidden["scan_job"]["controls"] == ["resume", "cancel"]
        assert client.post(url + "/resume").is_success
        before = file.stat()
        run = _process(temp_osii_root)
        assert run["items"] == [] and run["status"] == "done"
        assert run["scan"]["files"] == 507
        page = client.get("/api/queue?stage=scan&view=current").json()
        assert page["total"] == 1 and page["rows"][0]["file_count"] == 507
        assert page["scan_job"]["file_count"] == 507
        assert page["scan_job"]["folders"] == 2
        assert page["rows"][0]["stages"]["scan"]["status"] == "done"
        assert page["rows"][0]["kind"] == "root"
        assert not list(temp_osii_root.rglob("meta.toml"))
    finally:
        file.chmod(0o600)
    folder.rename(temp_data_root / "offline")
    first = client.get(url + "/inventory?limit=10").json()["inventory"]
    assert first["files"] == 507 and first["folders"] == 2 and first["bytes"] == before.st_size
    assert first["types"][0] == {"suffix": ".txt", "files": 505, "bytes": 0}
    assert len(first["entries"]) == 10
    second = client.get(url + f"/inventory?after={first['next']}").json()["inventory"]
    assert second["entries"][0]["id"] > first["next"]
    row, = client.get(url + "/inventory?suffix=.pdf").json()["inventory"]["entries"]
    assert row["name"] == "report.PDF" and row["folder"] == "reports"
    assert row["modified_ms"] == before.st_mtime_ns // 1_000_000
    birth = creation_ns(before)
    big = client.get(url + "/inventory?order=largest&limit=2").json()["inventory"]
    assert big["entries"][0] == row
    for order in ("largest", "smallest", "newest", "oldest"):
        cursor = 0
        seen = []
        while cursor is not None:
            page = client.get(url + f"/inventory?order={order}&after={cursor}&limit=100&suffix=.txt").json()["inventory"]
            seen.extend(entry["id"] for entry in page["entries"])
            cursor = page["next"]
        assert len(set(seen)) == len(seen) == 505
    assert client.get(url + "/inventory?order=unknown").status_code == 422
    assert row["created_ms"] == (birth // 1_000_000 if birth is not None else None)
    assert client.get(url + "/inventory?limit=5000").status_code == 422


def test_failed_scan_can_retry_after_reconnection(client, temp_data_root, temp_osii_root):
    key = client.post("/api/queue/scan").json()["run_id"]
    (temp_data_root / "notes").touch()
    offline = temp_data_root.rename(temp_data_root.parent / "offline")
    assert _process(temp_osii_root, error="unavailable")["status"] == "error"
    scan = client.get("/api/queue?kind=object").json()["scan_job"]
    assert scan["run_id"] == key and scan["controls"] == ["retry"]
    offline.rename(temp_data_root)
    assert client.post(f"/api/runs/{key}/retry").is_success
    assert _process(temp_osii_root)["scan"]["files"] == 1


def test_recovery_keeps_completed_folders_and_checks_identity(client, temp_data_root, temp_osii_root, monkeypatch):
    (temp_data_root / "one").touch()
    child = temp_data_root / "folder"
    child.mkdir()
    (child / "two").touch()
    key = client.post("/api/queue/scan").json()["run_id"]
    queue = SidecarJobStore(temp_osii_root)
    claimed = queue.claim("first-worker")
    original = metadata_scan.finish_directory

    def stop_after_root(*args):
        original(*args)
        # Simulate interruption after the committed directory checkpoint.
        jobs.control_run(key, "pause")

    with monkeypatch.context() as patch:
        patch.setattr(metadata_scan, "finish_directory", stop_after_root)
        execute_job(claimed.job.native, library_root=temp_osii_root)
    assert jobs.recover_stale_queue_jobs(stale_after_seconds=0) == [key]
    assert jobs.get_run(key)["status"] == "paused"
    assert jobs.get_run(key)["scan"]["files"] == 1
    jobs.control_run(key, "resume")
    saved = temp_data_root.rename(temp_data_root.parent / "original")
    temp_data_root.mkdir()
    _process(temp_osii_root, error="identity changed")
    current = client.get("/api/queue").json()["scan_job"]
    assert current["run_status"] == "error" and current["file_count"] == 1
    temp_data_root.rmdir()
    saved.rename(temp_data_root)
    (temp_data_root / "added-later").touch()
    jobs.control_run(key, "retry")
    assert _process(temp_osii_root)["scan"]["files"] == 2


def test_creation_date_does_not_invent_birth_time():
    assert creation_ns(SimpleNamespace(st_birthtime_ns=123)) == 123
    assert creation_ns(SimpleNamespace(st_birthtime=2.5)) == 2500000000
    assert creation_ns(SimpleNamespace(st_ctime_ns=123)) == (123 if os.name == "nt" else None)


def test_current_queue_groups_only_finished_same_target_process_before_paging():
    def run(i, identifier="one", processor="a", status="done"):
        return ({"id": str(i), "created_at": f"2026-01-0{i}", "status": status,
                 "scope": {"scope_type": "collection", "collection_id": identifier},
                 "tool_id": processor, "operation": "analysis"}, status)
    runs = [run(3), run(1, status="error"), run(2), run(4, "two"), run(5, processor="b"),
            run(6, status="paused"), run(7, status="running")]
    def page(**kwargs):
        return queue_page(runs, lambda _: ("Same name", None), **QueueQuery(**kwargs).model_dump())

    assert page()["total"] == 7
    current = page(view="current", sort="work")
    assert current["total"] == 5 and current["counts"]["failed"] == 0
    assert [row["run_id"] for row in current["rows"]] == ["7", "6", "5", "4", "3"]
    group = page(view="current", limit=1, offset=4, sort="work")["rows"][0]
    assert group["attempts"] == 3
    assert page(group=group["group"])["total"] == 3
    assert page(group=group["group"], disposition="failed")["rows"][0]["run_id"] == "1"


@pytest.mark.skipif(os.name == "nt" or getattr(os, "geteuid", lambda: 0)() == 0,
                    reason="Uses POSIX directory permissions as an unprivileged user")
def test_inaccessible_folder_keeps_siblings_and_can_retry(client, temp_data_root, temp_osii_root):
    denied = temp_data_root / "protected"
    denied.mkdir()
    (denied / "private.txt").touch()
    (temp_data_root / "visible.txt").touch()
    denied.chmod(0)
    try:
        key = client.post("/api/queue/scan").json()["run_id"]
        run = _process(temp_osii_root, error="Incomplete coverage")
        assert run["scan"]["files"] == run["scan"]["issues"] == 1
        url = f"/api/runs/{key}/inventory"
        issue, = client.get(url + "?issues=true").json()["inventory"]["entries"]
        assert issue["path"] == "protected" and "PermissionError" in issue["error"]
        assert client.get("/api/queue?stage=scan").json()["rows"][0]["status"] == "partial"
    finally:
        denied.chmod(0o700)
    (temp_data_root / "added-later").touch()
    assert client.post(f"/api/runs/{key}/retry").is_success
    run = _process(temp_osii_root)
    assert run["scan"]["files"] == 2 and run["scan"]["issues"] == 0


def test_replayed_directory_reconciles_totals_and_new_sizes(temp_osii_root, temp_data_root):
    from contextlib import closing
    import threading
    import uuid
    from osii.domain.processing.directory_scan import directory_batches
    from osii.domain.processing.scan_inventory import open_inventory, record_batch, finish_directory, inventory_page

    key = uuid.uuid4().hex
    root = temp_data_root.stat()
    source = {"root": str(temp_data_root), "id": 1, "device": str(root.st_dev), "inode": str(root.st_ino)}
    options = {"birth_time": True}
    a = temp_data_root / "a.txt"
    a.write_bytes(b"abcd")
    b = temp_data_root / "b.bin"
    b.write_bytes(b"efghi")
    with closing(open_inventory(temp_osii_root, key)) as db, db:
        _, rows, folders = next(directory_batches(source, "", options, threading.Event(), batch_size=2))
        record_batch(db, 1, rows, folders)
    a.write_bytes(b"abcdef")
    b.unlink()
    with closing(open_inventory(temp_osii_root, key)) as db, db:
        for kind, value, extra in directory_batches(source, "", options, threading.Event(), batch_size=1):
            if kind == "batch":
                record_batch(db, 1, value, extra)
            else:
                assert kind == "complete"
                finish_directory(db, 1, value, None)
    page = inventory_page(temp_osii_root, key, after=0, limit=10)
    assert page["files"] == 1 and page["bytes"] == 6
    assert page["types"] == [{"suffix": ".txt", "files": 1, "bytes": 6}]


def test_scan_cancel_and_disconnected_source_detection(client, temp_data_root):
    import threading
    from osii.domain.processing.directory_scan import directory_batches

    key = client.post("/api/queue/scan").json()["run_id"]
    assert client.post(f"/api/runs/{key}/cancel").json()["status"] == "cancelled"
    assert client.post("/api/queue/scan").json()["run_id"] != key
    root = {"root": str(temp_data_root / "offline"), "device": "1", "inode": "2"}
    kind, message, _ = next(directory_batches(root, "sub", {"stop_on_source_error": True}, threading.Event()))
    assert kind == "source_error" and "Reconnect" in message
