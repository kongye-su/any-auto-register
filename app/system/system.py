from __future__ import annotations

import re
import threading
import time

import requests

from app.providers.provider_factory import SOLVER_AUTOSTART_KEY, get_solver_status, restart_solver_async
from core.version import __version__
from db.config_repository import ConfigRepository

_RELEASE_API = "https://api.github.com/repos/lxf746/any-auto-register/releases/latest"
_VERSION_CACHE_TTL = 600

_SEMVER = re.compile(
    r"v?([0-9]+)\.([0-9]+)\.([0-9]+)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)


def _version_key(match: re.Match[str]) -> tuple:
    major, minor, patch, prerelease = match.groups()
    identifiers = tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in prerelease.split(".")
    ) if prerelease else ()
    return int(major), int(minor), int(patch), prerelease is None, identifiers


def _is_newer(latest: str, current: str) -> bool:
    latest_version = _SEMVER.fullmatch(latest)
    current_version = _SEMVER.fullmatch(current)
    if latest_version and current_version:
        return _version_key(latest_version) > _version_key(current_version)
    return bool(latest) and latest != current


class SystemService:
    def __init__(self, config_repository: ConfigRepository | None = None):
        self._config = config_repository or ConfigRepository()
        self._release: dict | None = None
        self._release_time = 0.0
        self._release_lock = threading.Lock()

    def solver_status(self) -> dict:
        settings = self._config.get_switches({SOLVER_AUTOSTART_KEY: False})
        return {**get_solver_status(), "autostart": settings[SOLVER_AUTOSTART_KEY]}

    def set_solver_autostart(self, enabled: bool) -> dict:
        self._config.set_switches({SOLVER_AUTOSTART_KEY: enabled})
        return {"autostart": enabled}

    def restart_solver(self) -> dict:
        restart_solver_async()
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

    def get_version(self) -> dict:
        current = self.current_version()
        latest = self.latest_release()
        return {
            "current": current,
            "latest": latest,
            "has_update": bool(latest and _is_newer(latest["tag"], current)),
        }
