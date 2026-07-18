"""Arkose / octocaptcha frame detection helpers for GitHub signup."""
from __future__ import annotations

import re
import time
from typing import Any, Callable

from platforms.github.arkose.manual import detect_arkose_frame, detect_otp_page

_VARIANT_CHARACTER = re.compile(r"move the character|tiles?", re.I)
_VARIANT_ROTATE = re.compile(r"rotate|direction|which way", re.I)


def _safe_wait(page: Any, ms: int) -> None:
    try:
        page.wait_for_timeout(ms)
    except Exception:
        time.sleep(max(ms, 0) / 1000)


def _frame_blob(frame: Any) -> str:
    url = str(getattr(frame, "url", "") or "")
    name = str(getattr(frame, "name", "") or "")
    return f"{url} {name}".lower()


def list_arkose_frames(page: Any) -> list[Any]:
    frames = []
    try:
        candidates = list(getattr(page, "frames", []) or [])
    except Exception:
        candidates = []
    for frame in candidates:
        blob = _frame_blob(frame)
        if any(token in blob for token in ("arkose", "funcaptcha", "octocaptcha")):
            frames.append(frame)
    return frames


def find_game_frame(page: Any) -> Any | None:
    """Prefer the interactive game frame over the outer enforcement shell."""
    frames = list_arkose_frames(page)
    ranked: list[tuple[int, Any]] = []
    for frame in frames:
        blob = _frame_blob(frame)
        score = 0
        if "index.html" in blob:
            score += 3
        if "game" in blob or "challenge" in blob:
            score += 2
        if "enforcement" in blob:
            score += 1
        try:
            if frame.query_selector(".key-frame-image, .answer-frame, button:has-text('Navigate to next image'), button:has-text('Submit')"):
                score += 5
        except Exception:
            pass
        ranked.append((score, frame))
    ranked.sort(key=lambda item: item[0], reverse=True)
    return ranked[0][1] if ranked else None


def click_visual_puzzle(page: Any, *, log_fn: Callable[[str], None] | None = None) -> bool:
    log = log_fn or (lambda _message: None)
    frames = [page, *list_arkose_frames(page)]
    selectors = [
        'button:has-text("Visual puzzle")',
        'button:has-text("Visual Puzzle")',
        '[role="button"]:has-text("Visual puzzle")',
        "text=Visual puzzle",
    ]
    for frame in frames:
        for selector in selectors:
            try:
                locator = frame.locator(selector)
                if locator.count() <= 0:
                    continue
                button = locator.first
                if button.is_visible():
                    button.click(timeout=2000)
                    log("Clicked Visual puzzle")
                    return True
            except Exception:
                continue
    return False


def wait_for_game_ready(page: Any, *, timeout_seconds: float = 25.0) -> Any | None:
    deadline = time.time() + max(float(timeout_seconds), 1.0)
    while time.time() < deadline:
        if detect_otp_page(page):
            return None
        frame = find_game_frame(page)
        if frame is not None:
            try:
                if frame.query_selector(".key-frame-image, .answer-frame img, .answer-frame canvas, button:has-text('Submit')"):
                    return frame
            except Exception:
                return frame
        if detect_arkose_frame(page):
            click_visual_puzzle(page)
        _safe_wait(page, 500)
    return find_game_frame(page)


def read_challenge_text(frame: Any) -> str:
    try:
        return str(frame.locator("body").inner_text(timeout=1500) or "").strip()
    except Exception:
        try:
            return str(frame.content() or "")
        except Exception:
            return ""


def classify_variant(challenge_text: str) -> str:
    text = str(challenge_text or "")
    if _VARIANT_CHARACTER.search(text):
        return "character"
    if _VARIANT_ROTATE.search(text):
        return "rotate"
    if text.strip():
        return "sequence"
    return "unknown"


def is_challenge_passed(page: Any) -> bool:
    if detect_otp_page(page):
        return True
    return not detect_arkose_frame(page)
