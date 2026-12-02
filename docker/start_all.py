"""Container supervisor: starts Temporal dev server, Mock services, and Demo Web Dashboard."""
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
DATA_DIR = Path(os.environ.get("DATA_DIR", str(ROOT_DIR / "data")))
WEB_PORT = os.environ.get("PORT", "8000")


def find_temporal_bin() -> str:
    env_bin = os.environ.get("TEMPORAL_BIN")
    if env_bin:
        return env_bin
    on_path = shutil.which("temporal")
    if on_path:
        return on_path
    win_local = ROOT_DIR / "tools" / "temporal.exe"
    if win_local.is_file():
        return str(win_local)
    raise RuntimeError("Temporal CLI binary not found in PATH or tools/temporal.exe")


def wait_for_port(host: str, port: int, name: str, timeout_s: float = 30.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=1.0):
                print(f"[supervisor] {name} ready on {host}:{port}", flush=True)
                return
        except OSError:
            time.sleep(0.3)
    raise RuntimeError(f"Timed out waiting for {name} on {host}:{port}")


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temporal_bin = find_temporal_bin()

    env = dict(os.environ)
    existing_py = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{SRC_DIR}{os.pathsep}{existing_py}" if existing_py else str(SRC_DIR)
    env.setdefault("TEMPORAL_ADDRESS", "127.0.0.1:7233")
    env.setdefault("MOCK_BASE_URL", "http://127.0.0.1:18080")
    env.setdefault("TEMPORAL_UI_UPSTREAM", "http://127.0.0.1:8233")
    env.setdefault("AUTO_START_WORKER", "1")

    procs: list[subprocess.Popen[bytes]] = []

    def shutdown(_signum: int | None = None, _frame: object = None) -> None:
        print("[supervisor] shutting down...", flush=True)
        for proc in reversed(procs):
            if proc.poll() is None:
                proc.terminate()
        for proc in reversed(procs):
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    try:
        db_file = DATA_DIR / "temporal.db"
        temporal_cmd = [
            temporal_bin, "server", "start-dev",
            "--ip", "127.0.0.1",
            "--port", "7233",
            "--ui-ip", "127.0.0.1",
            "--ui-port", "8233",
            "--ui-public-path", "/temporal",
            "--db-filename", str(db_file),
        ]
        print(f"[supervisor] starting Temporal server ({db_file})", flush=True)
        procs.append(subprocess.Popen(temporal_cmd, cwd=str(ROOT_DIR), env=env))
        wait_for_port("127.0.0.1", 7233, "Temporal gRPC", timeout_s=40.0)
        wait_for_port("127.0.0.1", 8233, "Temporal Web UI", timeout_s=20.0)

        mock_cmd = [
            sys.executable, "-m", "uvicorn", "mock_services.app:app",
            "--host", "127.0.0.1", "--port", "18080", "--log-level", "warning",
        ]
        print("[supervisor] starting Mock 5 services on 127.0.0.1:18080", flush=True)
        procs.append(subprocess.Popen(mock_cmd, cwd=str(ROOT_DIR), env=env))
        wait_for_port("127.0.0.1", 18080, "Mock services", timeout_s=20.0)

        web_cmd = [
            sys.executable, "-m", "uvicorn", "web.app:app",
            "--host", "0.0.0.0", "--port", WEB_PORT,
        ]
        print(f"[supervisor] starting Demo Dashboard on 0.0.0.0:{WEB_PORT}", flush=True)
        web_proc = subprocess.Popen(web_cmd, cwd=str(ROOT_DIR), env=env)
        procs.append(web_proc)

        return web_proc.wait()
    finally:
        shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
