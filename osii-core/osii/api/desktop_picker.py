"""Native file and folder selection for the local workbench."""

import json
import os
from pathlib import Path
import secrets
import shutil
import stat
import subprocess
import sys
from threading import Lock
from typing import Literal

from osii.domain.file_visibility import EXCLUDED_MESSAGE, excluded_source, managed_roots
from fastapi import APIRouter, HTTPException, Request, Response

from osii.domain.storage.filesystem import display_path, filesystem_path, path_length_help, resolve_path

router = APIRouter(prefix="/api/browse", tags=["browse"])
_dialog = Lock()

# Keep scripts constant. No path or other browser input goes into a command.
_MAC_FOLDER = """
on run argv
activate
try
    if (count of argv) > 0 then
        return POSIX path of (choose folder with prompt "Choose a folder for OSII" default location (POSIX file (item 1 of argv)))
    end if
    return POSIX path of (choose folder with prompt "Choose a folder for OSII")
on error number -128
    return ""
end try
end run
"""

# Use JSON for multiple files. Splitting a list on commas or line breaks can
# change the selected paths when those characters occur inside a filename.
_MAC_FILES = """
const app = Application.currentApplication();
app.includeStandardAdditions = true;
app.activate();
function run(argv) {
    try {
        const options = {withPrompt: "Choose files for OSII", multipleSelectionsAllowed: true};
        if (argv.length) options.defaultLocation = Path(argv[0]);
        const files = app.chooseFile(options);
        return JSON.stringify(files.map(file => file.toString()));
    } catch (error) {
        if (error.errorNumber === -128) return "[]";
        throw error;
    }
}
"""

# Tk opens the system dialog on Windows. Give it a main thread of
# its own, independent of the server and of any other desktop event loop.
_TK = """
import json
import sys
from tkinter import Tk, filedialog
root = Tk()
root.withdraw()
root.attributes("-topmost", True)
options = {"initialdir": sys.argv[2]} if len(sys.argv) > 2 else {}
if sys.argv[1] == "files":
    paths = filedialog.askopenfilenames(parent=root, title="Choose files for OSII", **options)
    result = json.dumps(list(paths))
else:
    result = filedialog.askdirectory(parent=root, title="Choose a folder for OSII", mustexist=True, **options)
root.destroy()
sys.stdout.buffer.write((result or "").encode("utf-8"))
"""


def _run(command: list[str]) -> str:
    result = subprocess.run(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if sys.platform.startswith("linux") and result.returncode == 1:
        return ""
    result.check_returncode()
    return result.stdout.decode("utf-8").removesuffix("\n")


def _choose_folder(initial: Path | None = None) -> str | None:
    location = [str(initial)] if initial else []
    if sys.platform == "darwin":
        command = ["/usr/bin/osascript", "-e", _MAC_FOLDER, *location]
    elif sys.platform == "win32" and not getattr(sys, "frozen", False):
        command = [sys.executable, "-I", "-c", _TK, "folder", *location]
    elif sys.platform.startswith("linux") and (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        if zenity := shutil.which("zenity"):
            command = [zenity, "--file-selection", "--directory", "--title=Choose a folder for OSII"]
            if initial:
                command.append(f"--filename={initial}/")
        elif kdialog := shutil.which("kdialog"):
            command = [kdialog, "--getexistingdirectory", *location, "--title", "Choose a folder for OSII"]
        else:
            raise FileNotFoundError
    else:
        raise FileNotFoundError
    path = _run(command)
    if not path:
        return None
    if not Path(path).is_absolute():
        raise ValueError("Expected an absolute folder path")
    return str(Path(path))


def _choose_files(initial: Path | None = None) -> list[str]:
    if sys.platform == "darwin":
        command = ["/usr/bin/osascript", "-l", "JavaScript", "-e", _MAC_FILES]
    elif not getattr(sys, "frozen", False) and (
        sys.platform == "win32" or (sys.platform.startswith("linux") and os.getenv("DISPLAY"))
    ):
        command = [sys.executable, "-I", "-c", _TK, "files"]
    else:
        raise FileNotFoundError
    if initial:
        command.append(str(initial))
    paths = json.loads(_run(command))
    if not isinstance(paths, list) or not all(isinstance(p, str) and Path(p).is_absolute() for p in paths):
        raise ValueError("Expected absolute file paths")
    return paths


def _open_dialog(request: Request, response: Response, kind: str):
    if os.getenv("OSII_STANDALONE") == "1" or getattr(request.app.state, "filesystem_mode", None) != "local":
        raise HTTPException(404, "Desktop selection is unavailable.")
    host = request.headers.get("host", "")
    if (
        not request.client or request.client.host not in {"127.0.0.1", "::1"}
        or request.url.hostname not in {"127.0.0.1", "localhost", "::1"}
        or request.headers.get("origin") not in {f"http://{host}", f"https://{host}"}
        or request.headers.get("x-osii-dialog") != kind
    ):
        raise HTTPException(403, "Use the local dashboard to open a picker.")
    if not _dialog.acquire(blocking=False):
        raise HTTPException(409, "A chooser is already open. Check your other windows.")
    try:
        response.headers["Cache-Control"] = "no-store"
        choose = _choose_files if kind == "files" else _choose_folder
        if request.headers.get("x-osii-picker-scope") == "library" and request.scope.get("library_id"):
            return choose(request.app.state.shared_volume_root)
        return choose()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise HTTPException(503, "Use the OSII file browser.") from exc
    finally:
        _dialog.release()


@router.post("/choose-folder")
def choose_folder(request: Request, response: Response) -> dict[str, str | None]:
    """Return a path or a cancellation. Registration and intake stay separate."""
    return {"path": _open_dialog(request, response, "folder")}


@router.post("/choose-files")
def choose_files(request: Request, response: Response):
    """Check metadata for the exact files selected in the system dialog."""
    return _selected_files(request, _open_dialog(request, response, "files"))


def _resolved_selection(path: Path, source: Path | None) -> Path:
    if source is None:
        return resolve_path(path)
    if path.is_relative_to(source) and ".." not in path.parts:
        resolved = resolve_path(path)
        if resolved.is_relative_to(source):
            return resolved
    raise HTTPException(422, "Choose a location inside the open library’s document folder. "
                             "Use Choose library to open a different folder.")


@router.post("/desktop-selection/{kind}", include_in_schema=False)
def desktop_selection(request: Request, response: Response, kind: Literal["folder", "files"], paths: list[str]):
    """Only Electron's main process can submit paths from the native dialog."""
    token = os.getenv("OSII_DESKTOP_TOKEN")
    if (os.getenv("OSII_STANDALONE") != "1" or not token
            or getattr(request.app.state, "filesystem_mode", None) != "local"):
        raise HTTPException(404, "Desktop selection is unavailable.")
    # The renderer receives automatic HTTP authorization but never this second header.
    supplied = request.headers.get("x-osii-picker-token", "")
    if not secrets.compare_digest(supplied.encode(), token.encode()):
        raise HTTPException(403, "Use the OSII desktop picker.")
    response.headers["Cache-Control"] = "no-store"
    source = request.app.state.shared_volume_root
    if kind == "files":
        return _selected_files(request, paths, source=source)
    if len(paths) != 1:
        raise HTTPException(422, "Choose one folder.")
    path = display_path(Path(paths[0]))
    managed = managed_roots(request.app.state.osii_root)
    try:
        resolved = _resolved_selection(path, source)
        if excluded_source(path, managed) or excluded_source(resolved, managed):
            raise HTTPException(422, EXCLUDED_MESSAGE)
        if filesystem_path(resolved).is_dir():
            return {"path": str(resolved)}
    except (OSError, ValueError, RuntimeError) as exc:
        raise HTTPException(422, path_length_help(exc) or "The selected folder is unavailable.") from exc
    raise HTTPException(422, "Choose an accessible folder.")


def _selected_files(request: Request, selections: list[str], *, source: Path | None = None):
    paths = dict.fromkeys(display_path(Path(raw)) for raw in selections)
    if len(paths) > 10_000:
        raise HTTPException(422, "Select at most 10,000 files at a time.")

    files, skipped = [], []
    total = 0
    managed = managed_roots(request.app.state.osii_root)
    for path in paths:
        try:
            resolved = _resolved_selection(path, source)
            if excluded_source(path, managed) or excluded_source(resolved, managed):
                skipped.append({"path": str(path), "reason": EXCLUDED_MESSAGE})
                continue
            info = filesystem_path(path).lstat()
        except OSError as exc:
            reason = path_length_help(exc) or exc.strerror or "File unavailable"
        except (ValueError, RuntimeError):
            reason = "File unavailable"
        else:
            if not stat.S_ISREG(info.st_mode):
                reason = "Choose a regular file."
            elif path.name.startswith("."):
                reason = "Hidden file."
            elif info.st_size > 50 * 1024**2:
                reason = "Exceeds 50 MiB."
            else:
                total += info.st_size
                if total > 1024**3:
                    raise HTTPException(422, "Select at most 1 GiB of files at a time.")
                files.append({"path": str(path), "name": path.name, "size_bytes": info.st_size})
                continue
        skipped.append({"path": str(path), "reason": reason})
    directory = str(Path(files[-1]["path"]).parent) if files else None
    return {"files": files, "skipped": skipped, "directory": directory}
