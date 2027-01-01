"""Canonical mailbox account context helpers shared by platform and service layers."""

from __future__ import annotations

from typing import Any


def normalize_mailbox_extra(extra: dict[str, Any] | None) -> dict[str, Any]:
    value = dict(extra or {})
    return {key: value[key] for key in ("mailbox_provider_key", "auth", "metadata")
            if value.get(key) not in (None, {}, "")}


def mailbox_context(extra: dict[str, Any] | None) -> dict[str, Any]:
    return normalize_mailbox_extra(extra)
