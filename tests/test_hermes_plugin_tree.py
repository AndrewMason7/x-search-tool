"""Tests for the clean, self-contained Hermes-only plugin tree (`hermes-plugin/`)."""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HERMES_PLUGIN_DIR = REPO_ROOT / "hermes-plugin"
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build_hermes_plugin.py"

FORBIDDEN_FILENAMES = {
    "server.py",
    "http_server.py",
    "oauth.py",
    "cli.py",
    ".mcp.json",
    "mcp_config.json",
    "mcp_config.example.json",
    "plugin.json",
    ".env",
    ".env.example",
}

FORBIDDEN_IMPORT_MODULES = {
    "os",
    "dotenv",
    "mcp",
    "fastmcp",
    "uvicorn",
    "starlette",
    "x_search.server",
    "x_search.http_server",
    "x_search.oauth",
    "x_search.cli",
}

FORBIDDEN_ATTR_NAMES = {"getenv", "environ", "load_dotenv", "find_dotenv"}


def test_build_hermes_plugin_check_is_in_sync() -> None:
    result = subprocess.run(
        [sys.executable, str(BUILD_SCRIPT), "--check"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (
        f"scripts/build_hermes_plugin.py --check failed:\n"
        f"stdout: {result.stdout}\nstderr: {result.stderr}"
    )


def test_hermes_plugin_excludes_forbidden_files_symlinks_and_bytecode() -> None:
    assert HERMES_PLUGIN_DIR.is_dir(), "hermes-plugin/ directory must exist"

    all_paths = list(HERMES_PLUGIN_DIR.rglob("*"))
    assert all_paths, "hermes-plugin/ must not be empty"

    for path in all_paths:
        rel = path.relative_to(HERMES_PLUGIN_DIR)
        assert not path.is_symlink(), f"Unexpected symlink in hermes-plugin/: {rel}"
        assert "__pycache__" not in rel.parts, f"Unexpected __pycache__ in hermes-plugin/: {rel}"
        assert path.suffix not in {".pyc", ".pyo"}, f"Unexpected bytecode in hermes-plugin/: {rel}"
        assert path.name not in FORBIDDEN_FILENAMES, f"Forbidden file in hermes-plugin/: {rel}"
        assert not path.name.startswith(".env"), f"Forbidden .env* file in hermes-plugin/: {rel}"
        assert not path.name.startswith("mcp_config"), (
            f"Forbidden mcp_config* file in hermes-plugin/: {rel}"
        )


def test_hermes_plugin_has_zero_ambient_env_or_mcp_imports() -> None:
    py_files = sorted(HERMES_PLUGIN_DIR.rglob("*.py"))
    assert py_files, "Expected Python modules under hermes-plugin/"

    for py_file in py_files:
        rel = py_file.relative_to(HERMES_PLUGIN_DIR).as_posix()
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=rel)

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root_mod = alias.name.split(".")[0]
                    assert alias.name not in FORBIDDEN_IMPORT_MODULES, (
                        f"Forbidden import {alias.name!r} in hermes-plugin/{rel}:{node.lineno}"
                    )
                    assert root_mod not in FORBIDDEN_IMPORT_MODULES, (
                        f"Forbidden import {alias.name!r} in hermes-plugin/{rel}:{node.lineno}"
                    )
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                root_mod = mod.split(".")[0] if mod else ""
                assert mod not in FORBIDDEN_IMPORT_MODULES, (
                    f"Forbidden from-import {mod!r} in hermes-plugin/{rel}:{node.lineno}"
                )
                assert root_mod not in FORBIDDEN_IMPORT_MODULES, (
                    f"Forbidden from-import {mod!r} in hermes-plugin/{rel}:{node.lineno}"
                )
                if mod == "x_search":
                    for alias in node.names:
                        assert alias.name not in {"server", "http_server", "oauth", "cli"}, (
                            f"Forbidden x_search import {alias.name!r} in "
                            f"hermes-plugin/{rel}:{node.lineno}"
                        )
            elif isinstance(node, ast.Attribute):
                assert node.attr not in FORBIDDEN_ATTR_NAMES, (
                    f"Forbidden attribute .{node.attr} in hermes-plugin/{rel}:{node.lineno}"
                )
            elif isinstance(node, ast.Name):
                assert node.id not in FORBIDDEN_ATTR_NAMES, (
                    f"Forbidden name {node.id!r} in hermes-plugin/{rel}:{node.lineno}"
                )

    client_text = (HERMES_PLUGIN_DIR / "src" / "x_search" / "client.py").read_text(encoding="utf-8")
    assert "os.getenv" not in client_text
    assert "os.environ" not in client_text
    assert "_resolve_env_bearer_token" not in client_text


def test_hermes_plugin_pyproject_minimal_dependencies() -> None:
    pyproject_path = HERMES_PLUGIN_DIR / "pyproject.toml"
    assert pyproject_path.is_file()
    doc = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))

    assert "build-system" not in doc
    project = doc["project"]
    assert "scripts" not in project

    deps = project["dependencies"]
    dep_names = {re.split(r"[<>=!~;\[\s]", d, maxsplit=1)[0].strip().lower() for d in deps}
    assert dep_names == {"httpx", "pydantic"}
    for spec in deps:
        assert "<" in spec, f"Dependency {spec!r} should specify an upper bound (catalog rule 10)"


def test_hermes_plugin_docs_are_hermes_only() -> None:
    readme = (HERMES_PLUGIN_DIR / "README.md").read_text(encoding="utf-8")
    skill = (HERMES_PLUGIN_DIR / "skills" / "x-search" / "SKILL.md").read_text(encoding="utf-8")

    for name, content in (("README.md", readme), ("SKILL.md", skill)):
        assert ".env" not in content, f"{name} should not instruct ambient .env usage"
        assert "mcp_config" not in content, f"{name} should not mention standalone mcp_config"
        assert "agy plugin" not in content, f"{name} should not mention non-Hermes installers"

    assert "https://api.x.com" in readme
    assert "agent.secret_scope" in readme
    assert (HERMES_PLUGIN_DIR / "LICENSE").is_file()


def test_hermes_plugin_runs_completely_detached_in_isolated_subprocess(tmp_path: Path) -> None:
    """Copy hermes-plugin/ to tmp_path and verify import, registration, routes, and no env fallback."""
    isolated_dir = tmp_path / "isolated-x-search"
    shutil.copytree(HERMES_PLUGIN_DIR, isolated_dir)

    probe_code = """
import importlib.util
import json
import sys
import types
from pathlib import Path

plugin_dir = Path(sys.argv[1]).resolve()
repo_root = Path(sys.argv[2]).resolve()

# 1. Load directory plugin __init__.py
spec = importlib.util.spec_from_file_location(
    "isolated_x_search_plugin",
    plugin_dir / "__init__.py",
    submodule_search_locations=[str(plugin_dir)],
)
assert spec is not None and spec.loader is not None
mod = importlib.util.module_from_spec(spec)
mod.__path__ = [str(plugin_dir)]
sys.modules[spec.name] = mod
spec.loader.exec_module(mod)

import x_search
import x_search.client as client_mod

x_search_path = Path(x_search.__file__).resolve()
assert x_search_path.is_relative_to(plugin_dir), (
    f"x_search resolved outside isolated plugin dir: {x_search_path}"
)
assert not x_search_path.is_relative_to(repo_root), (
    f"x_search leaked from repo root: {x_search_path}"
)

# 2. Verify ambient environment variables are NEVER used by XClient in the Hermes tree
for kwargs in ({}, {"bearer_token": ""}, {"bearer_token": None, "allow_env_fallback": True}):
    try:
        client_mod.XClient(**kwargs)
        raise AssertionError(f"XClient({kwargs}) unexpectedly succeeded with ambient env!")
    except client_mod.XCredentialsError:
        pass

# Verify control characters are rejected cleanly without echoing the secret
try:
    client_mod.XClient(bearer_token="secret_isolated_tok\\r\\nInjected: 1")
    raise AssertionError("XClient accepted control characters!")
except client_mod.XCredentialsError as exc:
    assert "secret_isolated_tok" not in str(exc)

# 3. Verify register(ctx) registers tools, commands, CLI, unload hook, and skill inside tmp_path
class FakeCtx:
    def __init__(self):
        self.tools = []
        self.commands = []
        self.cli_commands = []
        self.skills = []
        self.unloads = []

    def get_config(self, key, default=None):
        return default

    def register_tool(self, *, name, toolset, schema, handler, check_fn=None, **kwargs):
        self.tools.append((name, toolset))

    def register_command(self, name, handler, **kwargs):
        self.commands.append(name)

    def register_cli_command(self, name, **kwargs):
        self.cli_commands.append(name)

    def register_skill(self, name, path):
        self.skills.append((name, str(Path(path).resolve())))

    def on_unload(self, cb):
        self.unloads.append(cb)

ctx = FakeCtx()
mod.register(ctx)

# 4. Verify dashboard/plugin_api.py loads cleanly and declares all expected routes
if "fastapi" not in sys.modules:
    fake_fastapi = types.ModuleType("fastapi")

    class FakeAPIRouter:
        def __init__(self):
            self.routes = []

        def get(self, path, **kwargs):
            def _dec(fn):
                self.routes.append(("GET", path))
                return fn
            return _dec

        def post(self, path, **kwargs):
            def _dec(fn):
                self.routes.append(("POST", path))
                return fn
            return _dec

    fake_fastapi.APIRouter = FakeAPIRouter
    fake_fastapi.Query = lambda default=None, **kwargs: default
    sys.modules["fastapi"] = fake_fastapi

api_spec = importlib.util.spec_from_file_location(
    "isolated_x_search_dashboard_api",
    plugin_dir / "dashboard" / "plugin_api.py",
)
assert api_spec is not None and api_spec.loader is not None
api_mod = importlib.util.module_from_spec(api_spec)
api_spec.loader.exec_module(api_mod)

routes = []
for route in api_mod.router.routes:
    if isinstance(route, tuple):
        routes.append(list(route))
    else:
        methods = sorted(getattr(route, "methods", set()))
        routes.append([methods[0] if methods else "", getattr(route, "path", "")])

print(json.dumps({
    "x_search_file": str(x_search_path),
    "tools": ctx.tools,
    "commands": ctx.commands,
    "cli_commands": ctx.cli_commands,
    "skills": ctx.skills,
    "unload_count": len(ctx.unloads),
    "routes": routes,
}))
"""

    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"PYTHONPATH", "X_BEARER_TOKEN", "TWITTER_BEARER_TOKEN"}
    }
    # Deliberately inject ambient env tokens to prove the Hermes plugin ignores them.
    env["X_BEARER_TOKEN"] = "ambient_env_token_must_never_be_read"
    env["TWITTER_BEARER_TOKEN"] = "ambient_twitter_token_must_never_be_read"

    result = subprocess.run(
        [sys.executable, "-B", "-P", "-c", probe_code, str(isolated_dir), str(REPO_ROOT)],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (
        f"Isolated hermes-plugin probe failed (rc={result.returncode}):\n"
        f"stdout: {result.stdout}\nstderr: {result.stderr}"
    )

    payload = json.loads(result.stdout)
    assert [name for name, _ in payload["tools"]] == [
        "search_recent_posts",
        "search_full_archive_posts",
        "get_post_counts",
        "get_post",
        "check_rate_limits",
    ]
    assert all(toolset == "x_api_search" for _, toolset in payload["tools"])
    assert payload["commands"] == ["x-search"]
    assert payload["cli_commands"] == ["x-search"]
    assert payload["unload_count"] == 1
    assert payload["skills"] == [
        ["x-search", str((isolated_dir / "skills" / "x-search" / "SKILL.md").resolve())]
    ]

    route_pairs = {(method, path) for method, path in payload["routes"]}
    expected_routes = {
        ("GET", "/status"),
        ("POST", "/search"),
        ("POST", "/counts"),
        ("POST", "/post"),
        ("GET", "/rate-limits"),
        ("POST", "/credentials"),
        ("POST", "/test-connection"),
        ("GET", "/logs"),
        ("POST", "/logs/clear"),
        ("POST", "/logging"),
    }
    assert expected_routes.issubset(route_pairs)
