"""Run the configured lifecycle jobs on one background thread."""
from __future__ import annotations

import logging
import threading
import time

from application.lifecycle import LifecycleService

logger = logging.getLogger(__name__)


class LifecycleWorker:
    def __init__(self, service: LifecycleService, *, initial_delay: float = 30):
        self._service = service
        self._initial_delay = initial_delay
        self._jobs = {
            "warning": (60, service.flag_expiring_trials),
            "check": (6 * 3600, service.check_accounts_validity),
            "refresh": (12 * 3600, service.refresh_expiring_tokens),
            "cpa_sync": (6 * 3600, service.refresh_and_sync_cpa),
        }
        self._condition = threading.Condition()
        self._thread: threading.Thread | None = None
        self._started = False
        self._settings: dict[str, bool] = {}
        self._due: dict[str, float] = {}

    def start(self) -> None:
        with self._condition:
            if not self._started:
                self._started = True
                self._apply_settings(self._service.get_settings(), self._initial_delay)

    def stop(self) -> None:
        with self._condition:
            self._started = False
            self._condition.notify_all()

    def get_status(self) -> dict:
        with self._condition:
            return {
                "running": self._running(),
                "check_interval_hours": self._jobs["check"][0] / 3600,
                "refresh_interval_hours": self._jobs["refresh"][0] / 3600,
                "warning_hours": 48,
            }

    def update_settings(self, values: dict[str, bool]) -> dict[str, bool]:
        with self._condition:
            settings = self._service.update_settings(values)
            self._apply_settings(settings, 0)
            return settings

    def _running(self) -> bool:
        return self._started and self._settings.get("enabled", False)

    def _apply_settings(self, settings: dict[str, bool], delay: float) -> None:
        due = time.monotonic() + delay
        for name in self._jobs:
            if delay or not self._settings.get("enabled") or not self._settings.get(name):
                self._due[name] = due
        self._settings = settings
        if self._running() and self._thread is None:
            self._thread = threading.Thread(target=self._loop, daemon=True, name="lifecycle-worker")
            self._thread.start()
        self._condition.notify_all()

    def _loop(self) -> None:
        while True:
            with self._condition:
                if not self._running():
                    self._thread = None
                    return
                enabled = [name for name in self._jobs if self._settings[name]]
                if not enabled:
                    self._condition.wait()
                    continue
                name = min(enabled, key=self._due.__getitem__)
                now = time.monotonic()
                if self._due[name] > now:
                    self._condition.wait(self._due[name] - now)
                    continue
                interval, job = self._jobs[name]
                self._due[name] = now + interval
            try:
                job()
            except Exception:
                logger.exception("Lifecycle job %s failed", name)


lifecycle_worker = LifecycleWorker(LifecycleService())
