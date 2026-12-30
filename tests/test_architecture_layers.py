"""Enforce the L2–L6 import boundaries as the existing violations are removed."""
from __future__ import annotations

import ast
import os
from collections import defaultdict
from collections.abc import Iterator
from importlib.util import resolve_name
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_IMPORTS = {
    "api": {"api", "application", "services"},
    "services": {"services", "application"},
    "application": {"application", "infrastructure", "core"},
    "infrastructure": {"infrastructure", "core", "providers"},
    "core": {"core"},
    "platforms": {"platforms", "core"},
    "providers": {"providers", "core"},
}

BASELINE_EXEMPTIONS = {
    ("application/account_checks.py", "services.task_runtime"),
    ("application/account_exports.py", "platforms.chatgpt.cpa_upload"),
    ("application/account_exports.py", "platforms.grok.protocol_mailbox"),
    ("application/actions.py", "services.task_runtime"),
    ("application/grok_oauth.py", "platforms.grok.protocol_mailbox"),
    ("application/grok_oauth.py", "services.task_runtime"),
    ("application/task_commands.py", "services.task_runtime"),
    ("application/tasks.py", "platforms.chatgpt.cpa_upload"),
    ("core/base_captcha.py", "infrastructure.provider_definitions_repository"),
    ("core/base_captcha.py", "infrastructure.provider_settings_repository"),
    ("core/base_captcha.py", "providers.captcha.local_solver"),
    ("core/base_captcha.py", "providers.captcha.manual"),
    ("core/base_captcha.py", "providers.captcha.twocaptcha"),
    ("core/base_captcha.py", "providers.captcha.yescaptcha"),
    ("core/base_mailbox.py", "infrastructure.provider_definitions_repository"),
    ("core/base_mailbox.py", "infrastructure.provider_settings_repository"),
    ("core/base_platform.py", "infrastructure.provider_definitions_repository"),
    ("core/base_platform.py", "infrastructure.provider_settings_repository"),
    ("core/base_platform.py", "services.solver_manager"),
    ("core/base_vision.py", "infrastructure.provider_definitions_repository"),
    ("core/base_vision.py", "infrastructure.provider_settings_repository"),
    ("core/base_vision.py", "providers.registry"),
    # Tracked by the separate refactor-db-and-platform-registry change.
    ("core/db.py", "infrastructure.provider_definitions_repository"),
    ("core/lifecycle.py", "platforms.chatgpt.token_refresh"),
    ("core/proxy_providers.py", "infrastructure.provider_settings_repository"),
    ("core/registration/helpers.py", "infrastructure.provider_definitions_repository"),
    ("core/registration/helpers.py", "infrastructure.provider_settings_repository"),
    ("core/registry.py", "platforms"),
    ("infrastructure/health_runtime.py", "services.solver_manager"),
    ("infrastructure/system_runtime.py", "services.solver_manager"),
    ("infrastructure/tasks_read_repository.py", "application.tasks"),
    ("platforms/tavily/plugin.py", "infrastructure.provider_definitions_repository"),
    ("platforms/tavily/plugin.py", "services.solver_manager"),
}


def _project_modules(root: Path) -> dict[Path, str]:
    modules = {}
    for directory, folders, files in os.walk(root):
        parent = Path(directory).relative_to(root)
        skipped = {"__pycache__", "node_modules"}
        if parent == Path("."):
            skipped.update({"build", "dist", "static", "venv"})
        folders[:] = [name for name in folders if not name.startswith(".") and name not in skipped]
        for name in files:
            if name.endswith(".py"):
                path = parent / name
                parts = parent.parts if name == "__init__.py" else path.with_suffix("").parts
                modules[path] = ".".join(parts)
    return modules


def _import_targets(tree: ast.AST, package: str, modules: set[str]) -> Iterator[tuple[str, int]]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, node.lineno
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                module = resolve_name("." * node.level + module, package)
            for alias in node.names:
                child = f"{module}.{alias.name}"
                yield child if child in modules else module, node.lineno


def test_architecture_layers():
    paths = _project_modules(ROOT)
    modules = set(paths.values())
    # Keep domain forbidden even after its last module disappears.
    local_layers = ALLOWED_IMPORTS.keys() | {"domain"} | {name.split(".")[0] for name in modules}
    violations = defaultdict(set)
    for path in paths:
        allowed = ALLOWED_IMPORTS.get(path.parts[0])
        if allowed is None:
            continue
        source = path.as_posix()
        tree = ast.parse((ROOT / path).read_bytes(), filename=source)
        package = ".".join(path.parent.parts)
        for target, lineno in _import_targets(tree, package, modules):
            layer = target.split(".")[0]
            if layer in local_layers and layer not in allowed:
                violations[source, target].add(lineno)

    new = violations.keys() - BASELINE_EXEMPTIONS
    stale = BASELINE_EXEMPTIONS - violations.keys()
    problems = [
        f"Unexpected import: {source}:{','.join(map(str, sorted(violations[source, target])))} -> {target}"
        for source, target in sorted(new)
    ]
    problems.extend(f"Stale exemption: {source} -> {target}" for source, target in sorted(stale))
    assert not problems, "\n".join(problems)


def test_import_targets_resolve_nested_and_relative_imports():
    tree = ast.parse(
        "import application.tasks as tasks, os\n"
        "from infrastructure import accounts_repository as repo\n"
        "def load():\n"
        "    from ..registry import get\n"
        "    from . import helpers\n"
        "    from .helpers import resolve_timeout\n"
    )
    modules = {"infrastructure.accounts_repository", "core.registration.helpers"}
    assert set(_import_targets(tree, "core.registration", modules)) == {
        ("application.tasks", 1),
        ("os", 1),
        ("infrastructure.accounts_repository", 2),
        ("core.registry", 4),
        ("core.registration.helpers", 5),
        ("core.registration.helpers", 6),
    }
