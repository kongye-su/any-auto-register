from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.base_vision import list_enabled_vision_providers
from platforms.github.arkose.frame_detector import classify_variant, find_game_frame, is_challenge_passed
from platforms.github.arkose.vision_voting import VisionVote, VisionVotingArkoseStrategy, majority_vote
from providers.registry import get_provider_class, load_all
from providers.vision.openai_compatible import OpenAICompatibleVision, parse_vision_answer


def test_vision_provider_registered():
    load_all()
    cls = get_provider_class("vision", "openai_compatible_vision")
    assert cls is OpenAICompatibleVision


def test_parse_vision_answer_variants():
    assert parse_vision_answer("I think the match is option 3\nANSWER=3") == 3
    assert parse_vision_answer("choice: 2") == 2
    assert parse_vision_answer("no useful content") is None


def test_openai_compatible_from_config_and_request(monkeypatch):
    provider = OpenAICompatibleVision.from_config(
        {
            "vision_base_url": "https://example.com/v1",
            "vision_api_key": "secret",
            "vision_model": "gpt-test",
            "vision_priority": "10",
            "vision_timeout": "12",
        }
    )
    assert provider.priority == 10
    assert provider.model == "gpt-test"

    class FakeResponse:
        def json(self):
            return {"choices": [{"message": {"content": "ANSWER=2"}}]}

    def fake_request(func, url, **kwargs):
        assert url.endswith("/chat/completions")
        assert kwargs["headers"]["Authorization"] == "Bearer secret"
        assert kwargs["json"]["model"] == "gpt-test"
        return FakeResponse()

    monkeypatch.setattr("providers.vision.openai_compatible.insecure_request", fake_request)
    result = provider.answer_images(prompt="pick", images=["aaa"], timeout=5)
    assert result["answer"] == 2
    assert result["error"] == ""


def test_classify_variant_and_majority_vote():
    assert classify_variant("Move the character to the correct path") == "character"
    assert classify_variant("Rotate the icon to the correct direction") == "rotate"
    assert classify_variant("Pick the matching icon") == "sequence"

    votes = [
        VisionVote("a", 50, 2),
        VisionVote("b", 10, 3),
        VisionVote("c", 20, 2),
        VisionVote("d", 1, None, error="timeout"),
    ]
    assert majority_vote(votes) == 2

    # tie broken by priority
    tie_votes = [VisionVote("high", 1, 4), VisionVote("low", 9, 5), VisionVote("mid", 5, 5)]
    # counts: 4->1, 5->2 so 5 wins by majority
    assert majority_vote(tie_votes) == 5
    tie_votes = [VisionVote("high", 1, 4), VisionVote("low", 9, 5)]
    assert majority_vote(tie_votes) == 4


def test_find_game_frame_prefers_index_html():
    page = SimpleNamespace(
        frames=[
            SimpleNamespace(url="https://client-api.arkoselabs.com/enforcement", name="", query_selector=lambda s: None),
            SimpleNamespace(url="https://client-api.arkoselabs.com/fc/assets/index.html", name="game", query_selector=lambda s: object()),
        ]
    )
    frame = find_game_frame(page)
    assert "index.html" in frame.url


def test_character_first_round_returns_retry_session():
    class DummyProvider:
        provider_key = "p1"
        priority = 1
        timeout = 5

        def answer_images(self, **kwargs):
            return {"answer": 1, "raw": "ANSWER=1", "error": ""}

    class Frame:
        def query_selector(self, selector):
            return object()

        def locator(self, selector):
            return SimpleNamespace(
                count=lambda: 1,
                first=SimpleNamespace(
                    count=lambda: 1,
                    screenshot=lambda **kwargs: b"png",
                    is_visible=lambda: True,
                    click=lambda **kwargs: None,
                    inner_text=lambda timeout=0: "Move the character across the tiles",
                ),
                nth=lambda index: SimpleNamespace(screenshot=lambda **kwargs: b"png", click=lambda **kwargs: None),
            )

        def content(self):
            return "Move the character across the tiles"

    frame = Frame()
    page = SimpleNamespace(
        frames=[SimpleNamespace(url="https://octocaptcha.com/index.html", name="game", query_selector=lambda s: object())],
        query_selector=lambda s: None,
        locator=lambda s: SimpleNamespace(count=lambda: 0, first=SimpleNamespace(count=lambda: 0, is_visible=lambda: False)),
        url="https://github.com/signup",
    )

    strategy = VisionVotingArkoseStrategy(vision_providers=[DummyProvider()], max_rounds=3)
    # Monkeypatch wait/find helpers used inside solve via method overrides
    strategy._solve_round = lambda page, frame, round_index, log_fn: type("R", (), {
        "variant": "character",
        "challenge_text": "Move the character",
        "reference_b64": "",
        "option_images": [],
        "grid_b64": "",
        "votes": [VisionVote("p1", 1, 1)],
        "selected_answer": 1,
    })()

    # Bypass browser waits by patching module functions
    import platforms.github.arkose.vision_voting as vv

    monkey_page_passed = {"n": 0}

    def fake_passed(page):
        return False

    def fake_wait(page, timeout_seconds=25.0):
        return frame

    def fake_click(page, log_fn=None):
        return True

    original_passed = vv.is_challenge_passed
    original_wait = vv.wait_for_game_ready
    original_click = vv.click_visual_puzzle
    vv.is_challenge_passed = fake_passed
    vv.wait_for_game_ready = fake_wait
    vv.click_visual_puzzle = fake_click
    try:
        result = strategy.solve(page, log_fn=lambda m: None, executor_type="headless")
    finally:
        vv.is_challenge_passed = original_passed
        vv.wait_for_game_ready = original_wait
        vv.click_visual_puzzle = original_click

    assert result.status == "retry_session"
    assert result.variant == "character"
    assert result.error_code == "github.captcha_variant_skipped"


def test_list_enabled_vision_providers_skips_incomplete(monkeypatch):
    class Setting:
        def __init__(self, key):
            self.provider_key = key

    class Repo:
        def list_enabled(self, provider_type):
            assert provider_type == "vision"
            return [Setting("good"), Setting("bad")]

    monkeypatch.setattr("infrastructure.provider_settings_repository.ProviderSettingsRepository", lambda: Repo())
    monkeypatch.setattr("core.base_vision.has_vision_configured", lambda key, extra=None: key == "good")

    class Dummy(OpenAICompatibleVision):
        @classmethod
        def from_config(cls, config):
            return cls(base_url="https://x", api_key="k", model="m", priority=3, provider_key="good")

    monkeypatch.setattr("core.base_vision.create_vision_provider", lambda key, extra=None: Dummy.from_config({}))
    providers = list_enabled_vision_providers()
    assert len(providers) == 1
    assert providers[0].provider_key == "good"
