from __future__ import annotations

import threading
import time

import requests

from core.version import __version__
from infrastructure.config_repository import ConfigRepository
from providers.captcha import solver_manager

_RELEASE_API = "https://api.github.com/repos/lxf746/any-auto-register/releases/latest"
_VERSION_CACHE_TTL = 600


class SystemRuntime:
    def __init__(self):
        self._config = ConfigRepository()
        self._release: dict | None = None
        self._release_time = 0.0
        self._release_lock = threading.Lock()

    def solver_status(self) -> dict:
        settings = self._config.get_switches({solver_manager.AUTOSTART_KEY: False})
        return {**solver_manager.get_status(), "autostart": settings[solver_manager.AUTOSTART_KEY]}

    def set_solver_autostart(self, enabled: bool) -> dict:
        self._config.set_switches({solver_manager.AUTOSTART_KEY: enabled})
        return {"autostart": enabled}

    def restart_solver(self) -> dict:
        solver_manager.restart_async()
        return {"message": "重启中"}

    def current_version(self) -> str:
        return __version__

    def latest_release(self) -> dict | None:
        with self._release_lock:
            if self._release and time.monotonic() - self._release_time < _VERSION_CACHE_TTL:
                return self._release
            try:
                response = requests.get(_RELEASE_API, timeout=15)
                if response.status_code != 200:
                    return None
                payload = response.json() or {}
                self._release = {
                    "tag": str(payload.get("tag_name") or "").lstrip("v"),
                    "name": str(payload.get("name") or ""),
                    "html_url": str(payload.get("html_url") or ""),
                    "body": str(payload.get("body") or "")[:2000],
                    "published_at": str(payload.get("published_at") or ""),
                }
            except (requests.RequestException, ValueError, AttributeError):
                return None
            self._release_time = time.monotonic()
            return self._release
