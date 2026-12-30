"""Manage the local Turnstile Solver process."""
from __future__ import annotations

import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import requests

SOLVER_PORT = 8889
SOLVER_URL = f"http://localhost:{SOLVER_PORT}"
AUTOSTART_KEY = "local_solver_autostart"
_MAX_FAILURES = 3
_ROOT = Path(__file__).resolve().parents[2]
_lock = threading.Lock()
_shutdown = threading.Event()
_proc: subprocess.Popen | None = None
_failures = 0
_last_error = ""
logger = logging.getLogger(__name__)


def is_running() -> bool:
    try:
        return requests.get(f"{SOLVER_URL}/", timeout=2).status_code == 200
    except requests.RequestException:
        return False


def get_status() -> dict:
    running = is_running()
    status = {"running": running}
    if not running and _last_error:
        status.update(last_error=_last_error, stopped_retrying=_failures >= _MAX_FAILURES)
    return status


def _spawn(*args: str, quiet: bool = False) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", *args], cwd=_ROOT,
        env={**os.environ, "PYTHONUTF8": "1"},
        stdout=subprocess.DEVNULL if quiet else None,
    )


def _terminate(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=3)


def _fetch_camoufox() -> None:
    from camoufox.pkgman import installed_verstr

    try:
        installed_verstr()
        return
    except Exception as exc:
        logger.info("Camoufox browser unavailable, fetching it: %s", exc)

    proc = _spawn("camoufox", "fetch")
    try:
        while proc.poll() is None:
            if _shutdown.wait(1):
                return
        if proc.returncode:
            raise RuntimeError(f"Camoufox download exited with code {proc.returncode}")
    finally:
        _terminate(proc)


def start() -> bool:
    with _lock:
        return _start_locked()


def _start_locked() -> bool:
    global _proc, _failures, _last_error
    if _shutdown.is_set():
        return False
    if is_running():
        _failures, _last_error = 0, ""
        return True
    if _failures >= _MAX_FAILURES:
        return False

    _stop_locked()
    try:
        _fetch_camoufox()
        if _shutdown.is_set():
            return False
        _proc = _spawn(
            "providers.captcha.turnstile_solver.start", "--browser_type", "camoufox",
            "--thread", "1", "--port", str(SOLVER_PORT), quiet=True,
        )
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if _shutdown.wait(1):
                return False
            if _proc.poll() is not None:
                raise RuntimeError(f"Solver exited with code {_proc.returncode}")
            if is_running():
                _failures, _last_error = 0, ""
                return True
        raise TimeoutError("Solver startup timed out")
    except Exception as exc:
        _failures += 1
        _last_error = str(exc)
        logger.warning("Solver startup failed: %s", exc)
        _stop_locked()
        return False


def _stop_locked() -> None:
    global _proc
    if _proc is not None:
        _terminate(_proc)
        _proc = None


def restart_async() -> None:
    def restart() -> None:
        global _failures, _last_error
        with _lock:
            _stop_locked()
            _failures, _last_error = 0, ""
            _start_locked()

    threading.Thread(target=restart, daemon=True, name="solver-restart").start()


def startup(autostart: bool) -> None:
    _shutdown.clear()
    if autostart:
        threading.Thread(target=start, daemon=True, name="solver-startup").start()


def shutdown() -> None:
    _shutdown.set()
    with _lock:
        _stop_locked()
