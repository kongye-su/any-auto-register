from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Any, Iterator


class ProtocolAdmissionController:
    def __init__(self, *, limit: int = 3) -> None:
        self.limit = max(1, min(5, int(limit)))
        self._semaphore = threading.BoundedSemaphore(self.limit)
        self._lock = threading.Lock()
        self._active = 0

    @property
    def active(self) -> int:
        with self._lock:
            return self._active

    @contextmanager
    def slot(self) -> Iterator[None]:
        self._semaphore.acquire()
        with self._lock:
            self._active += 1
        try:
            yield
        finally:
            with self._lock:
                self._active = max(0, self._active - 1)
            self._semaphore.release()


class CaptchaCapacityController:
    def __init__(self, *, local_limit: int = 1, remote_limit: int = 3) -> None:
        self.local_limit = max(1, min(5, int(local_limit)))
        self.remote_limit = max(1, min(5, int(remote_limit)))
        self._local = threading.BoundedSemaphore(self.local_limit)
        self._remote = threading.BoundedSemaphore(self.remote_limit)

    @staticmethod
    def is_local_solver(solver: Any) -> bool:
        if bool(getattr(solver, "is_local_solver", False)):
            return True
        return solver.__class__.__name__ == "LocalSolverCaptcha"

    def solve(self, solver: Any, page_url: str, site_key: str) -> str:
        semaphore = self._local if self.is_local_solver(solver) else self._remote
        with semaphore:
            return str(solver.solve_turnstile(page_url, site_key) or "")
