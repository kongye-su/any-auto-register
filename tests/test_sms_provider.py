"""SMS provider unit tests."""
from __future__ import annotations

from threading import Lock

import pytest

from providers.sms.base import BaseSmsProvider, ManagedSmsProvider, PhoneCallbackController, SmsActivation
from app.providers.provider_factory import create_sms_driver
from providers.sms import herosms as sms_module
from providers.sms.herosms import HeroSmsProvider
from providers.sms.smsbower import SmsBowerProvider
from providers.sms.sms_activate import SMS_ACTIVATE_COUNTRIES, SMS_ACTIVATE_SERVICES, SmsActivateProvider


class TestSmsActivateServiceMapping:
    def test_cursor_maps_to_ot(self):
        assert SMS_ACTIVATE_SERVICES["cursor"] == "ot"

    def test_chatgpt_maps_to_dr(self):
        assert SMS_ACTIVATE_SERVICES["chatgpt"] == "dr"

    def test_default_exists(self):
        assert "default" in SMS_ACTIVATE_SERVICES


class TestSmsActivateCountryMapping:
    def test_us_maps_to_187(self):
        assert SMS_ACTIVATE_COUNTRIES["us"] == "187"

    def test_ru_maps_to_0(self):
        assert SMS_ACTIVATE_COUNTRIES["ru"] == "0"

    def test_th_maps_to_52(self):
        assert SMS_ACTIVATE_COUNTRIES["th"] == "52"

    def test_default_exists(self):
        assert "default" in SMS_ACTIVATE_COUNTRIES


class TestSmsProviderTiers:
    def test_managed_and_basic_driver_inheritance(self):
        assert issubclass(HeroSmsProvider, ManagedSmsProvider)
        assert issubclass(SmsBowerProvider, ManagedSmsProvider)
        assert issubclass(SmsActivateProvider, BaseSmsProvider)
        assert not issubclass(SmsActivateProvider, ManagedSmsProvider)

    def test_basic_provider_does_not_require_managed_queries(self):
        class BasicProvider(BaseSmsProvider):
            def get_number(self, *, service: str, country: str = "") -> SmsActivation:
                return SmsActivation(activation_id="1", phone_number="+1000")

            def get_code(self, activation_id: str, *, timeout: int = 120) -> str:
                return "123456"

            def cancel(self, activation_id: str) -> bool:
                return True

        provider = BasicProvider()
        for name in (
            "api_key", "default_service", "default_country", "get_balance",
            "get_countries", "get_services", "get_prices", "get_top_countries",
            "get_best_country",
        ):
            assert not hasattr(provider, name)

    def test_managed_provider_requires_all_catalog_queries(self):
        class IncompleteManagedProvider(ManagedSmsProvider):
            def get_number(self, *, service: str, country: str = "") -> SmsActivation:
                return SmsActivation(activation_id="1", phone_number="+1000")

            def get_code(self, activation_id: str, *, timeout: int = 120) -> str:
                return "123456"

            def cancel(self, activation_id: str) -> bool:
                return True

        with pytest.raises(TypeError):
            IncompleteManagedProvider()

    def test_settings_factory_rejects_basic_provider(self, monkeypatch):
        import app.providers.sms as sms_service_module

        class BasicProvider(BaseSmsProvider):
            def get_number(self, *, service: str, country: str = "") -> SmsActivation:
                return SmsActivation(activation_id="1", phone_number="+1000")

            def get_code(self, activation_id: str, *, timeout: int = 120) -> str:
                return "123456"

            def cancel(self, activation_id: str) -> bool:
                return True

        monkeypatch.setattr(sms_service_module, "create_sms_driver", lambda *_: BasicProvider())

        with pytest.raises(TypeError, match="does not support settings-page status queries"):
            sms_service_module.create_provider("herosms")


class TestCreateSmsDriver:
    def test_sms_activate(self):
        provider = create_sms_driver("sms_activate_api", {"sms_activate_api_key": "test123"})
        assert isinstance(provider, SmsActivateProvider)
        assert provider.api_key == "test123"

    def test_herosms(self):
        provider = create_sms_driver("herosms_api", {"herosms_api_key": "hero123"})
        assert isinstance(provider, HeroSmsProvider)
        assert provider.api_key == "hero123"
        assert provider.default_service == "dr"
        assert provider.default_country == "187"

    def test_herosms_reuse_flag_parses_string_false(self):
        provider = create_sms_driver(
            "herosms_api",
            {
                "herosms_api_key": "hero123",
                "register_reuse_phone_to_max": "false",
            },
        )
        assert isinstance(provider, HeroSmsProvider)
        assert provider.reuse_phone_to_max is False

    def test_unknown_provider(self):
        with pytest.raises(ValueError, match="未注册"):
            create_sms_driver("unknown", {})


class TestPhoneCallbackController:
    def test_provider_is_created_lazily_and_cleanup_cancels_pending_activation(self):
        events = []
        logs = []

        class FakeProvider(SmsActivateProvider):
            def get_number(self, *, service: str, country: str = ""):
                events.append(("get_number", service, country))
                return SmsActivation(activation_id="act_1", phone_number="+15551234567")

            def get_code(self, activation_id: str, *, timeout: int = 120) -> str:
                events.append(("get_code", activation_id, timeout))
                return ""

            def cancel(self, activation_id: str) -> bool:
                events.append(("cancel", activation_id))
                return True

            def report_success(self, activation_id: str) -> bool:
                events.append(("report_success", activation_id))
                return True

        def create_provider():
            events.append(("create_provider",))
            return FakeProvider("fixture-api-key")

        callback = PhoneCallbackController(
            "sms_activate_api",
            provider_factory=create_provider,
            service="chatgpt",
            country="us",
            log_fn=logs.append,
        )

        assert events == []
        assert callback() == "+15551234567"
        callback.cleanup()
        assert events[:2] == [("create_provider",), ("get_number", "chatgpt", "us")]
        assert ("cancel", "act_1") in events
        assert any("准备租用手机号" in item for item in logs)
        assert any("已成功租到号码" in item for item in logs)
        assert any("已释放未使用号码" in item for item in logs)

    def test_cleanup_does_not_cancel_after_success(self):
        events = []
        logs = []

        class FakeProvider(SmsActivateProvider):
            def get_number(self, *, service: str, country: str = ""):
                events.append(("get_number", service, country))
                return SmsActivation(activation_id="act_2", phone_number="+15557654321")

            def get_code(self, activation_id: str, *, timeout: int = 120) -> str:
                events.append(("get_code", activation_id, timeout))
                return "123456"

            def cancel(self, activation_id: str) -> bool:
                events.append(("cancel", activation_id))
                return True

            def report_success(self, activation_id: str) -> bool:
                events.append(("report_success", activation_id))
                return True

        callback = PhoneCallbackController(
            "sms_activate_api",
            provider_factory=lambda: FakeProvider("fixture-api-key"),
            service="chatgpt",
            log_fn=logs.append,
        )

        assert callback() == "+15557654321"
        assert callback() == "123456"
        callback.cleanup()
        assert ("report_success", "act_2") in events
        assert ("cancel", "act_2") not in events
        assert any("等待短信验证码" in item for item in logs)
        assert any("短信验证成功" in item for item in logs)

    def test_deferred_success_provider_reports_on_cleanup_for_legacy_callers(self):
        events = []

        class FakeProvider(SmsActivateProvider):
            auto_report_success_on_code = False

            def get_number(self, *, service: str, country: str = ""):
                events.append(("get_number", service, country))
                return SmsActivation(activation_id="act_deferred", phone_number="+15550001111")

            def get_code(self, activation_id: str, *, timeout: int = 120) -> str:
                events.append(("get_code", activation_id, timeout))
                return "111222"

            def cancel(self, activation_id: str) -> bool:
                events.append(("cancel", activation_id))
                return True

            def report_success(self, activation_id: str) -> bool:
                events.append(("report_success", activation_id))
                return True

        callback = PhoneCallbackController(
            "herosms_api",
            provider_factory=lambda: FakeProvider("fixture-api-key"),
            service="cursor",
        )

        assert callback() == "+15550001111"
        assert callback() == "111222"
        callback.cleanup()
        assert ("report_success", "act_deferred") in events
        assert ("cancel", "act_deferred") not in events

    def test_first_number_fetch_failure_does_not_poison_future_retries(self):
        events = []

        class FakeProvider(SmsActivateProvider):
            def __init__(self):
                self.calls = 0

            def get_number(self, *, service: str, country: str = ""):
                self.calls += 1
                events.append(("get_number", self.calls, service, country))
                if self.calls == 1:
                    raise RuntimeError("temporary failure")
                return SmsActivation(activation_id="act_retry", phone_number="+66123456789")

            def get_code(self, activation_id: str, *, timeout: int = 120) -> str:
                events.append(("get_code", activation_id, timeout))
                return "654321"

            def cancel(self, activation_id: str) -> bool:
                events.append(("cancel", activation_id))
                return True

            def report_success(self, activation_id: str) -> bool:
                events.append(("report_success", activation_id))
                return True

        provider = FakeProvider()
        callback = PhoneCallbackController(
            "sms_activate_api",
            provider_factory=lambda: provider,
            service="chatgpt",
            country="th",
        )

        with pytest.raises(RuntimeError, match="temporary failure"):
            callback()

        assert callback() == "+66123456789"
        assert callback() == "654321"
        callback.cleanup()
        assert ("report_success", "act_retry") in events

    def test_herosms_number_fetch_failure_releases_verify_lock(self, monkeypatch):
        lock = Lock()
        monkeypatch.setattr(sms_module, "_HERO_SMS_VERIFY_LOCK", lock)

        class FakeProvider(HeroSmsProvider):
            def get_number(self, *, service: str, country: str = ""):
                assert lock.locked()
                raise RuntimeError("temporary failure")

        callback = PhoneCallbackController(
            "herosms_api",
            provider_factory=lambda: FakeProvider("fixture-api-key"),
            service="chatgpt",
        )

        with pytest.raises(RuntimeError, match="temporary failure"):
            callback()

        assert not lock.locked()
        callback.cleanup()

    def test_mark_send_succeeded_delegates_to_provider(self):
        events = []

        class FakeProvider(SmsActivateProvider):
            def get_number(self, *, service: str, country: str = ""):
                return SmsActivation(activation_id="act_sent", phone_number="+15551234567")

            def mark_send_succeeded(self, activation_id: str) -> None:
                events.append(("mark_send_succeeded", activation_id))

            def cancel(self, activation_id: str) -> bool:
                events.append(("cancel", activation_id))
                return True

        callback = PhoneCallbackController(
            "herosms_api",
            provider_factory=lambda: FakeProvider("fixture-api-key"),
            service="chatgpt",
        )

        assert callback() == "+15551234567"
        callback.mark_send_succeeded()
        callback.cleanup()
        assert ("mark_send_succeeded", "act_sent") in events


@pytest.mark.parametrize("driver", ["herosms", "smsbower"])
def test_auto_country_rental_retries_default_country(driver, monkeypatch):
    provider = create_sms_driver(f"{driver}_api", {
        f"{driver}_auto_country": "true",
        f"{driver}_auto_country_min_stock": "25",
        f"{driver}_auto_country_max_price": "0.5",
        "sms_country": "187",
    })
    attempts = []

    def choose_country(*, service, min_stock, max_price):
        assert (service, min_stock, max_price) == ("dr", 25, 0.5)
        return "52"

    def rent(*, service, country):
        attempts.append(country)
        if country == "52":
            raise RuntimeError("out of stock")
        return SmsActivation(activation_id="fixture", phone_number="+15551234567")

    monkeypatch.setattr(provider, "get_best_country", choose_country)
    monkeypatch.setattr(provider, "get_number", rent)
    monkeypatch.setattr(provider, "cancel", lambda _: True)
    callback = PhoneCallbackController(f"{driver}_api", provider_factory=lambda: provider, service="dr")
    try:
        assert callback() == "+15551234567"
        assert attempts == ["52", "187"]
    finally:
        callback.cleanup()


class TestSmsActivateProviderCountryResolution:
    def test_get_number_accepts_numeric_country_id(self, monkeypatch):
        captured = {}

        def fake_request(self, action: str, **params):
            captured["action"] = action
            captured["params"] = params
            return "NO_NUMBERS"

        monkeypatch.setattr(SmsActivateProvider, "_request", fake_request)
        provider = SmsActivateProvider("test123", default_country="ru")

        with pytest.raises(RuntimeError, match="NO_NUMBERS|无可用号码"):
            provider.get_number(service="chatgpt", country="52")

        assert captured["action"] == "getNumber"
        assert captured["params"]["country"] == "52"


class TestHeroSmsProvider:
    def test_get_number_uses_v2_json(self, monkeypatch, tmp_path):
        monkeypatch.setattr(sms_module, "hero_sms_cache_file", lambda: tmp_path / ".herosms_phone_cache.json")
        monkeypatch.setattr(sms_module, "_HERO_SMS_CACHE", None)
        calls = []

        class FakeResp:
            text = '{"activationId":"act_1","phoneNumber":"5551234","countryPhoneCode":"1","activationCost":"0.6"}'

            def raise_for_status(self):
                return None

            def json(self):
                return {"activationId": "act_1", "phoneNumber": "5551234", "countryPhoneCode": "1", "activationCost": "0.6"}

        def fake_get(url, params, timeout=30, proxies=None):
            calls.append(params)
            return FakeResp()

        monkeypatch.setattr("providers.sms.herosms.requests.get", fake_get)
        provider = HeroSmsProvider("hero123")
        activation = provider.get_number(service="chatgpt", country="187")

        assert activation.activation_id == "act_1"
        assert activation.phone_number == "+15551234"
        assert calls[0]["action"] == "getNumberV2"

    def test_get_number_falls_back_to_v1_text(self, monkeypatch, tmp_path):
        monkeypatch.setattr(sms_module, "hero_sms_cache_file", lambda: tmp_path / ".herosms_phone_cache.json")
        monkeypatch.setattr(sms_module, "_HERO_SMS_CACHE", None)
        calls = []

        class FakeResp:
            def __init__(self, text):
                self.text = text

            def raise_for_status(self):
                return None

            def json(self):
                raise ValueError("not json")

        def fake_get(url, params, timeout=30, proxies=None):
            calls.append(params["action"])
            if params["action"] == "getNumberV2":
                return FakeResp("BAD")
            return FakeResp("ACCESS_NUMBER:act_2:15557654321")

        monkeypatch.setattr("providers.sms.herosms.requests.get", fake_get)
        provider = HeroSmsProvider("hero123")
        activation = provider.get_number(service="chatgpt", country="187")

        assert activation.activation_id == "act_2"
        assert activation.phone_number == "+15557654321"
        assert calls == ["getNumberV2", "getNumber"]

    def test_get_code_skips_attempted_sms_event(self, monkeypatch, tmp_path):
        monkeypatch.setattr(sms_module, "hero_sms_cache_file", lambda: tmp_path / ".herosms_phone_cache.json")
        monkeypatch.setattr(sms_module, "_HERO_SMS_CACHE", {
            "api_key_hash": sms_module._hash_secret("hero123"),
            "service": "dr",
            "country": "187",
            "activation_id": "act_3",
            "phone_number": "+15550000000",
            "acquired_at": sms_module.time.time(),
            "use_count": 0,
            "used_codes": set(),
            "attempted_sms_keys": set(),
            "reuse_stopped": False,
        })
        provider = HeroSmsProvider("hero123")
        first = {"status": "ok", "code": "111111", "sms_key": "sms_1", "allow_same_code": True}
        second = {"status": "ok", "code": "222222", "sms_key": "sms_2", "allow_same_code": True}
        results = [first, second]

        monkeypatch.setattr(provider, "get_status_v2", lambda activation_id: results.pop(0))
        monkeypatch.setattr(provider, "get_status", lambda activation_id: {"status": "wait_code"})
        monkeypatch.setattr(provider, "get_active_activations", lambda: [])
        monkeypatch.setattr(provider, "request_resend_sms", lambda activation_id: True)

        assert provider.get_code("act_3", timeout=1) == "111111"
        provider.mark_code_failed("act_3", "invalid otp")
        assert provider.get_code("act_3", timeout=1) == "222222"

    def test_mark_send_succeeded_sets_sms_sent_status(self, monkeypatch):
        calls = []
        provider = HeroSmsProvider("hero123")
        monkeypatch.setattr(provider, "set_status", lambda activation_id, status: calls.append((activation_id, status)) or "ACCESS_READY")

        provider.mark_send_succeeded("act_4")

        assert calls == [("act_4", 1)]

    def test_mark_code_failed_triggers_openai_and_herosms_resend(self, monkeypatch, tmp_path):
        monkeypatch.setattr(sms_module, "hero_sms_cache_file", lambda: tmp_path / ".herosms_phone_cache.json")
        monkeypatch.setattr(sms_module, "_HERO_SMS_CACHE", {
            "api_key_hash": sms_module._hash_secret("hero123"),
            "service": "dr",
            "country": "187",
            "activation_id": "act_5",
            "phone_number": "+15550000000",
            "acquired_at": sms_module.time.time(),
            "use_count": 0,
            "used_codes": set(),
            "attempted_sms_keys": set(),
            "reuse_stopped": False,
        })
        events = []
        provider = HeroSmsProvider("hero123")
        provider.last_code_result = {"code": "333333", "sms_key": "sms_3"}
        provider.set_resend_callback(lambda: events.append(("openai_resend",)))
        monkeypatch.setattr(provider, "request_resend_sms", lambda activation_id: events.append(("hero_resend", activation_id)) or True)

        provider.mark_code_failed("act_5", "invalid otp")

        assert ("openai_resend",) in events
        assert ("hero_resend", "act_5") in events
        assert "333333" in sms_module._HERO_SMS_CACHE["used_codes"]
        assert "sms_3" in sms_module._HERO_SMS_CACHE["attempted_sms_keys"]

    def test_report_success_finishes_activation_when_reuse_disabled(self, monkeypatch, tmp_path):
        monkeypatch.setattr(sms_module, "hero_sms_cache_file", lambda: tmp_path / ".herosms_phone_cache.json")
        monkeypatch.setattr(sms_module, "_HERO_SMS_CACHE", {
            "api_key_hash": sms_module._hash_secret("hero123"),
            "service": "dr",
            "country": "187",
            "activation_id": "act_6",
            "phone_number": "+15550000000",
            "acquired_at": sms_module.time.time(),
            "use_count": 0,
            "used_codes": set(),
            "attempted_sms_keys": set(),
            "reuse_stopped": False,
        })
        events = []
        provider = HeroSmsProvider("hero123", reuse_phone_to_max=False)
        provider.last_code_result = {"code": "444444", "sms_key": "sms_4"}
        monkeypatch.setattr(provider, "finish_activation", lambda activation_id: events.append(("finish", activation_id)) or True)

        assert provider.report_success("act_6") is True

        assert events == [("finish", "act_6")]
        assert sms_module._HERO_SMS_CACHE is None


class TestSmsActivation:
    def test_dataclass(self):
        a = SmsActivation(activation_id="123", phone_number="+79001234567")
        assert a.activation_id == "123"
        assert a.phone_number == "+79001234567"
        assert a.country == ""

    def test_with_country(self):
        a = SmsActivation(activation_id="1", phone_number="+1555", country="us")
        assert a.country == "us"
