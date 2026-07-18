"""Vision voting foundation for GitHub Arkose (phase 3 infrastructure)."""
from __future__ import annotations

import base64
import concurrent.futures
import io
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable

from platforms.github.arkose.frame_detector import (
    classify_variant,
    click_visual_puzzle,
    is_challenge_passed,
    read_challenge_text,
    wait_for_game_ready,
)
from platforms.github.arkose.models import ArkoseSolveResult
from platforms.github.arkose.strategy import ArkoseStrategy

DEFAULT_ROUND_DEADLINE_SECONDS = 55.0
DEFAULT_MAX_ROUNDS = 12
DEFAULT_MAX_SESSIONS = 8


@dataclass(slots=True)
class VisionVote:
    provider_key: str
    priority: int
    answer: int | None
    raw: str = ""
    error: str = ""


@dataclass(slots=True)
class RoundArtifacts:
    variant: str = ""
    challenge_text: str = ""
    reference_b64: str = ""
    option_images: list[str] = field(default_factory=list)
    grid_b64: str = ""
    votes: list[VisionVote] = field(default_factory=list)
    selected_answer: int | None = None


def enhance_local_png(image_bytes: bytes, *, scale: int = 2) -> bytes:
    """Nearest-neighbor upscale using stdlib only."""
    try:
        from PIL import Image  # type: ignore
    except Exception:
        return image_bytes
    try:
        image = Image.open(io.BytesIO(image_bytes))
        width, height = image.size
        enlarged = image.resize((max(width * scale, 1), max(height * scale, 1)), resample=Image.NEAREST)
        out = io.BytesIO()
        enlarged.save(out, format="PNG")
        return out.getvalue()
    except Exception:
        return image_bytes


def stitch_options_grid(option_images: list[bytes], *, columns: int = 3, pad: int = 8) -> bytes:
    try:
        from PIL import Image, ImageDraw, ImageFont  # type: ignore
    except Exception:
        return option_images[0] if option_images else b""

    if not option_images:
        return b""

    images = []
    for raw in option_images:
        try:
            images.append(Image.open(io.BytesIO(raw)).convert("RGBA"))
        except Exception:
            continue
    if not images:
        return b""

    columns = max(int(columns or 3), 1)
    cell_w = max(image.width for image in images)
    cell_h = max(image.height for image in images)
    rows = (len(images) + columns - 1) // columns
    grid = Image.new("RGBA", (columns * cell_w + pad * (columns + 1), rows * cell_h + pad * (rows + 1)), (20, 20, 20, 255))
    draw = ImageDraw.Draw(grid)
    try:
        font = ImageFont.load_default()
    except Exception:
        font = None
    for index, image in enumerate(images):
        row, col = divmod(index, columns)
        x = pad + col * (cell_w + pad)
        y = pad + row * (cell_h + pad)
        grid.paste(image, (x, y))
        label = str(index + 1)
        draw.rectangle((x, y, x + 16, y + 14), fill=(0, 0, 0, 180))
        draw.text((x + 3, y + 1), label, fill=(255, 255, 255, 255), font=font)
    out = io.BytesIO()
    grid.save(out, format="PNG")
    return out.getvalue()


def _prompt_for_variant(variant: str, challenge_text: str, option_count: int) -> str:
    base = (
        f"Challenge text:\n{challenge_text}\n\n"
        f"There are {option_count} candidate options labeled 1..{option_count}. "
        "Reply with the best option index only in the form ANSWER=<n>."
    )
    if variant == "rotate":
        return (
            "You are solving a rotation / direction FunCaptcha. "
            "Pick the candidate that matches the required orientation.\n" + base
        )
    if variant == "character":
        return (
            "You are solving a character-path FunCaptcha. "
            "Pick the tile/path that moves the character correctly.\n" + base
        )
    return (
        "You are solving a sequence / matching FunCaptcha. "
        "Pick the candidate that matches the reference image.\n" + base
    )


def majority_vote(votes: list[VisionVote]) -> int | None:
    valid = [vote for vote in votes if isinstance(vote.answer, int) and vote.answer > 0]
    if not valid:
        return None
    counts = Counter(vote.answer for vote in valid)
    best_count = max(counts.values())
    candidates = sorted(
        [vote for vote in valid if counts[vote.answer] == best_count],
        key=lambda vote: (vote.priority, vote.provider_key),
    )
    return candidates[0].answer


def _bytes_to_b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _locator_png_bytes(locator: Any) -> bytes:
    raw = locator.screenshot(type="png")
    if isinstance(raw, (bytes, bytearray)):
        return bytes(raw)
    return b""


class VisionVotingArkoseStrategy(ArkoseStrategy):
    """Phase-3 foundation: frame capture, variant classification, multi-model vote.

    Full automation wiring into browser_register happens in phase 4.
    """

    def __init__(
        self,
        *,
        vision_providers: list[Any] | None = None,
        max_rounds: int = DEFAULT_MAX_ROUNDS,
        round_deadline_seconds: float = DEFAULT_ROUND_DEADLINE_SECONDS,
        skip_character_on_first_round: bool = True,
    ):
        self.vision_providers = list(vision_providers or [])
        self.max_rounds = max(int(max_rounds or DEFAULT_MAX_ROUNDS), 1)
        self.round_deadline_seconds = max(float(round_deadline_seconds or DEFAULT_ROUND_DEADLINE_SECONDS), 5.0)
        self.skip_character_on_first_round = bool(skip_character_on_first_round)

    def solve(
        self,
        page: Any,
        *,
        log_fn: Callable[[str], None],
        executor_type: str = "headed",
    ) -> ArkoseSolveResult:
        if not self.vision_providers:
            return ArkoseSolveResult(
                status="failed",
                error_code="github.captcha_failed",
                message="no_vision_providers",
            )

        if is_challenge_passed(page):
            return ArkoseSolveResult(status="solved", message="already_passed")

        click_visual_puzzle(page, log_fn=log_fn)
        frame = wait_for_game_ready(page)
        if frame is None and is_challenge_passed(page):
            return ArkoseSolveResult(status="solved", message="passed_during_wait")
        if frame is None:
            return ArkoseSolveResult(
                status="failed",
                error_code="github.captcha_not_loaded",
                message="game_frame_missing",
            )

        artifacts: list[dict[str, Any]] = []
        for round_index in range(self.max_rounds):
            if is_challenge_passed(page):
                return ArkoseSolveResult(status="solved", rounds=round_index, message="frame_gone")

            round_data = self._solve_round(page, frame, round_index=round_index, log_fn=log_fn)
            artifacts.append(
                {
                    "round": round_index,
                    "variant": round_data.variant,
                    "selected_answer": round_data.selected_answer,
                    "votes": [
                        {
                            "provider_key": vote.provider_key,
                            "priority": vote.priority,
                            "answer": vote.answer,
                            "error": vote.error,
                        }
                        for vote in round_data.votes
                    ],
                }
            )

            if round_index == 0 and self.skip_character_on_first_round and round_data.variant == "character":
                return ArkoseSolveResult(
                    status="retry_session",
                    variant="character",
                    rounds=1,
                    error_code="github.captcha_variant_skipped",
                    message="character_variant_skipped",
                    artifacts={"rounds": artifacts},
                )

            if round_data.selected_answer is None:
                return ArkoseSolveResult(
                    status="failed",
                    variant=round_data.variant,
                    rounds=round_index + 1,
                    error_code="github.captcha_failed",
                    message="no_valid_votes",
                    artifacts={"rounds": artifacts},
                )

            if not self._select_option(frame, round_data.selected_answer, log_fn=log_fn):
                return ArkoseSolveResult(
                    status="failed",
                    variant=round_data.variant,
                    rounds=round_index + 1,
                    selected_answer=round_data.selected_answer,
                    error_code="github.captcha_failed",
                    message="option_click_failed",
                    artifacts={"rounds": artifacts},
                )

            # Allow Arkose to advance / close.
            time.sleep(1.2)
            if is_challenge_passed(page):
                return ArkoseSolveResult(
                    status="solved",
                    variant=round_data.variant,
                    rounds=round_index + 1,
                    selected_answer=round_data.selected_answer,
                    artifacts={"rounds": artifacts},
                )
            # Refresh frame handle in case DOM remounted.
            frame = wait_for_game_ready(page, timeout_seconds=8) or frame

        return ArkoseSolveResult(
            status="timeout",
            rounds=self.max_rounds,
            error_code="github.captcha_timeout",
            message="max_rounds_exceeded",
            artifacts={"rounds": artifacts},
        )

    def _solve_round(self, page: Any, frame: Any, *, round_index: int, log_fn: Callable[[str], None]) -> RoundArtifacts:
        challenge_text = read_challenge_text(frame)
        variant = classify_variant(challenge_text)
        log_fn(f"Arkose round {round_index + 1}: variant={variant}")

        reference_b64 = ""
        option_images: list[str] = []
        try:
            key = frame.locator(".key-frame-image").first
            if key.count() > 0:
                reference_b64 = _bytes_to_b64(enhance_local_png(_locator_png_bytes(key)))
        except Exception:
            reference_b64 = ""

        try:
            answers = frame.locator(".answer-frame img, .answer-frame canvas")
            count = answers.count()
            for index in range(count):
                try:
                    raw = _locator_png_bytes(answers.nth(index))
                    if raw:
                        option_images.append(_bytes_to_b64(enhance_local_png(raw)))
                except Exception:
                    continue
        except Exception:
            option_images = []

        if not option_images:
            # Some themes only expose one visible candidate at a time; capture current answer stage.
            try:
                stage = frame.locator(".answer-frame, .challenge-container, body").first
                raw = _locator_png_bytes(stage)
                if raw:
                    option_images.append(_bytes_to_b64(enhance_local_png(raw)))
            except Exception:
                pass

        grid_b64 = ""
        try:
            raw_options = [base64.b64decode(item) for item in option_images]
            grid_b64 = _bytes_to_b64(stitch_options_grid(raw_options))
        except Exception:
            grid_b64 = ""

        prompt = _prompt_for_variant(variant, challenge_text, len(option_images) or 1)
        images = []
        if reference_b64:
            images.append(reference_b64)
        if grid_b64:
            images.append(grid_b64)
        elif option_images:
            images.extend(option_images)

        votes = self._vote_all(prompt=prompt, images=images)
        selected = majority_vote(votes)
        log_fn(
            "Arkose votes: "
            + ", ".join(
                f"{vote.provider_key}={vote.answer if vote.answer is not None else vote.error or 'none'}"
                for vote in votes
            )
        )
        return RoundArtifacts(
            variant=variant,
            challenge_text=challenge_text,
            reference_b64=reference_b64,
            option_images=option_images,
            grid_b64=grid_b64,
            votes=votes,
            selected_answer=selected,
        )

    def _vote_all(self, *, prompt: str, images: list[str]) -> list[VisionVote]:
        if not self.vision_providers:
            return []

        def _call(provider: Any) -> VisionVote:
            started = time.time()
            timeout = min(self.round_deadline_seconds, float(getattr(provider, "timeout", 30) or 30))
            try:
                result = provider.answer_images(prompt=prompt, images=images, timeout=timeout)
            except Exception as exc:
                return VisionVote(
                    provider_key=str(getattr(provider, "provider_key", provider.__class__.__name__)),
                    priority=int(getattr(provider, "priority", 100) or 100),
                    answer=None,
                    error=str(exc),
                )
            elapsed = time.time() - started
            if elapsed > self.round_deadline_seconds:
                return VisionVote(
                    provider_key=str(getattr(provider, "provider_key", provider.__class__.__name__)),
                    priority=int(getattr(provider, "priority", 100) or 100),
                    answer=None,
                    raw=str((result or {}).get("raw") or ""),
                    error="deadline_exceeded",
                )
            return VisionVote(
                provider_key=str(getattr(provider, "provider_key", provider.__class__.__name__)),
                priority=int(getattr(provider, "priority", 100) or 100),
                answer=(result or {}).get("answer"),
                raw=str((result or {}).get("raw") or ""),
                error=str((result or {}).get("error") or ""),
            )

        votes: list[VisionVote] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(len(self.vision_providers), 1)) as pool:
            futures = [pool.submit(_call, provider) for provider in self.vision_providers]
            try:
                for future in concurrent.futures.as_completed(futures, timeout=self.round_deadline_seconds + 1):
                    votes.append(future.result())
            except concurrent.futures.TimeoutError:
                for future in futures:
                    if future.done():
                        try:
                            votes.append(future.result())
                        except Exception as exc:
                            votes.append(
                                VisionVote(provider_key="unknown", priority=999, answer=None, error=str(exc))
                            )
                    else:
                        future.cancel()
                        votes.append(VisionVote(provider_key="unknown", priority=999, answer=None, error="timeout"))
        return votes

    def _select_option(self, frame: Any, answer: int, *, log_fn: Callable[[str], None]) -> bool:
        index = int(answer) - 1
        if index < 0:
            return False
        try:
            answers = frame.locator(".answer-frame img, .answer-frame canvas, .answer-frame button, .answer-frame")
            if answers.count() > index:
                target = answers.nth(index)
                target.click(timeout=3000)
                log_fn(f"Selected Arkose option {answer}")
                # Prefer explicit submit when present.
                try:
                    submit = frame.locator('button:has-text("Submit"), button:has-text("submit")').first
                    if submit.count() > 0 and submit.is_visible():
                        submit.click(timeout=2000)
                except Exception:
                    pass
                return True
        except Exception:
            return False
        return False
