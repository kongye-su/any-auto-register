from __future__ import annotations

import re
from pathlib import Path

from playwright.sync_api import BrowserContext, Playwright


class Chromium:
    """Resolve configured Chromium binary and managed profile directories."""

    PROFILE_PATTERN = re.compile(r"^profile-(\d+)$")

    def __init__(self, config: dict[str, str]):
        self.config = config

    @staticmethod
    def _clean_path(value: object) -> str:
        path = str(value or "").strip()
        if len(path) >= 2 and path[0] == path[-1] and path[0] in {chr(34), chr(39)}:
            path = path[1:-1].strip()
        return path

    @property
    def profiles_root(self) -> Path:
        root = self._clean_path(self.config.get("chromium_user_data_dir"))
        if not root:
            raise ValueError("请先设置 Chromium Profile 目录")
        return Path(root).expanduser()

    @property
    def executable_path(self) -> Path | None:
        directory = self._clean_path(self.config.get("chromium_executable_path"))
        return Path(directory).expanduser() / "chrome.exe" if directory else None

    @staticmethod
    def _positive_number(value: object, label: str) -> int:
        text = str(value or "").strip()
        if not text.isdigit() or int(text) <= 0:
            raise ValueError(f"{label} 必须是正整数")
        return int(text)

    def list_profiles(self) -> list[dict[str, object]]:
        if not self.profiles_root.is_dir():
            return []
        profiles = []
        for path in self.profiles_root.iterdir():
            match = self.PROFILE_PATTERN.fullmatch(path.name)
            if path.is_dir() and match:
                profiles.append({"number": int(match.group(1)), "path": str(path)})
        return sorted(profiles, key=lambda profile: int(profile["number"]))

    def resolve_profile(self, *, create: bool | None = None, number: object | None = None) -> Path:
        mode = str(self.config.get("chromium_profile_mode") or "new").strip().lower()
        should_create = (mode == "new") if create is None else bool(create)
        selected_number = number if number is not None else self.config.get("chromium_profile_number")
        number_text = str(selected_number if selected_number is not None else "").strip()
        if should_create and not number_text:
            number_text = "0"
        if should_create and number_text == "0":
            existing_numbers = [int(profile["number"]) for profile in self.list_profiles()]
            profile_number = max(existing_numbers, default=0) + 1
        else:
            profile_number = self._positive_number(number_text, "Profile 编号")
        profile_path = self.profiles_root / f"profile-{profile_number}"
        if should_create:
            profile_path.mkdir(parents=True, exist_ok=True)
            return profile_path
        if not profile_path.is_dir():
            raise FileNotFoundError(f"Profile 目录不存在: {profile_path}")
        return profile_path

    def launch_persistent_context(self, playwright: Playwright, **kwargs) -> BrowserContext:
        launch_options = dict(kwargs)
        if self.executable_path:
            launch_options["executable_path"] = str(self.executable_path)
        else:
            launch_options["channel"] = "chrome"
        return playwright.chromium.launch_persistent_context(
            str(self.resolve_profile()),
            **launch_options,
        )
