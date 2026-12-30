"""Cursor 注册协议核心实现"""
import re, uuid, json, urllib.parse, random, string
from typing import Optional, Callable

AUTH   = "https://authenticator.cursor.sh"
CURSOR = "https://cursor.com"

ACTION_SUBMIT_EMAIL    = "d0b05a2a36fbe69091c2f49016138171d5c1e4cd"
ACTION_SUBMIT_PASSWORD = "fef846a39073c935bea71b63308b177b113269b7"
ACTION_MAGIC_CODE      = "f9e8ae3d58a7cd11cccbcdbf210e6f2a6a2550dd"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
      "AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/145.0.0.0 Safari/537.36")

TURNSTILE_SITEKEY = "0x4AAAAAAAMNIvC45A4Wjjln"


def _rand_password(n=16):
    chars = string.ascii_letters + string.digits + "!@#$"
    return "".join(random.choices(chars, k=n))


def _boundary():
    return "----WebKitFormBoundary" + "".join(
        random.choices(string.ascii_letters + string.digits, k=16))


def _multipart(fields: dict, boundary: str) -> bytes:
    parts = []
    for name, value in fields.items():
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n"
        )
    parts.append(f"--{boundary}--\r\n")
    return "".join(parts).encode()


class CursorRegister:
    def __init__(self, proxy: str = None, log_fn: Callable = print):
        from curl_cffi import requests as curl_req
        self.log = log_fn
        self.s = curl_req.Session(impersonate="safari17_0")
        if proxy:
            self.s.proxies = {"http": proxy, "https": proxy}

    def _base_headers(self, next_action, referer, boundary=None):
        ct = f"multipart/form-data; boundary={boundary}" if boundary else "application/x-www-form-urlencoded"
        return {
            "user-agent": UA,
            "accept": "text/x-component",
            "content-type": ct,
            "origin": AUTH,
            "referer": referer,
            "next-action": next_action,
            "next-router-state-tree": "%5B%22%22%2C%7B%22children%22%3A%5B%22(main)%22%2C%7B%22children%22%3A%5B%22(root)%22%2C%7B%22children%22%3A%5B%22(sign-in)%22%2C%7B%22children%22%3A%5B%22__PAGE__%22%2C%7B%7D%5D%7D%5D%7D%5D%7D%5D%7D%5D",
        }

    def step1_get_session(self):
        nonce = str(uuid.uuid4())
        state = {"returnTo": "https://cursor.com/dashboard", "nonce": nonce}
        state_encoded = urllib.parse.quote(urllib.parse.quote(json.dumps(state)))
        url = f"{AUTH}/?state={state_encoded}"
        self.s.get(url, headers={"user-agent": UA, "accept": "text/html"}, allow_redirects=True)
        state_cookie_name = None
        for cookie in self.s.cookies.jar:
            if 'state-' in cookie.name:
                state_cookie_name = cookie.name
                break
        return state_encoded, state_cookie_name

    def step2_submit_email(self, email, state_encoded):
        bd = _boundary()
        referer = f"{AUTH}/sign-up?state={state_encoded}"
        body = _multipart({"1_state": state_encoded, "email": email}, bd)
        self.s.post(f"{AUTH}/sign-up",
                    headers=self._base_headers(ACTION_SUBMIT_EMAIL, referer, boundary=bd),
                    data=body, allow_redirects=False)

    def step3_submit_password(self, password, email, state_encoded, captcha_solver=None):
        captcha_token = ""
        if captcha_solver:
            self.log("获取 Turnstile token...")
            captcha_token = captcha_solver.solve_turnstile(AUTH, TURNSTILE_SITEKEY)
        bd = _boundary()
        referer = f"{AUTH}/sign-up?state={state_encoded}"
        body = _multipart({
            "1_state": state_encoded, "email": email,
            "password": password, "captchaToken": captcha_token,
        }, bd)
        self.s.post(f"{AUTH}/sign-up",
                    headers=self._base_headers(ACTION_SUBMIT_PASSWORD, referer, boundary=bd),
                    data=body, allow_redirects=False)

    def step4_submit_otp(self, otp, email, state_encoded):
        bd = _boundary()
        referer = f"{AUTH}/sign-up?state={state_encoded}"
        body = _multipart({"1_state": state_encoded, "email": email, "otp": otp}, bd)
        r = self.s.post(f"{AUTH}/sign-up",
                        headers=self._base_headers(ACTION_MAGIC_CODE, referer, boundary=bd),
                        data=body, allow_redirects=False)
        loc = r.headers.get("location", "")
        m = re.search(r'code=([\w-]+)', loc)
        return m.group(1) if m else ""

    def step5_get_token(self, auth_code, state_encoded):
        url = f"{CURSOR}/api/auth/callback?code={auth_code}&state={state_encoded}"
        self.s.get(url, headers={"user-agent": UA, "accept": "text/html"}, allow_redirects=False)
        for cookie in self.s.cookies.jar:
            if cookie.name == "WorkosCursorSessionToken":
                return urllib.parse.unquote(cookie.value)
        self.s.get(url, headers={"user-agent": UA}, allow_redirects=True)
        for cookie in self.s.cookies.jar:
            if cookie.name == "WorkosCursorSessionToken":
                return urllib.parse.unquote(cookie.value)
        return ""

# CursorBrowserRegister 统一从 browser_register.py 导入，避免代码重复
from platforms.cursor.browser_register import CursorBrowserRegister  # noqa: F401


import logging as _cursor_logging

_cursor_logger = _cursor_logging.getLogger(__name__)


def _cursor_headers(token: str) -> dict:
    return {
        "Cookie": f"WorkosCursorSessionToken={token}",
        "user-agent": UA,
    }


def get_cursor_user_info(token: str) -> dict | None:
    """通过 token 获取用户信息"""
    from curl_cffi import requests as curl_req

    try:
        r = curl_req.get(
            f"{CURSOR}/api/auth/me",
            headers=_cursor_headers(token),
            impersonate="chrome124",
            timeout=15,
        )
        if r.status_code == 200:
            return r.json()
        return None
    except Exception as e:
        _cursor_logger.error(f"获取 Cursor 用户信息失败: {e}")
        return None


def get_cursor_billing_info(token: str) -> dict | None:
    """获取 Cursor 套餐、试用与账单状态。"""
    from curl_cffi import requests as curl_req

    try:
        r = curl_req.get(
            f"{CURSOR}/api/auth/stripe",
            headers={
                **_cursor_headers(token),
                "accept": "application/json",
                "content-type": "application/json",
            },
            impersonate="chrome124",
            timeout=15,
        )
        if r.status_code == 200:
            return r.json()
        _cursor_logger.error("获取 Cursor 套餐状态失败: HTTP %s %s", r.status_code, r.text[:200])
        return None
    except Exception as e:
        _cursor_logger.error(f"获取 Cursor 套餐状态失败: {e}")
        return None


def has_cursor_valid_payment_method(token: str) -> bool | None:
    """查询 Cursor 是否已绑定有效支付方式。"""
    from curl_cffi import requests as curl_req

    try:
        r = curl_req.get(
            f"{CURSOR}/api/auth/has_valid_payment_method",
            headers={"accept": "application/json", **_cursor_headers(token)},
            impersonate="chrome124",
            timeout=15,
        )
        if r.status_code == 200:
            data = r.json()
            return bool(data.get("hasValidPaymentMethod"))
        _cursor_logger.error("获取 Cursor 支付方式状态失败: HTTP %s %s", r.status_code, r.text[:200])
        return None
    except Exception as e:
        _cursor_logger.error(f"获取 Cursor 支付方式状态失败: {e}")
        return None


def get_cursor_usage(token: str, user_id: str) -> dict | None:
    """查询 Cursor usage 数据。"""
    from curl_cffi import requests as curl_req

    if not user_id:
        return None

    try:
        r = curl_req.get(
            f"{CURSOR}/api/usage?user={user_id}",
            headers={"accept": "application/json", **_cursor_headers(token)},
            impersonate="chrome124",
            timeout=15,
        )
        if r.status_code == 200:
            return r.json()
        _cursor_logger.error("获取 Cursor usage 失败: HTTP %s %s", r.status_code, r.text[:200])
        return None
    except Exception as e:
        _cursor_logger.error(f"获取 Cursor usage 失败: {e}")
        return None


def summarize_cursor_usage(usage_data: dict | None) -> dict | None:
    """提炼更适合 UI 展示的 Cursor usage 摘要。"""
    if not usage_data:
        return None

    summary = {
        "start_of_month": usage_data.get("startOfMonth"),
        "models": {},
        "has_any_limit": False,
    }
    for model_name, value in usage_data.items():
        if model_name == "startOfMonth" or not isinstance(value, dict):
            continue
        max_token_usage = value.get("maxTokenUsage")
        max_request_usage = value.get("maxRequestUsage")
        model_summary = {
            "num_requests": value.get("numRequests"),
            "num_requests_total": value.get("numRequestsTotal"),
            "num_tokens": value.get("numTokens"),
            "max_request_usage": max_request_usage,
            "max_token_usage": max_token_usage,
            "remaining_requests": None,
            "remaining_tokens": None,
        }
        if isinstance(max_request_usage, (int, float)) and isinstance(value.get("numRequests"), (int, float)):
            model_summary["remaining_requests"] = max_request_usage - value["numRequests"]
        if isinstance(max_token_usage, (int, float)) and isinstance(value.get("numTokens"), (int, float)):
            model_summary["remaining_tokens"] = max_token_usage - value["numTokens"]
        if max_token_usage is not None or max_request_usage is not None:
            summary["has_any_limit"] = True
        summary["models"][model_name] = model_summary
    return summary


def generate_cursor_checkout_link(
    token: str,
    *,
    tier: str = "pro",
    allow_trial: bool = True,
    allow_automatic_payment: bool = False,
    yearly: bool = False,
) -> str | None:
    """生成 Cursor Pro 结账链接，可用于 7 天试用入口。"""
    from curl_cffi import requests as curl_req

    try:
        r = curl_req.post(
            f"{CURSOR}/api/checkout",
            headers={
                "accept": "application/json",
                "content-type": "application/json",
                "origin": CURSOR,
                "referer": f"{CURSOR}/dashboard",
                **_cursor_headers(token),
            },
            json={
                "tier": tier,
                "allowTrial": allow_trial,
                "allowAutomaticPayment": allow_automatic_payment,
                "yearly": yearly,
            },
            impersonate="chrome124",
            timeout=20,
        )
        if r.status_code == 200:
            try:
                payload = r.json()
            except Exception:
                payload = r.text
            if isinstance(payload, str) and payload.startswith("https://"):
                return payload
        _cursor_logger.error("生成 Cursor 结账链接失败: HTTP %s %s", r.status_code, r.text[:300])
        return None
    except Exception as e:
        _cursor_logger.error(f"生成 Cursor 结账链接失败: {e}")
        return None
