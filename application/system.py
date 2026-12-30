from __future__ import annotations

import re

from infrastructure.system_runtime import SystemRuntime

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
    def __init__(self, runtime: SystemRuntime | None = None):
        self.runtime = runtime or SystemRuntime()

    def solver_status(self) -> dict:
        return self.runtime.solver_status()

    def restart_solver(self) -> dict:
        return self.runtime.restart_solver()

    def set_solver_autostart(self, enabled: bool) -> dict:
        return self.runtime.set_solver_autostart(enabled)

    def get_version(self) -> dict:
        current = self.runtime.current_version()
        latest = self.runtime.latest_release()
        return {
            "current": current,
            "latest": latest,
            "has_update": bool(latest and _is_newer(latest["tag"], current)),
        }
