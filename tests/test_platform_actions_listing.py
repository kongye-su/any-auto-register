"""Ordered action metadata exposed by the platform runtime."""
from dataclasses import asdict

import pytest

from app.platforms.platform_runtime import PlatformRuntime


def parameter(key, label, type="text", options=()):
    return {"key": key, "label": label, "type": type, "options": list(options)}


def action(id, label, *params, sync=False):
    return {"id": id, "label": label, "params": list(params), "sync": sync}


TURNSTILE = parameter("turnstile_token", "Turnstile Token（可空，自动打码）")
ACTIONS = {
    "anything": [
        action("get_account_state", "查询账号状态"),
        action("generate_checkout_link", "生成支付链接"),
    ],
    "blink": [
        action("get_account_state", "查询账号状态/额度"),
        action("generate_checkout_link", "生成 Pro 支付链接"),
        action("create_api_key", "创建 API Key", parameter("name", "Key 名称")),
    ],
    "cerebras": [action("get_account_state", "查询账号状态")],
    "chatgpt": [
        action("get_account_state", "查询账号状态/订阅"),
        action("refresh_token", "刷新 Token"),
        action(
            "payment_link", "生成支付链接",
            parameter("country", "地区", "select", ("US", "SG", "TR", "HK", "JP", "GB", "AU", "CA")),
            parameter("plan", "套餐", "select", ("plus", "team")),
        ),
        action("upload_cpa", "上传 CPA", parameter("api_url", "CPA API URL"), parameter("api_key", "CPA API Key")),
        action("upload_tm", "上传 Team Manager", parameter("api_url", "TM API URL"), parameter("api_key", "TM API Key")),
    ],
    "cursor": [
        action("get_account_state", "查询账号状态/额度提示"),
        action("generate_trial_link", "生成 7 天 Pro 链接"),
    ],
    "github": [],
    "grok": [],
    "kiro": [
        action("refresh_token", "刷新 Token"),
        action("get_account_state", "查询账号状态/额度提示"),
    ],
    "openblocklabs": [],
    "tavily": [],
    "trae": [action("get_user_info", "获取用户信息"), action("get_cashier_url", "获取升级链接")],
    "windsurf": [
        action("query_state", "查询账号状态/额度", sync=True),
        action("check_trial", "检查试用资格", sync=True),
        action("generate_link", "生成 Pro Trial 链接（自动打码）", TURNSTILE, sync=True),
        action(
            "generate_link_browser", "生成 Pro Trial 链接（浏览器）", TURNSTILE,
            parameter("timeout", "等待秒数（默认 180）", "number"),
            parameter("headless", "无头模式", "text", ("false", "true")),
        ),
    ],
}


@pytest.mark.parametrize("platform", ACTIONS)
def test_platform_actions_listing(platform):
    assert [asdict(item) for item in PlatformRuntime().list_actions(platform)] == ACTIONS[platform]
