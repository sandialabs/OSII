"""Fixed-role entry point for the frozen OSII runtime."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys


def watch_parent_pipe() -> None:
    """Detect pipe closure without holding a blocking CRT stdin read on Windows.

    Native numeric DLLs may initialize the same CRT during API imports. A
    background TextIO read can prevent that initialization from completing.
    PeekNamedPipe observes liveness without taking the buffered stdin lock.
    """
    import _thread
    import threading
    import time
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        import msvcrt
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.PeekNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        kernel.PeekNamedPipe.restype = wintypes.BOOL
        handle = msvcrt.get_osfhandle(sys.stdin.fileno())
        def parent_closed():
            while kernel.PeekNamedPipe(handle, None, 0, None, None, None):
                time.sleep(0.2)
            _thread.interrupt_main()
    else:
        def parent_closed():
            sys.stdin.read()
            _thread.interrupt_main()
    threading.Thread(target=parent_closed, daemon=True).start()


def resources() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parents[3] / "osii-desktop" / "resources"


def configure_ocr() -> None:
    root = resources() / "ocr"
    binary = root / ("tesseract.exe" if os.name == "nt" else "tesseract")
    if not binary.is_file():
        raise RuntimeError("The bundled OCR engine is missing. Reinstall OSII; no system Tesseract installation is required.")
    os.environ["OSII_TESSERACT_EXECUTABLE"] = str(binary)
    os.environ["TESSDATA_PREFIX"] = str(root / "tessdata")


def embedding_assets() -> tuple[Path, Path]:
    root = resources() / "embedding"
    return root / ("llama-server.exe" if os.name == "nt" else "llama-server"), root / "model.gguf"


def run_role(role: str) -> None:
    import base64
    import importlib
    import signal
    import socket
    import threading
    def phase(value: str):
        print(json.dumps({"osii_runtime": 1, "phase": value}), flush=True)
    phase("python_ready")
    from .windows import ProcessJob
    role_job = ProcessJob()  # A stopped OCR helper must also stop its grandchildren.
    phase("job_ready")

    # All installed roles share the same resource directory and private pipes.
    bootstrap = json.loads(sys.stdin.readline())
    phase("bootstrap_ready")
    watch_parent_pipe()
    try:
        import truststore
        truststore.inject_into_ssl()
    except ImportError:
        if getattr(sys, "frozen", False):
            raise
    phase("trust_ready")
    if role == "worker":
        phase("worker_starting")
        from osii.worker import main as worker_main
        worker_main()
        return
    if role == "inventory":
        from osii.volume.worker import main as inventory_main
        inventory_main(desktop_root=os.environ["OSII_SOURCE_DIR"])
        return
    if role == "example":
        from .example import prepare_example
        prepare_example(Path(os.environ["OSII_DESKTOP_DATA_DIR"]))
        return
    if "socket_share" in bootstrap:
        sock = socket.fromshare(base64.b64decode(bootstrap["socket_share"]))
    else:
        sock = socket.socket(fileno=int(bootstrap["socket_fd"]))
    from .supervisor import SERVICES
    if role == "api":
        if os.getenv("OSII_BUILD_TRACE") == "1":
            import faulthandler
            faulthandler.dump_traceback_later(20, repeat=True)
        phase("importing_core")
        from osii.main import app
        phase("core_imported")
        if os.getenv("OSII_BUILD_TRACE") == "1":
            faulthandler.cancel_dump_traceback_later()
        from .http import attach_dashboard
        attach_dashboard(app, resources() / "dashboard", os.environ["OSII_DESKTOP_TOKEN"], port=sock.getsockname()[1])
        phase("dashboard_attached")
    else:
        app = importlib.import_module(SERVICES[role][0]).app
    import uvicorn
    phase("server_starting")
    uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=sock.getsockname()[1],
                                 log_level="error", access_log=False, loop="asyncio", http="h11")).run(sockets=[sock])


def main() -> int:
    # Electron writes UTF-8 JSON, independently of Windows' ANSI code page.
    # Frozen Python may ignore PYTHONUTF8, so configure the actual pipe streams.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    from .supervisor import SERVICES
    parser = argparse.ArgumentParser(description="OSII packaged runtime")
    parser.add_argument("role", choices=["self-test", "supervisor", "api", "worker", "inventory", "example", *SERVICES])
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--fixture-dir", type=Path, help="Self-test only: write a temporary OCR interruption fixture")
    args = parser.parse_args()
    configure_ocr()
    if args.fixture_dir is not None and args.role != "self-test":
        parser.error("--fixture-dir is only supported by self-test")
    if args.role == "self-test":
        from .selftest import run
        print(json.dumps(run(args.fixture_dir)), flush=True)
    elif args.role == "supervisor":
        if args.data_dir is None:
            parser.error("--data-dir is required for the supervisor")
        from .supervisor import serve
        return serve(args.data_dir)
    else:
        run_role(args.role)
    return 0
