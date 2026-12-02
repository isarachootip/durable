"""Managed subprocess controller for the Temporal Worker (supports F1 & F5 demos)."""
import os
import subprocess
import sys
from pathlib import Path

from .schemas import WorkerStatusResponse

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
SRC_DIR = ROOT_DIR / "src"


class WorkerManager:
    def __init__(self) -> None:
        self._proc: subprocess.Popen[bytes] | None = None
        self._notify_bug: bool = False

    def status(self) -> WorkerStatusResponse:
        if self._proc is not None and self._proc.poll() is None:
            return WorkerStatusResponse(
                running=True,
                pid=self._proc.pid,
                notify_bug=self._notify_bug,
            )
        self._proc = None
        return WorkerStatusResponse(running=False, pid=None, notify_bug=self._notify_bug)

    def start(self, *, notify_bug: bool = False) -> WorkerStatusResponse:
        if self._proc is not None and self._proc.poll() is None:
            if self._notify_bug == notify_bug:
                return self.status()
            self.kill()

        env = dict(os.environ)
        existing_py = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{SRC_DIR}{os.pathsep}{existing_py}" if existing_py else str(SRC_DIR)
        if notify_bug:
            env["NOTIFY_BUG"] = "1"
        else:
            env.pop("NOTIFY_BUG", None)

        self._notify_bug = notify_bug
        self._proc = subprocess.Popen(
            [sys.executable, "-m", "order_flow.worker"],
            cwd=str(ROOT_DIR),
            env=env,
        )
        return self.status()

    def kill(self) -> WorkerStatusResponse:
        if self._proc is not None and self._proc.poll() is None:
            self._proc.kill()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        self._proc = None
        return self.status()


worker_manager = WorkerManager()
