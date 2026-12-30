import json
import subprocess
from pathlib import PurePosixPath, PureWindowsPath
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from osii.api import desktop_picker


URL = "/api/browse/choose-folder"
HEADERS = {"Origin": "http://localhost:5173", "X-OSII-Dialog": "folder"}
FILES = "/api/browse/choose-files"
FILE_HEADERS = {**HEADERS, "X-OSII-Dialog": "files"}
NATIVE = "/api/browse/desktop-selection/"
NATIVE_HEADERS = {"X-OSII-Picker-Token": "test-desktop-session"}


@pytest.fixture
def desktop(test_app, monkeypatch):
    monkeypatch.setitem(test_app.state._state, "filesystem_mode", "local")
    return TestClient(test_app, base_url=HEADERS["Origin"], client=("127.0.0.1", 12345))


@pytest.mark.parametrize("url,valid", [(URL, HEADERS), (FILES, FILE_HEADERS)])
def test_only_local_dashboard_clicks_can_open_dialog(desktop, test_app, monkeypatch, url, valid):
    monkeypatch.setattr(desktop_picker, "_choose_folder", lambda: pytest.fail("Unexpected dialog"))
    monkeypatch.setattr(desktop_picker, "_choose_files", lambda: pytest.fail("Unexpected dialog"))
    assert desktop.get(url).status_code == 405
    for headers in ({}, {"Origin": valid["Origin"]}, {"X-OSII-Dialog": valid["X-OSII-Dialog"]},
                    {**valid, "X-OSII-Dialog": "wrong"},
                    {**valid, "Origin": "http://localhost:5174"},
                    {**valid, "Origin": "http://example.org", "Host": "example.org"}):
        assert desktop.post(url, headers=headers).status_code == 403
    remote = TestClient(test_app, base_url=HEADERS["Origin"], client=("192.0.2.1", 12345))
    assert remote.post(url, headers=valid).status_code == 403
    monkeypatch.setitem(test_app.state._state, "filesystem_mode", "mounted")
    assert desktop.post(url, headers=valid).status_code == 404


def test_dialog_returns_only_a_path_and_can_cancel_or_retry(desktop, monkeypatch, tmp_path):
    chosen = str(tmp_path / "Research & notes – 2024")
    before = desktop.get("/api/libraries").json()
    with desktop_picker._dialog:
        assert desktop.post(URL, headers=HEADERS).status_code == 409
        assert desktop.post(FILES, headers=FILE_HEADERS).status_code == 409

    def timed_out():
        raise subprocess.TimeoutExpired("dialog", 300)

    monkeypatch.setattr(desktop_picker, "_choose_folder", timed_out)
    assert desktop.post(URL, headers=HEADERS).status_code == 503
    for result in (None, chosen):
        monkeypatch.setattr(desktop_picker, "_choose_folder", lambda: result)
        response = desktop.post(URL, headers=HEADERS)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == {"path": result}
    assert desktop.get("/api/libraries").json() == before


def test_intake_picker_starts_at_open_library_only(desktop, monkeypatch, temp_data_root):
    locations = []
    monkeypatch.setattr(desktop_picker, "_choose_folder", lambda initial=None: locations.append(initial))
    monkeypatch.setattr(desktop_picker, "_choose_files", lambda initial=None: locations.append(initial) or [])
    for url, headers in ((URL, HEADERS), (FILES, FILE_HEADERS)):
        assert desktop.post(url, headers=headers).is_success
        assert desktop.post(url, headers={**headers, "X-OSII-Picker-Scope": "library"}).is_success
    assert locations == [None, temp_data_root, None, temp_data_root]


@pytest.mark.parametrize("platform,output,code,expected", [
    ("darwin", "/Volumes/Notes & café/\n", 0, "/Volumes/Notes & café"),
    ("darwin", "/\n", 0, "/"),
    ("darwin", "\n", 0, None),
    ("win32", "C:/Research notes/Å", 0, r"C:\Research notes\Å"),
    ("win32", "//storage/shared data/Books", 0, r"\\storage\shared data\Books"),
    ("win32", "", 0, None),
    ("linux", "", 1, None),
])
def test_folder_chooser_handles_paths_and_cancellation(monkeypatch, platform, output, code, expected):
    monkeypatch.setattr(desktop_picker, "sys", SimpleNamespace(platform=platform, executable="python"))
    monkeypatch.setattr(desktop_picker, "Path", PureWindowsPath if platform == "win32" else PurePosixPath)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(desktop_picker.shutil, "which", lambda name: "/usr/bin/zenity")

    def run(command, **options):
        assert not options.get("shell")
        assert options["timeout"] > 0
        assert command[0] == {"darwin": "/usr/bin/osascript", "win32": "python", "linux": "/usr/bin/zenity"}[platform]
        return subprocess.CompletedProcess(command, code, stdout=output.encode("utf-8"))

    monkeypatch.setattr(desktop_picker.subprocess, "run", run)
    assert desktop_picker._choose_folder() == expected


@pytest.mark.parametrize("platform,paths", [
    ("darwin", ["/Notes/a, b.txt", "/Notes/line\nbreak.pdf", "/Météo/a.pdf"]),
    ("win32", ["C:/My Documents/a.pdf", "//storage/Team/审查.txt"]),
    ("darwin", []), ("win32", []),
])
def test_system_file_dialog_handles_multiple_paths(monkeypatch, platform, paths):
    monkeypatch.setattr(desktop_picker, "sys", SimpleNamespace(platform=platform, executable="python"))
    monkeypatch.setattr(desktop_picker, "Path", PureWindowsPath if platform == "win32" else PurePosixPath)

    def run(command, **options):
        assert not options.get("shell")
        if platform == "darwin":
            assert "multipleSelectionsAllowed: true" in command[-1]
        else:
            assert command[-1] == "files" and "askopenfilenames" in command[-2]
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps(paths).encode())

    monkeypatch.setattr(desktop_picker.subprocess, "run", run)
    assert desktop_picker._choose_files() == paths


def test_file_picker_returns_only_selected_regular_files(desktop, monkeypatch, tmp_path):
    first = tmp_path / "one, two.txt"
    nested = tmp_path / "子目录"
    nested.mkdir()
    second = nested / first.name
    first.write_bytes(b"One")
    second.write_bytes(b"Another")
    (nested / "unselected.txt").write_text("Unselected")
    missing = tmp_path / "missing.txt"
    large = tmp_path / "large.pdf"
    with large.open("wb") as stream:
        stream.truncate(50 * 1024**2 + 1)
    picks = [first, second, first, missing, nested, large]
    monkeypatch.setattr(desktop_picker, "_choose_files", lambda: list(map(str, picks)))
    response = desktop.post(FILES, headers=FILE_HEADERS)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    result = response.json()
    assert result["files"] == [
        {"path": str(first), "name": first.name, "size_bytes": 3},
        {"path": str(second), "name": second.name, "size_bytes": 7},
    ]
    assert result["directory"] == str(nested)
    assert [item["path"] for item in result["skipped"]] == list(map(str, [missing, nested, large]))
    assert "50 MiB" in result["skipped"][-1]["reason"]
    picks.clear()
    assert desktop.post(FILES, headers=FILE_HEADERS).json() == {"files": [], "skipped": [], "directory": None}


def test_file_picker_enforces_batch_limits(desktop, monkeypatch, tmp_path):
    paths = [str(tmp_path / str(i)) for i in range(10001)]
    monkeypatch.setattr(desktop_picker, "_choose_files", lambda: paths)
    assert desktop.post(FILES, headers=FILE_HEADERS).status_code == 422
    paths[:] = paths[:21]
    info = SimpleNamespace(st_mode=0o100644, st_size=50 * 1024**2)
    monkeypatch.setattr(desktop_picker, "filesystem_path", lambda path: SimpleNamespace(lstat=lambda: info))
    assert desktop.post(FILES, headers=FILE_HEADERS).status_code == 422


def test_native_picker_is_private_to_the_desktop_main_process(desktop, monkeypatch, temp_data_root):
    path = [str(temp_data_root)]
    assert desktop.post(NATIVE + "folder", headers=NATIVE_HEADERS, json=path).status_code == 404
    monkeypatch.setenv("OSII_STANDALONE", "1")
    monkeypatch.setenv("OSII_DESKTOP_TOKEN", NATIVE_HEADERS["X-OSII-Picker-Token"])
    for headers in (HEADERS, {"Authorization": "Bearer test-desktop-session"}, {"X-OSII-Picker-Token": "old"}):
        assert desktop.post(NATIVE + "folder", headers=headers, json=path).status_code == 403
    assert desktop.post(URL, headers=HEADERS).status_code == 404
    assert desktop.post(FILES, headers=FILE_HEADERS).status_code == 404
    response = desktop.post(NATIVE + "folder", headers=NATIVE_HEADERS, json=path)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"path": str(temp_data_root)}


def test_native_picker_reuses_file_limits_and_restricts_choices_to_the_profile(desktop, monkeypatch, temp_data_root):
    monkeypatch.setenv("OSII_STANDALONE", "1")
    monkeypatch.setenv("OSII_DESKTOP_TOKEN", NATIVE_HEADERS["X-OSII-Picker-Token"])
    nested = temp_data_root / "My notes — 研究"
    nested.mkdir()
    selected = nested / "one, two.txt"
    selected.write_text("abc")
    (nested / "unselected.txt").write_text("never included")
    large = nested / "large.pdf"
    with large.open("wb") as stream:
        stream.truncate(50 * 1024**2 + 1)
    sidecar = nested / ".osii"
    sidecar.mkdir()
    hidden = sidecar / "state.txt"
    hidden.write_text("private")
    choices = [selected, large, selected, hidden]
    result = desktop.post(NATIVE + "files", headers=NATIVE_HEADERS, json=list(map(str, choices)))
    assert result.status_code == 200
    assert result.json() == {
        "files": [{"path": str(selected), "name": selected.name, "size_bytes": 3}],
        "directory": str(nested),
        "skipped": [{"path": str(large), "reason": "Exceeds 50 MiB."},
                    {"path": str(hidden), "reason": desktop_picker.EXCLUDED_MESSAGE}],
    }
    for kind, paths in [
        ("files", [selected, temp_data_root.parent / "elsewhere.txt"]),
        ("folder", [nested / ".." / ".."]), ("folder", [sidecar]),
        ("folder", [selected]), ("folder", [nested, temp_data_root]),
    ]:
        assert desktop.post(NATIVE + kind, headers=NATIVE_HEADERS, json=list(map(str, paths))).status_code == 422


def test_native_picker_checks_resolved_parent_directories(desktop, monkeypatch, temp_data_root):
    monkeypatch.setenv("OSII_STANDALONE", "1")
    monkeypatch.setenv("OSII_DESKTOP_TOKEN", NATIVE_HEADERS["X-OSII-Picker-Token"])
    outside = temp_data_root.parent / "other"
    outside.mkdir()
    (outside / "notes.txt").write_text("another library")
    link = temp_data_root / "shortcut"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Directory symlinks require additional permissions")
    for kind, path in [("folder", link), ("files", link / "notes.txt")]:
        assert desktop.post(NATIVE + kind, headers=NATIVE_HEADERS, json=[str(path)]).status_code == 422
