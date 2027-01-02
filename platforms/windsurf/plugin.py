"""Windsurf 平台插件。"""
from __future__ import annotations

import re

from platforms.registration import RegistrationEnvProtocol, RegistrationResult
from core.schemas import Account, AccountStatus
from platforms.base import BasePlatform
from platforms.operations import ActionResult, ActionSpec, CheckResult, PlatformEnvProtocol, build_account_overview
from platforms import register
from platforms.windsurf.core import load_windsurf_account_state


def _status_from_overview(overview: dict) -> AccountStatus:
    plan_state = str((overview or {}).get("plan_state") or "").strip().lower()
    if plan_state == "subscribed":
        return AccountStatus.SUBSCRIBED
    if plan_state == "trial":
        return AccountStatus.TRIAL
    if plan_state == "free":
        return AccountStatus.REGISTERED
    if plan_state == "expired":
        return AccountStatus.EXPIRED
    return AccountStatus.REGISTERED


def _default_name(email: str) -> str:
    local = (email or "").split("@", 1)[0].strip()
    cleaned = "".join(ch if ch.isalpha() else " " for ch in local).strip()
    if cleaned:
        return " ".join(part.capitalize() for part in cleaned.split()[:2])
    return "Windsurf User"


@register
class WindsurfPlatform(BasePlatform):
    name = "windsurf"
    display_name = "Windsurf"
    version = "1.0.0"
    allowed_plans = ("unknown",)
    supported_executors = ["protocol", "headless", "headed"]
    supported_identity_modes = ["mailbox"]
    protocol_captcha_order = ("2captcha", "capsolver", "auto")

    def _map_windsurf_result(self, result: dict) -> RegistrationResult:
        overview = dict(result.get("account_overview") or {})
        return RegistrationResult(
            email=result["email"],
            password=result.get("password", ""),
            user_id=result.get("user_id", ""),
            token=result.get("session_token", ""),
            status=_status_from_overview(overview),
            extra={
                "name": result.get("name", ""),
                "auth_token": result.get("auth_token", ""),
                "session_token": result.get("session_token", ""),
                "account_id": result.get("account_id", ""),
                "org_id": result.get("org_id", ""),
                "account_overview": overview,
                "state_summary": result.get("state_summary", {}),
            },
        )

    @staticmethod
    def _registration_otp_callback(env: RegistrationEnvProtocol):
        return env.otp_callback(
            keyword="Windsurf",
            code_pattern=r"\b(\d{6})\b",
            wait_message="等待 Windsurf 邮箱验证码...",
            timeout=env.timeout("otp_timeout", default=120),
        )

    def register_protocol(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        from platforms.windsurf.core import WindsurfClient

        otp_callback = self._registration_otp_callback(env)
        client = WindsurfClient(proxy=env.proxy, log_fn=env.log)
        email = env.email
        password = env.password or ""
        name = str(env.extra.get("name") or _default_name(email))
        if not otp_callback:
            raise RuntimeError("otp_callback is required")

        try:
            client.fetch_connections(email)
            client.check_user_login_method(email)
        except Exception as exc:
            env.log(f"Windsurf 注册预检失败，继续尝试邮箱验证码流程: {exc}")

        verification_token = client.start_email_signup(email)
        raw_code = str(otp_callback() or "")
        match = re.search(r"\b(\d{6})\b", raw_code)
        if not match:
            raise RuntimeError(f"无法从邮件内容中提取 Windsurf 6 位验证码: {raw_code[:200]}")
        code = match.group(1)
        env.log(f"获取 Windsurf 验证码: {code}")

        complete = client.complete_email_signup(
            email=email,
            verification_token=verification_token,
            code=code,
            password=password,
            name=name,
        )
        auth_token = str(complete.get("token") or "")
        auth = client.post_auth(auth_token)
        session_token = auth["session_token"]
        account_id = auth.get("account_id", "")
        org_id = auth.get("org_id", "")
        state = client.load_account_state(
            session_token=session_token,
            account_id=account_id,
            org_id=org_id,
            fallback_email=email,
        )
        summary = dict(state.get("summary") or {})
        overview = dict(summary.get("account_overview") or {})
        env.log(
            f"Windsurf 注册成功: {email} "
            f"plan={overview.get('plan_name', 'unknown')} "
            f"quota={overview.get('remaining_credits', '-')}"
        )
        return self._map_windsurf_result({
            "email": str(complete.get("email") or email),
            "password": password,
            "name": name,
            "user_id": str(complete.get("user_id") or (overview.get("remote_user") or {}).get("user_id") or ""),
            "auth_token": auth_token,
            "session_token": session_token,
            "account_id": account_id,
            "org_id": org_id,
            "account_overview": overview,
            "state_summary": summary,
        })

    def register_browser(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        from platforms.windsurf.browser_register import WindsurfBrowserRegister

        worker = WindsurfBrowserRegister(
            headless=env.headless,
            proxy=env.proxy,
            otp_callback=self._registration_otp_callback(env),
            log_fn=env.log,
        )
        result = worker.run(
            email=env.email,
            password=env.password or "",
            name=str(env.extra.get("name") or _default_name(env.email)),
        )
        return self._map_windsurf_result(result)

    def _load_state(self, account: Account, env: PlatformEnvProtocol) -> dict:
        return load_windsurf_account_state(account, proxy=env.proxy, log_fn=env.log)

    def check_valid(self, account: Account, env: PlatformEnvProtocol) -> CheckResult:
        try:
            state = self._load_state(account, env)
        except Exception:
            return CheckResult(valid=False)
        summary = dict(state.get("summary") or {})
        overview = dict(summary.get("account_overview") or {})
        return CheckResult(valid=bool(summary.get("valid")), overview=overview)

    def _generate_link_browser(self, account: Account, params: dict, env: PlatformEnvProtocol) -> ActionResult:
        if not str(account.password or "").strip():
            return ActionResult(ok=False, error="账号缺少 Windsurf 密码，无法执行浏览器自动化")

        turnstile_token = str(params.get("turnstile_token") or "").strip()
        if turnstile_token:
            env.log("使用提供的 Turnstile token 作为浏览器流程回退")
        else:
            env.log("未提供 Turnstile token，将在页面上自动过验证")
        headless_param = params.get("headless")
        if headless_param in (None, ""):
            headless = env.executor_type == "headless"
        else:
            headless = str(headless_param).strip().lower() not in {"0", "false", "no", "off", "not"}

        from platforms.windsurf.browser_register import generate_checkout_link_via_windsurf_ui

        result = generate_checkout_link_via_windsurf_ui(
            email=str(account.email or ""),
            password=str(account.password or ""),
            turnstile_token=turnstile_token,
            timeout=int(params.get("timeout") or 180),
            proxy=env.proxy,
            headless=headless,
            log_fn=env.log,
        )
        return ActionResult(ok=True, data={**result, "message": "Windsurf Pro Trial Stripe 链接已生成"})

    def _query_state(self, account: Account, params: dict, env: PlatformEnvProtocol) -> ActionResult:
        state = self._load_state(account, env)
        summary = dict(state.get("summary") or {})
        overview = dict(summary.get("account_overview") or {})
        data = {
            **summary,
            "account_overview": overview,
            "quota_note": "Windsurf quota from website application/proto interface; currently parsing Prompt Credits and Flow Action Credits limits and remaining percentages.",
        }
        return ActionResult(ok=True, data=data, plan=str(data.get("plan") or ""), overview=build_account_overview("windsurf", data))

    def _check_trial(self, account: Account, params: dict, env: PlatformEnvProtocol) -> ActionResult:
        from platforms.windsurf.core import WindsurfClient, extract_windsurf_account_context

        context = extract_windsurf_account_context(account)
        if not context["session_token"]:
            return ActionResult(ok=False, error="Account missing Windsurf session_token")
        client = WindsurfClient(proxy=env.proxy, log_fn=env.log)
        eligible = client.check_pro_trial_eligibility(
            context["session_token"],
            account_id=context["account_id"],
            org_id=context["org_id"],
        )
        return ActionResult(ok=True, data={"trial_eligible": eligible, "message": "Eligible" if eligible else "Not eligible"})

    def _generate_link(self, account: Account, params: dict, env: PlatformEnvProtocol) -> ActionResult:
        from platforms.windsurf.core import WINDSURF_TURNSTILE_SITEKEY, WINDSURF_BASE, WindsurfClient, extract_windsurf_account_context

        context = extract_windsurf_account_context(account)
        if not context["session_token"]:
            return ActionResult(ok=False, error="Account missing Windsurf session_token")

        turnstile_token = str(params.get("turnstile_token") or "").strip()
        if not turnstile_token:
            try:
                env.log("Auto-getting Windsurf Turnstile token...")
                turnstile_token = env.solve_turnstile(
                    f"{WINDSURF_BASE}/pricing",
                    WINDSURF_TURNSTILE_SITEKEY,
                )
            except Exception as exc:
                return ActionResult(
                    ok=False,
                    error=(
                        "Generating Windsurf Pro Trial link requires Turnstile token."
                        f"Auto-solve failed: {exc}."
                        "You can manually fill turnstile_token in action parameters, or use browser-assisted generation."
                    ),
                )

        client = WindsurfClient(proxy=env.proxy, log_fn=env.log)
        trial_eligible = False
        try:
            trial_eligible = client.check_pro_trial_eligibility(
                context["session_token"],
                account_id=context["account_id"],
                org_id=context["org_id"],
            )
        except Exception as exc:
            env.log(f"Windsurf trial eligibility check failed, continuing with link generation: {exc}")

        refreshed_auth: dict[str, str] = {}
        try:
            checkout = client.subscribe_to_plan(
                context["session_token"],
                account_id=context["account_id"],
                org_id=context["org_id"],
                turnstile_token=turnstile_token,
            )
        except RuntimeError as exc:
            if "HTTP 401" not in str(exc):
                raise
            env.log("Windsurf SubscribeToPlan returned 401, attempting session refresh...")
            # 1) Try auth_token refresh first
            if context.get("auth_token"):
                try:
                    refreshed_auth = client.post_auth(context["auth_token"])
                except Exception as re_exc:
                    env.log(f"auth_token refresh failed: {re_exc}")
            # 2) If auth_token also fails, re-login with password
            if not refreshed_auth.get("session_token") and str(getattr(account, 'password', '') or '').strip():
                env.log("auth_token refresh failed, attempting password re-login...")
                try:
                    refreshed_auth = client.login_with_password(
                        str(account.email or ""),
                        str(account.password),
                    )
                except Exception as login_exc:
                    env.log(f"Password login also failed: {login_exc}")
            if not refreshed_auth.get("session_token"):
                raise RuntimeError(f"Windsurf session refresh failed, original error: {exc}") from exc
            checkout = client.subscribe_to_plan(
                refreshed_auth["session_token"],
                account_id=refreshed_auth.get("account_id", "") or context["account_id"],
                org_id=refreshed_auth.get("org_id", "") or context["org_id"],
                turnstile_token=turnstile_token,
            )
        checkout_url = str(checkout.get("checkout_url") or "").strip()
        refreshed_credentials = {
            key: value
            for key, value in {
                "session_token": refreshed_auth.get("session_token", "") or context.get("session_token", ""),
                "account_id": refreshed_auth.get("account_id", "") or context.get("account_id", ""),
                "org_id": refreshed_auth.get("org_id", "") or context.get("org_id", ""),
                "auth_token": refreshed_auth.get("auth_token", "") or context.get("auth_token", ""),
            }.items()
            if value
        }
        return ActionResult(
            ok=True,
            data={
                "url": checkout_url,
                "cashier_url": checkout_url,
                "checkout_url": checkout_url,
                "payment_channel": "checkout",
                "trial_eligible": trial_eligible,
                "session_refreshed": bool(refreshed_auth),
                **refreshed_credentials,
                "message": "Windsurf Pro Trial Stripe link generated",
            },
            credentials=refreshed_credentials,
        )

    actions: tuple[ActionSpec, ...] = (
        ActionSpec("query_state", "查询账号状态/额度", _query_state, sync=True),
        ActionSpec("check_trial", "检查试用资格", _check_trial, sync=True),
        ActionSpec(
            "generate_link", "生成 Pro Trial 链接（自动打码）", _generate_link,
            params=[{"key": "turnstile_token", "label": "Turnstile Token（可空，自动打码）", "type": "text"}],
            sync=True, aliases=("generate_trial_link", "payment_link"),
        ),
        ActionSpec(
            "generate_link_browser", "生成 Pro Trial 链接（浏览器）", _generate_link_browser,
            params=[
                {"key": "turnstile_token", "label": "Turnstile Token（可空，自动打码）", "type": "text"},
                {"key": "timeout", "label": "等待秒数（默认 180）", "type": "number"},
                {"key": "headless", "label": "无头模式", "type": "text", "options": ["false", "true"]},
            ],
            aliases=("payment_link_browser",),
        ),
    )

    @classmethod
    def get_platform_capabilities(cls) -> list[str]:
        # The capabilities endpoint includes the aliases first in historical order.
        query_state, check_trial, link, browser = cls.actions
        return [*link.aliases, *browser.aliases, query_state.id, check_trial.id, link.id, browser.id]
