from __future__ import annotations

import unittest
import sys
import types
from unittest.mock import patch

camoufox_module = types.ModuleType("camoufox")
camoufox_sync_api = types.ModuleType("camoufox.sync_api")
camoufox_sync_api.Camoufox = object
sys.modules.setdefault("camoufox", camoufox_module)
sys.modules.setdefault("camoufox.sync_api", camoufox_sync_api)

from platforms.grok import browser_register


class FakeMouse:
    def __init__(self):
        self.actions = []

    def move(self, x, y):
        self.actions.append(("move", x, y))

    def click(self, x, y):
        self.actions.append(("click", x, y))


class FakePage:
    def __init__(self, evaluate_results=None, cookies=None):
        self.evaluate_results = list(evaluate_results or [])
        self.evaluate_calls = []
        self.cookies = list(cookies or [])
        self.waits = []
        self.mouse = FakeMouse()

    def evaluate(self, script, *args):
        self.evaluate_calls.append((script, args))
        if self.evaluate_results:
            return self.evaluate_results.pop(0)
        return None

    def wait_for_timeout(self, ms):
        self.waits.append(ms)


class FakeContext:
    def __init__(self, cookies):
        self._cookies = cookies

    def cookies(self):
        return list(self._cookies)


class FakeBrowser:
    def __init__(self, page):
        self.page = page

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def new_page(self):
        return self.page


class FakeBrowserPage:
    def __init__(self):
        self.init_scripts = []
        self.gotos = []

    def add_init_script(self, script):
        self.init_scripts.append(script)

    def goto(self, url, **kwargs):
        self.gotos.append((url, kwargs))

    def wait_for_load_state(self, *args, **kwargs):
        return None

    def wait_for_timeout(self, ms):
        return None


class GrokBrowserRegisterTests(unittest.TestCase):
    def test_submit_otp_strips_hyphen_and_uses_js(self):
        page = FakePage(evaluate_results=["filled-aggregate", "clicked"])

        self.assertEqual(
            browser_register._submit_otp(page, "ABC-123", log_fn=lambda message: None),
            "ABC123",
        )

        self.assertEqual(page.evaluate_calls[0][1], ("ABC123",))

    def test_fill_profile_uses_supplied_password(self):
        page = FakePage(evaluate_results=["ready-to-submit", "submitted"])

        profile = browser_register._fill_profile_and_submit(
            page,
            "Secret123!",
            log_fn=lambda message: None,
        )

        self.assertEqual(profile["password"], "Secret123!")
        self.assertEqual(page.evaluate_calls[0][1][0][2], "Secret123!")

    def test_fill_profile_submit_uses_real_mouse_for_submit_target(self):
        page = FakePage(
            evaluate_results=[
                "ready-to-submit",
                {
                    "state": "submit-target",
                    "x": 251,
                    "y": 484,
                    "text": "Complete sign up",
                },
            ]
        )

        with patch.object(browser_register.time, "time", side_effect=[0, 0, 121]):
            profile = browser_register._fill_profile_and_submit(
                page,
                "Secret123!",
                log_fn=lambda message: None,
            )

        self.assertEqual(profile["password"], "Secret123!")
        self.assertIn(("move", 251.0, 484.0), page.mouse.actions)
        self.assertIn(("click", 251.0, 484.0), page.mouse.actions)

    def test_wait_for_sso_retries_final_submit_before_cookie(self):
        page = FakePage(evaluate_results=["final-page-clicked-submit"])
        page.context = FakeContext([{"name": "sso", "value": "token-123"}])

        with patch.object(browser_register.time, "sleep", lambda seconds: None):
            cookies = browser_register._wait_for_cookies(
                page,
                ["sso"],
                timeout=10,
                log_fn=lambda message: None,
                retry_final_submit=True,
            )

        self.assertEqual(cookies["sso"], "token-123")
        self.assertTrue(page.evaluate_calls)

    def test_wait_for_sso_fails_fast_when_final_submit_stays_loading(self):
        page = FakePage(
            evaluate_results=[
                "final-page-loading:spinner",
                "final-page-loading:spinner",
            ],
        )
        page.context = FakeContext([{"name": "cf_clearance", "value": "ok"}])

        with (
            patch.object(browser_register.time, "time", side_effect=[0, 1, 3, 31, 32, 121]),
            patch.object(browser_register.time, "sleep", lambda seconds: None),
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "final-page-loading:spinner.*cf_clearance",
            ):
                browser_register._wait_for_cookies(
                    page,
                    ["sso"],
                    timeout=120,
                    log_fn=lambda message: None,
                    retry_final_submit=True,
                )

    def test_retry_final_signup_submit_uses_real_mouse_for_submit_target(self):
        page = FakePage(
            evaluate_results=[
                {
                    "state": "final-page-submit-target",
                    "x": 251,
                    "y": 484,
                    "text": "Complete sign up",
                }
            ]
        )

        state = browser_register._retry_final_signup_submit(page, log_fn=lambda message: None)

        self.assertEqual(state, "final-page-clicked-submit")
        self.assertIn(("move", 251.0, 484.0), page.mouse.actions)
        self.assertIn(("click", 251.0, 484.0), page.mouse.actions)

    def test_run_uses_current_email_password_and_otp_interfaces(self):
        page = FakeBrowserPage()
        events = []

        def fake_camoufox(**kwargs):
            events.append(("launch", kwargs))
            return FakeBrowser(page)

        def fake_submit_email(page_arg, email, **kwargs):
            events.append(("email", email))

        def fake_submit_otp(page_arg, code, **kwargs):
            events.append(("otp", code))
            return "ABC123"

        def fake_fill_profile(page_arg, password, **kwargs):
            events.append(("password", password))
            return {"password": password, "given_name": "Neo", "family_name": "Lin"}

        def fake_get_cookies(page_arg, names):
            if names == ["sso-rw"]:
                return {"sso-rw": "rw-token"}
            return {}

        with (
            patch.object(browser_register, "Camoufox", fake_camoufox),
            patch.object(browser_register, "_click_email_signup_button", lambda *args, **kwargs: True),
            patch.object(browser_register, "_submit_email", fake_submit_email),
            patch.object(browser_register, "_submit_otp", fake_submit_otp),
            patch.object(browser_register, "_fill_profile_and_submit", fake_fill_profile),
            patch.object(browser_register, "_wait_for_cookies", lambda *args, **kwargs: {"sso": "sso-token"}),
            patch.object(browser_register, "_get_cookies", fake_get_cookies),
        ):
            worker = browser_register.GrokBrowserRegister(
                headless=True,
                proxy="http://127.0.0.1:7890",
                otp_callback=lambda: "ABC-123",
                log_fn=lambda message: None,
            )
            result = worker.run("user@example.com", "Secret123!")

        self.assertEqual(result["email"], "user@example.com")
        self.assertEqual(result["password"], "Secret123!")
        self.assertEqual(result["sso"], "sso-token")
        self.assertEqual(result["sso_rw"], "rw-token")
        self.assertIn(("email", "user@example.com"), events)
        self.assertIn(("otp", "ABC-123"), events)
        self.assertIn(("password", "Secret123!"), events)
        self.assertEqual(page.gotos[0][0], "https://accounts.x.ai/sign-up?redirect=grok-com")


if __name__ == "__main__":
    unittest.main()
