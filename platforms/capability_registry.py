"""Action metadata for legacy platform declarations."""

from typing import Dict, List, Any
from dataclasses import dataclass, field


@dataclass
class CapabilityDefinition:
    """Definition of a standard platform capability."""
    id: str
    label: str
    description: str
    category: str  # 'state', 'auth', 'payment', 'integration', 'custom'
    icon: str = ""
    requires_params: bool = False
    param_schema: List[Dict[str, Any]] = field(default_factory=list)
    ui_hints: Dict[str, Any] = field(default_factory=dict)


# Standard capability definitions
STANDARD_CAPABILITIES: Dict[str, CapabilityDefinition] = {
    "query_state": CapabilityDefinition(
        id="query_state",
        label="查询账号状态/额度",
        description="Query account status and quota information",
        category="state",
        icon="refresh",
        ui_hints={"inline": True, "priority": 1}
    ),

    "refresh_token": CapabilityDefinition(
        id="refresh_token",
        label="刷新 Token",
        description="Refresh authentication token",
        category="auth",
        icon="key",
        ui_hints={"inline": True, "priority": 2}
    ),

    "generate_link": CapabilityDefinition(
        id="generate_link",
        label="生成试用/支付链接",
        description="Generate payment or trial link",
        category="payment",
        icon="link",
        requires_params=True,
        param_schema=[
            {"key": "plan", "label": "套餐", "type": "select", "options": ["plus", "team"]},
            {"key": "country", "label": "国家", "type": "select", "options": ["US", "SG", "TR", "HK", "JP", "GB", "AU", "CA"]},
        ],
        ui_hints={"inline": True, "priority": 3}
    ),

    "generate_link_browser": CapabilityDefinition(
        id="generate_link_browser",
        label="生成试用/支付链接（浏览器）",
        description="Generate payment or trial link using browser automation",
        category="payment",
        icon="globe",
        requires_params=True,
        param_schema=[
            {"key": "timeout", "label": "等待秒数（默认 180）", "type": "number"},
            {"key": "headless", "label": "无头模式", "type": "select", "options": ["false", "true"]},
        ],
        ui_hints={"inline": False, "priority": 4}
    ),

    "upload_cpa": CapabilityDefinition(
        id="upload_cpa",
        label="上传至 CPA",
        description="Upload account to CPA system",
        category="integration",
        icon="upload",
        requires_params=True,
        param_schema=[
            {"key": "api_url", "label": "CPA API URL", "type": "text"},
            {"key": "api_key", "label": "CPA API Key", "type": "text"},
        ],
        ui_hints={"inline": False, "priority": 6}
    ),

    "upload_tm": CapabilityDefinition(
        id="upload_tm",
        label="上传至 Team Manager",
        description="Upload account to Team Manager",
        category="integration",
        icon="users",
        requires_params=True,
        param_schema=[
            {"key": "api_url", "label": "TM API URL", "type": "text"},
            {"key": "api_key", "label": "TM API Key", "type": "text"},
        ],
        ui_hints={"inline": False, "priority": 7}
    ),

    "check_trial": CapabilityDefinition(
        id="check_trial",
        label="检查试用资格",
        description="Check trial eligibility",
        category="payment",
        icon="check-circle",
        ui_hints={"inline": True, "priority": 8}
    ),

    "create_api_key": CapabilityDefinition(
        id="create_api_key",
        label="创建 API Key",
        description="Create API key",
        category="auth",
        icon="key",
        requires_params=True,
        param_schema=[
            {"key": "name", "label": "Key 名称", "type": "text"},
        ],
        ui_hints={"inline": False, "priority": 9}
    ),
}
