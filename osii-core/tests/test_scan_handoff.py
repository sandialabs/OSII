from pathlib import Path

from osii.domain.processing.jobs import get_run
from osii.domain.storage.sidecar_jobs import SidecarJobStore
from osii.worker import execute_job


def work(root):
    queue = SidecarJobStore(root)
    claimed = queue.claim("test-worker")
    assert claimed
    execute_job(claimed.job.native, library_root=root)
    queue.finish(claimed.lease)
    return get_run(claimed.job.run_id)


def test_scan_to_intake_is_explicit_scoped_and_offline_until_worker(client, temp_osii_root, temp_data_root):
    storage = temp_data_root / "legacy.OSII"
    storage.mkdir()
    (storage / "text.txt").write_text("never intake this")
    for name in ("archive-osii-sidecar.zip", "Thumbs.DB", "desktop.ini", "favicon.ico", "~$doc.docx", "keep.zip", "report-draft.docx"):
        (temp_data_root / name).touch()
    folder = temp_data_root / "Reports"
    folder.mkdir()
    for name in ("first.txt", "second.txt"):
        (folder / name).write_text(name)
    key = client.post("/api/queue/scan").json()["run_id"]
    work(temp_osii_root)
    home = client.get("/api/workbench/home").json()
    assert home["documents"] == 0 and home["scans"][0]["files"] == 4
    assert home["tools"]["browse"]["enabled"] and home["tools"]["overview"]["enabled"]
    url = f"/api/runs/{key}/inventory"
    row, = client.get(url, params={"query":"FIRST", "folder":"Reports", "suffix":".txt"}).json()["inventory"]["entries"]
    assert row["name"] == "first.txt"
    body = {"scan_run_id": key, "scan_entries": [row], "processing_flow_id": "quick-start:local"}
    assert client.post("/api/runs", json={**body, "queue_paths": [str(folder)]}).status_code == 422
    for bad in ([], [row, row], [{**row, "name":"../other"}], [row] * 501, [{"id": -1}]):
        assert client.post("/api/runs", json={**body, "scan_entries": bad}).status_code == 409
    moved = temp_data_root.rename(temp_data_root.parent / "offline")
    result = client.post("/api/runs", json=body)
    assert result.is_success, result.text
    queued = get_run(result.json()["id"])
    assert queued["selection"]["paths"] == [str(folder / "first.txt")]
    moved.rename(temp_data_root)
    (folder / "first.txt").write_text("Changed after selection")
    run = work(temp_osii_root)
    assert "changed since the scan" in str(run["items"][0]["error"])
    assert not list((temp_osii_root / "objects").rglob("meta.toml"))


def test_scan_rejects_a_link_replacement(tmp_path: Path):
    from osii.domain.processing.scan_selection import verify_source
    import pytest
    source = tmp_path / "share"
    source.mkdir()
    outside = tmp_path / "private"
    outside.write_text("other")
    try:
        (source / "file").symlink_to(outside)
    except OSError:
        pytest.skip("No symlink privilege")
    info = source.stat()
    with pytest.raises(ValueError, match="links"):
        verify_source(source, {"path":"file","device":str(info.st_dev),"inode":str(info.st_ino)})
