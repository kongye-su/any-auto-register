from __future__ import annotations

import threading
import time

import pytest

from platforms.grok.protocol_signup.concurrency import (
    CaptchaCapacityController,
    ProtocolAdmissionController,
)


def test_protocol_admission_limits_concurrent_slots():
    controller = ProtocolAdmissionController(limit=2)
    release = threading.Event()
    entered = []

    def worker(index):
        with controller.slot():
            entered.append(index)
            release.wait(timeout=2)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(3)]
    for thread in threads:
        thread.start()
    time.sleep(0.05)

    assert len(entered) == 2
    assert controller.active == 2

    release.set()
    for thread in threads:
        thread.join(timeout=2)
    assert sorted(entered) == [0, 1, 2]
    assert controller.active == 0


class RecordingSolver:
    def __init__(self, *, local=False, fail_first=False):
        self.is_local_solver = local
        self.fail_first = fail_first
        self.calls = 0
        self.active = 0
        self.max_active = 0
        self.lock = threading.Lock()

    def solve_turnstile(self, page_url, site_key):
        with self.lock:
            self.calls += 1
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            current_call = self.calls
        try:
            time.sleep(0.03)
            if self.fail_first and current_call == 1:
                raise RuntimeError("boom")
            return f"token-{current_call}"
        finally:
            with self.lock:
                self.active -= 1


def test_captcha_controller_serializes_local_solver():
    controller = CaptchaCapacityController(local_limit=1, remote_limit=3)
    solver = RecordingSolver(local=True)
    results = []
    threads = [
        threading.Thread(
            target=lambda: results.append(controller.solve(solver, "url", "key"))
        )
        for _ in range(3)
    ]

    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2)

    assert solver.max_active == 1
    assert len(results) == 3


def test_captcha_controller_allows_bounded_remote_parallelism():
    controller = CaptchaCapacityController(local_limit=1, remote_limit=3)
    solver = RecordingSolver(local=False)
    threads = [
        threading.Thread(target=lambda: controller.solve(solver, "url", "key"))
        for _ in range(4)
    ]

    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2)

    assert solver.max_active == 3


def test_captcha_controller_releases_slot_after_exception():
    controller = CaptchaCapacityController(local_limit=1, remote_limit=1)
    solver = RecordingSolver(local=True, fail_first=True)

    with pytest.raises(RuntimeError, match="boom"):
        controller.solve(solver, "url", "key")

    assert controller.solve(solver, "url", "key") == "token-2"
