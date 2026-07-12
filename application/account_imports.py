from __future__ import annotations

"""Platform-specific account import service.

Mirrors AccountExportsService: each platform has a dedicated import entrypoint.
Concrete parsing/persistence logic is intentionally left as placeholders for now.
"""


class AccountImportService:
    """Import accounts for a specific platform.

    Current behavior is a no-op placeholder that:
    - accepts raw import lines
    - does not write to the database
    - returns a stable response shape for the frontend
    """

    def import_chatgpt(self, lines: list[str]) -> dict:
        return self._import_platform_placeholder("chatgpt", lines)

    def import_kiro(self, lines: list[str]) -> dict:
        return self._import_platform_placeholder("kiro", lines)

    def import_cursor(self, lines: list[str]) -> dict:
        return self._import_platform_placeholder("cursor", lines)

    def import_windsurf(self, lines: list[str]) -> dict:
        return self._import_platform_placeholder("windsurf", lines)

    def import_anything(self, lines: list[str]) -> dict:
        return self._import_platform_placeholder("anything", lines)

    def import_blink(self, lines: list[str]) -> dict:
        return self._import_platform_placeholder("blink", lines)

    def import_cerebras(self, lines: list[str]) -> dict:
        return self._import_platform_placeholder("cerebras", lines)

    def import_openblocklabs(self, lines: list[str]) -> dict:
        return self._import_platform_placeholder("openblocklabs", lines)

    def import_tavily(self, lines: list[str]) -> dict:
        return self._import_platform_placeholder("tavily", lines)

    def import_trae(self, lines: list[str]) -> dict:
        return self._import_platform_placeholder("trae", lines)

    def import_grok(self, lines: list[str]) -> dict:
        return self._import_platform_placeholder("grok", lines)

    def _import_platform_placeholder(self, platform: str, lines: list[str]) -> dict:
        # TODO: implement platform-specific parsing and persistence.
        received_lines = [str(line).strip() for line in (lines or []) if str(line or "").strip()]
        return {
            "platform": platform,
            "created": 0,
            "status": "not_implemented",
            "message": f"{platform} import is not implemented yet",
            "received_lines": len(received_lines),
        }
