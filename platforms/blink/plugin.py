"""blink.new 平台插件"""
import re
from typing import Any

from core.schemas import Account, AccountStatus
from platforms.base import BasePlatform
from platforms.operations import ActionResult, ActionSpec, CheckResult, PlatformEnvProtocol, build_account_overview
from platforms.registration import RegistrationEnvProtocol, RegistrationResult
from platforms import register
from platforms.blink.core import (
    BLINK_BASE,
    BLINK_PRICE_IDS,
    BlinkRegister,
    load_blink_account_state,
    summarize_blink_account_state,
)


def _status_from_overview(overview: dict) -> AccountStatus:
    plan_state = str((overview or {}).get("plan_state") or "").strip().lower()
    if plan_state == "subscribed":
        return AccountStatus.SUBSCRIBED
    if plan_state == "trial":
        return AccountStatus.TRIAL
    if plan_state == "expired":
        return AccountStatus.EXPIRED
    return AccountStatus.REGISTERED


@register
class BlinkPlatform(BasePlatform):
    name = "blink"
    display_name = "Blink.new"
    version = "1.0.0"
    allowed_plans = ("unknown",)
    supported_executors = ["protocol"]
    supported_identity_modes = ["mailbox"]
    supported_oauth_providers = []
    unsupported_action_error = "未知操作: {action_id}"

    def default_password(self) -> str:
        return ""

    def register_protocol(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        link_callback = env.link_callback(
            keyword="magic_token",
            wait_message="等待魔法链接邮件...",
            success_label="魔法链接",
        )
        client = BlinkRegister(proxy=env.proxy)
        client._log = env.log
        email = env.email
        ok = client.step1_send_magic_link(email)
        if not ok:
            raise RuntimeError("发送魔法链接失败")

        if not link_callback:
            raise RuntimeError("link_callback is required")
        env.log("等待魔法链接...")
        raw = link_callback()
        if not raw:
            raise RuntimeError("获取魔法链接超时")

        token = self._extract_token(raw)
        env.log(f"magic_token={token[:16]}...")

        auth_data = client.step2_redeem_magic_link(token, email)
        custom_token = auth_data["customToken"]
        user = auth_data["user"]
        workspace_slug = auth_data.get("workspaceSlug", "")

        firebase_data = client.step3_firebase_signin(custom_token)
        id_token = firebase_data["idToken"]
        firebase_refresh_token = firebase_data["refreshToken"]

        app_token_data = client.step4_exchange_app_token(id_token, workspace_slug=workspace_slug)
        access_token = app_token_data.get("access_token", "")
        refresh_token = app_token_data.get("refresh_token", "")

        session_token = client.step5_get_session_token(id_token, workspace_slug=workspace_slug)

        user_info = client.step6_create_user(
            id_token,
            email,
            user_id=user.get("id", ""),
            workspace_slug=workspace_slug,
        )
        workspace_id = user_info.get("active_workspace_id", "")

        post_register = client.step7_post_register(
            id_token,
            user_id=user.get("id", ""),
            workspace_id=workspace_id,
            workspace_slug=workspace_slug,
        )

        session_data = client.fetch_session_data(
            id_token,
            session_token=session_token,
            workspace_slug=workspace_slug,
        )
        summary = summarize_blink_account_state(session_data, fallback_email=email)
        overview = summary["account_overview"]
        resolved_workspace_id = str(workspace_id or summary.get("workspace_id") or "").strip()
        cashier_url, checkout_session_id = self._maybe_create_checkout_link(
            client,
            env,
            id_token=id_token,
            session_token=session_token,
            workspace_id=resolved_workspace_id,
            workspace_slug=workspace_slug,
        )
        if cashier_url:
            overview["cashier_url"] = cashier_url
        if checkout_session_id:
            overview["checkout_session_id"] = checkout_session_id

        referral_code = post_register.get("referral_code", "") or summary.get("referral_code", "")
        env.log(
            f"注册成功: {email} workspace={workspace_slug} "
            f"plan={overview.get('plan_name', 'unknown')} "
            f"billing_limit={overview.get('billing_period_credits_limit', 0)}"
        )
        if cashier_url:
            env.log(f"自动生成支付链接: {cashier_url}")
        return RegistrationResult(
            email=email,
            password="",
            user_id=user.get("id", ""),
            token=firebase_refresh_token or refresh_token,
            status=_status_from_overview(overview),
            extra={
                "access_token": access_token,
                "refresh_token": refresh_token,
                "id_token": id_token,
                "firebase_refresh_token": firebase_refresh_token,
                "session_token": session_token,
                "workspace_slug": workspace_slug,
                "workspace_id": resolved_workspace_id,
                "customer_id": summary.get("customer_id", ""),
                "referral_code": referral_code,
                "cashier_url": cashier_url,
                "account_overview": dict(overview),
            },
        )

    @staticmethod
    def _maybe_create_checkout_link(
        client: BlinkRegister,
        env: RegistrationEnvProtocol,
        *,
        id_token: str,
        session_token: str,
        workspace_id: str,
        workspace_slug: str,
    ) -> tuple[str, str]:
        price_id = str(BLINK_PRICE_IDS.get("pro") or "").strip()
        if not workspace_id:
            env.log("跳过自动生成支付链接: 缺少 workspace_id")
            return "", ""
        if not price_id:
            env.log("跳过自动生成支付链接: 未配置 Blink Pro price_id")
            return "", ""

        cancel_url = (
            f"{BLINK_BASE}/{workspace_slug}?showPricing=true"
            if workspace_slug
            else f"{BLINK_BASE}/?showPricing=true"
        )
        try:
            checkout = client.create_checkout(
                id_token,
                price_id=price_id,
                plan_id="pro",
                workspace_id=workspace_id,
                cancel_url=cancel_url,
                session_token=session_token,
                workspace_slug=workspace_slug,
            )
        except Exception as exc:
            env.log(f"自动生成支付链接失败，忽略并继续: {exc}")
            return "", ""

        cashier_url = str(checkout.get("url") or "").strip()
        checkout_session_id = str(checkout.get("sessionId") or "").strip()
        return cashier_url, checkout_session_id

    @staticmethod
    def _extract_token(raw: str) -> str:
        """从完整 URL 或原始字符串中提取 magic_token。"""
        m = re.search(r'magic_token=([a-f0-9]{64})', raw)
        if m:
            return m.group(1)
        # 若直接是 64 位 hex token
        raw = raw.strip()
        if re.fullmatch(r'[a-f0-9]{64}', raw):
            return raw
        raise RuntimeError(f"无法从邮件内容中提取 magic_token: {raw[:200]}")

    @staticmethod
    def _load_state(account: Account, env: PlatformEnvProtocol, *, force_refresh: bool = False) -> dict:
        return load_blink_account_state(
            account,
            proxy=env.proxy,
            log_fn=env.log,
            force_refresh=force_refresh,
        )

    def check_valid(self, account: Account, env: PlatformEnvProtocol) -> CheckResult:
        try:
            state = self._load_state(account, env)
        except Exception:
            return CheckResult(valid=False)
        return CheckResult(valid=bool((state.get("summary") or {}).get("valid")))

    def _get_account_state(self, account: Account, params: dict[str, Any], env: PlatformEnvProtocol) -> ActionResult:
        data = self._load_state(account, env).get("summary", {})
        workspace_id = data.get("workspace_id")
        return ActionResult(
            ok=True,
            data=data,
            credentials={"workspace_id": workspace_id} if workspace_id not in (None, "") else {},
            overview=build_account_overview("blink", data),
        )

    def _generate_checkout_link(self, account: Account, params: dict[str, Any], env: PlatformEnvProtocol) -> ActionResult:
        state = self._load_state(account, env, force_refresh=True)
        summary = dict(state.get("summary") or {})
        workspace_id = str(state.get("workspace_id") or summary.get("workspace_id") or "")
        if not workspace_id:
            return ActionResult(ok=False, error="未获取到 workspace_id，无法生成 Blink 支付链接")

        plan_id = str(params.get("plan_id") or "pro").strip().lower() or "pro"
        price_id = str(params.get("price_id") or BLINK_PRICE_IDS.get(plan_id) or "").strip()
        if not price_id:
            return ActionResult(ok=False, error=f"未配置 plan_id={plan_id} 对应的 price_id")

        workspace_slug = str(state.get("workspace_slug") or summary.get("workspace_slug") or "").strip()
        cancel_url = str(
            params.get("cancel_url")
            or (f"{BLINK_BASE}/{workspace_slug}?showPricing=true" if workspace_slug else f"{BLINK_BASE}/?showPricing=true")
        ).strip()

        client = BlinkRegister(proxy=env.proxy)
        client._log = env.log
        checkout = client.create_checkout(
            state.get("id_token", ""),
            price_id=price_id,
            plan_id=plan_id,
            workspace_id=workspace_id,
            cancel_url=cancel_url,
            session_token=str(state.get("session_token") or ""),
            workspace_slug=workspace_slug,
            tolt_referral_id=params.get("tolt_referral_id"),
        )
        url = str(checkout.get("url") or "").strip()
        if not url:
            return ActionResult(ok=False, error="Blink 未返回支付链接")
        return ActionResult(
            ok=True,
            data={
                "url": url,
                "cashier_url": url,
                "session_id": str(checkout.get("sessionId") or ""),
                "workspace_id": workspace_id,
                "workspace_slug": workspace_slug,
                "plan_id": plan_id,
                "price_id": price_id,
                "account_state": summary,
                "message": "Blink Pro 支付链接已生成",
            },
            credentials={"workspace_id": workspace_id},
        )

    def _create_api_key(self, account: Account, params: dict[str, Any], env: PlatformEnvProtocol) -> ActionResult:
        state = self._load_state(account, env, force_refresh=True)
        summary = dict(state.get("summary") or {})
        workspace_id = str(state.get("workspace_id") or summary.get("workspace_id") or "").strip()
        if not workspace_id:
            return ActionResult(ok=False, error="未获取到 workspace_id，无法创建 Blink API Key")

        workspace_slug = str(state.get("workspace_slug") or summary.get("workspace_slug") or "").strip()
        raw_name = str(params.get("name") or "").strip()
        key_name = raw_name or "开发 Key"

        client = BlinkRegister(proxy=env.proxy)
        client._log = env.log
        payload = client.create_api_key(
            state.get("id_token", ""),
            workspace_id=workspace_id,
            name=key_name,
            session_token=str(state.get("session_token") or ""),
            workspace_slug=workspace_slug,
        )
        api_key = str(payload.get("key_value") or "").strip()
        if not api_key:
            return ActionResult(ok=False, error="Blink 未返回 API Key 明文")
        return ActionResult(
            ok=True,
            data={
                "id": str(payload.get("id") or ""),
                "name": str(payload.get("name") or key_name),
                "key_prefix": str(payload.get("key_prefix") or ""),
                "key_value": api_key,
                "api_key": api_key,
                "workspace_id": workspace_id,
                "workspace_slug": workspace_slug,
                "message": "Blink API Key 已创建",
            },
            credentials={"api_key": api_key, "workspace_id": workspace_id},
        )

    actions: tuple[ActionSpec, ...] = (
        ActionSpec("get_account_state", "查询账号状态/额度", _get_account_state, aliases=("get_user_info",)),
        ActionSpec(
            "generate_checkout_link", "生成 Pro 支付链接", _generate_checkout_link,
            aliases=("payment_link", "get_cashier_url"),
        ),
        ActionSpec(
            "create_api_key", "创建 API Key", _create_api_key,
            params=[{"key": "name", "label": "Key 名称", "type": "text"}],
        ),
    )
