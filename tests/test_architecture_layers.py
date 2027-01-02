"""Enforce the functional architecture boundaries with zero exemptions."""
from __future__ import annotations

import ast
import os
from collections import defaultdict
from collections.abc import Iterator
from importlib.util import resolve_name
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

ALLOWED_IMPORTS: dict[str, set[str]] = {
    "main.py": {"api", "app", "db"},
    "api": {"api", "app"},
    "app": {"app", "db", "platforms", "providers", "core"},
    "db": {"db", "core"},
    "platforms": {"platforms", "core"},
    "providers": {"providers"},
    "core": {"core"},
}

FORBIDDEN_LEGACY_LAYERS = {"domain", "application", "infrastructure", "services"}

BASELINE_EXEMPTIONS: set[tuple[str, str]] = set()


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


def _is_allowed_app_provider_import(source: str, target: str) -> bool:
    """Only app/providers/ may import providers (package root, *.base, or solver_manager in factory)."""
    if not source.startswith("app/providers/"):
        return False
    parts = target.split(".")
    if target == "providers" or (len(parts) == 3 and parts[2] == "base"):
        return True
    return source == "app/providers/provider_factory.py" and target == "providers.captcha.solver_manager"


def _is_allowed_app_platform_import(source: str, target: str) -> bool:
    """Only app/platforms/ may import the registry and platform contracts."""
    return source.startswith("app/platforms/") and target in {"platforms", "platforms.base", "platforms.registration", "platforms.operations"}


def test_architecture_layers():
    paths = _project_modules(ROOT)
    modules = set(paths.values())

    legacy_dirs = sorted(
        name for name in FORBIDDEN_LEGACY_LAYERS if (ROOT / name).exists()
    )
    assert not legacy_dirs, f"Deprecated legacy directories must not exist: {legacy_dirs}"

    local_layers = (
        ALLOWED_IMPORTS.keys()
        | FORBIDDEN_LEGACY_LAYERS
        | {name.split(".")[0] for name in modules}
    )
    violations = defaultdict(set)
    for path in paths:
        source_layer = path.parts[0]
        allowed = ALLOWED_IMPORTS.get(source_layer)
        if allowed is None:
            continue
        source = path.as_posix()
        tree = ast.parse((ROOT / path).read_bytes(), filename=source)
        package = ".".join(path.parent.parts)
        for target, lineno in _import_targets(tree, package, modules):
            target_layer = target.split(".")[0]
            if target_layer not in local_layers:
                continue
            if target_layer not in allowed:
                violations[source, target].add(lineno)
            elif source_layer == "app" and target_layer == "providers":
                if not _is_allowed_app_provider_import(source, target):
                    violations[source, target].add(lineno)
            elif source_layer == "app" and target_layer == "platforms":
                if not _is_allowed_app_platform_import(source, target):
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
        "import app.tasks.tasks as tasks, os\n"
        "from db import accounts_repository as repo\n"
        "def load():\n"
        "    from ..registry import get\n"
        "    from . import helpers\n"
        "    from .helpers import resolve_timeout\n"
    )
    modules = {"db.accounts_repository", "core.registration.helpers"}
    assert set(_import_targets(tree, "core.registration", modules)) == {
        ("app.tasks.tasks", 1),
        ("os", 1),
        ("db.accounts_repository", 2),
        ("core.registry", 4),
        ("core.registration.helpers", 5),
        ("core.registration.helpers", 6),
    }
