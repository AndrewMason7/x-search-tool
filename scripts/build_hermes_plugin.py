#!/usr/bin/env python3
"""Deterministic builder and sync checker for the Hermes-only plugin tree (`hermes-plugin/`).

Generates a self-contained Hermes Agent plugin directory excluding:
- Standalone MCP / HTTP / OAuth launchers (`server.py`, `http_server.py`, `oauth.py`, `cli.py`)
- Standalone launch manifests (`.mcp.json`, `mcp_config*.json`, `plugin.json`, `.env*`)
- Ambient credential environment fallback paths (`os.getenv` / `os.environ` / `dotenv`)

Usage:
    python3 scripts/build_hermes_plugin.py          # regenerate hermes-plugin/
    python3 scripts/build_hermes_plugin.py --check  # verify hermes-plugin/ is in sync
"""

from __future__ import annotations

import argparse
import ast
import re
import shutil
import sys
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "hermes-plugin"

VERBATIM_FILES: tuple[tuple[str, str], ...] = (
    ("plugin.yaml", "plugin.yaml"),
    ("LICENSE", "LICENSE"),
    ("desktop/plugin.js", "desktop/plugin.js"),
    ("dashboard/manifest.json", "dashboard/manifest.json"),
    ("dashboard/plugin_api.py", "dashboard/plugin_api.py"),
    ("src/x_search/__init__.py", "src/x_search/__init__.py"),
    ("src/x_search/models.py", "src/x_search/models.py"),
    ("src/x_search/logging_state.py", "src/x_search/logging_state.py"),
    ("src/x_search/hermes_schemas.py", "src/x_search/hermes_schemas.py"),
    ("src/x_search/hermes_tools.py", "src/x_search/hermes_tools.py"),
    ("src/x_search/hermes_plugin.py", "src/x_search/hermes_plugin.py"),
    ("src/x_search/desktop_api.py", "src/x_search/desktop_api.py"),
)

FORBIDDEN_IMPORT_MODULES = frozenset(
    {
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
)

FORBIDDEN_IMPORT_NAMES = frozenset({"server", "http_server", "oauth", "cli"})
FORBIDDEN_ATTR_OR_CALL_NAMES = frozenset({"getenv", "environ", "load_dotenv", "find_dotenv"})
ALLOWED_HERMES_DEP_NAMES = frozenset({"httpx", "pydantic"})

_HERMES_INIT_PY = '''"""Hermes Agent directory-plugin entry point for x-search."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_PLUGIN_ROOT = Path(__file__).resolve().parent
_SRC_DIR = _PLUGIN_ROOT / "src"
if _SRC_DIR.is_dir() and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from x_search.hermes_plugin import register as _register  # noqa: E402


def register(ctx: Any) -> None:
    """Called by Hermes Agent when loading x-search as a directory plugin."""
    _register(ctx, plugin_dir=_PLUGIN_ROOT)
'''


def _read_plugin_version() -> str:
    """Read the plugin version from root plugin.yaml (fallback to root pyproject.toml)."""
    manifest_text = (REPO_ROOT / "plugin.yaml").read_text(encoding="utf-8")
    match = re.search(r"(?m)^version:\s*['\"]?([0-9A-Za-z._+-]+)['\"]?\s*$", manifest_text)
    if match:
        return match.group(1)
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = pyproject.get("project", {}).get("version")
    if isinstance(version, str) and version.strip():
        return version.strip()
    raise RuntimeError("Could not determine plugin version from plugin.yaml or pyproject.toml.")


def _render_pyproject_toml(version: str) -> str:
    return (
        "[project]\n"
        'name = "x-search-hermes-plugin"\n'
        f'version = "{version}"\n'
        'description = "Native Hermes Agent plugin for X (Twitter) API v2 search, volume trends, post lookup, and Desktop UI"\n'
        'readme = "README.md"\n'
        'license = "MIT"\n'
        'requires-python = ">=3.11"\n'
        "dependencies = [\n"
        '    "httpx>=0.27.0,<1.0.0",\n'
        '    "pydantic>=2.0.0,<3.0.0",\n'
        "]\n"
    )


def _render_hermes_readme() -> str:
    return """# X (Twitter) Search — Hermes Agent Plugin

Native [Hermes Agent](https://hermes-agent.nousresearch.com/docs/developer-guide/plugins) plugin for searching recent and historical posts on X (Twitter) back to March 2006, analyzing post volume trends, inspecting engagement metrics, looking up individual posts, and monitoring API rate limits via X API v2.

## Features

- **Recent Search (`search_recent_posts`):** Search posts from the last 7 days with full X query operator support (`from:`, `to:`, `@mention`, `#hashtag`, `url:`, `lang:en`, `-is:retweet`, `-is:reply`, `has:media`, `has:links`).
- **Full-Archive Search (`search_full_archive_posts`):** Search historical posts back to **March 2006** with RFC 3339 UTC bounds (`start_time`, `end_time`) and up to 500 posts per page (requires X API Pro or Academic tier).
- **Post Volume Trends (`get_post_counts`):** Retrieve aggregated time-series counts grouped by `day`, `hour`, or `minute` for recent or full-archive windows.
- **Post Lookup (`get_post`):** Fetch a single post with hydrated author metadata and engagement metrics by numeric status ID or `x.com` / `twitter.com` status URL.
- **Rate-Limit Inspection (`check_rate_limits`):** Inspect tracked per-endpoint quota (`limit`, `remaining`, `reset_at`, `reset_seconds`).
- **Chat Slash Command & CLI:** Run `/x-search <query | status | limits>` directly in Hermes chat or `hermes x-search <status | limits | test | search>` from the terminal.
- **Hermes Desktop Surface:** Adds a toggleable right-sidebar workspace (`⌘⇧X` / `Ctrl+Shift+X`), status bar chip, ⌘K command palette actions, and native Settings page backed by `/api/plugins/x-search/`.
- **Bundled Skill:** Registers the `x-search` skill so the agent knows query operators, pagination, and error handling out of the box.

## Installation & Configuration

```bash
# Install from the Hermes plugin catalog
hermes plugins install x-search

# Enable the plugin
hermes plugins enable x-search

# Configure X_BEARER_TOKEN and optional search/logging defaults
hermes plugins config x-search
```

Obtain an X API v2 App-Only Bearer Token from the [X Developer Portal](https://developer.x.com/en/portal/dashboard). You can also enter and test your token inside **Settings → Plugins → X Search** or the **Settings** tab of the X Search sidebar in Hermes Desktop.

## Provided Tools

All five tools are **read-only** and return structured JSON strings:

| Tool | Purpose | Key Parameters |
| :--- | :--- | :--- |
| `search_recent_posts` | Last 7 days of posts | `query`, `max_results` (10–100), `start_time`, `end_time`, `sort_order`, `next_token` |
| `search_full_archive_posts` | Historical posts since March 2006 (Pro/Academic) | `query`, `start_time`, `end_time`, `max_results` (10–500), `sort_order`, `next_token` |
| `get_post_counts` | Aggregated post volume timeseries | `query`, `granularity` (`day` \\| `hour` \\| `minute`), `start_time`, `end_time`, `full_archive`, `next_token` |
| `get_post` | Single post lookup by ID or URL | `post_id_or_url` |
| `check_rate_limits` | Remaining quota & reset countdown | `endpoint` (`search` \\| `search_all` \\| `tweets` \\| `counts`) |

## Security & Network Disclosures

- **Outbound Network Access:** All network calls are read-only HTTPS requests sent exclusively to `https://api.x.com` (X API v2). No telemetry, analytics, or third-party endpoints are contacted.
- **Scoped Credentials Only:** `X_BEARER_TOKEN` (and optional `TWITTER_BEARER_TOKEN`) are resolved strictly through Hermes `agent.secret_scope` (with fail-closed behavior if no secret scope is bound). This Hermes plugin tree contains **no** ambient environment-variable credential fallback, **no** standalone MCP launcher, and **no** OAuth server. Credentials saved from Hermes Desktop are written exclusively via `hermes_cli.config.save_env_value_secure`.
- **Configuration Reads:** Non-secret plugin settings (`default_max_results`, `default_sort_order`, `log_level`, `log_requests`) are read via Hermes plugin config APIs (`ctx.get_config` / `hermes_cli.config.load_config_readonly`) scoped to the active profile.
- **Redacted Activity Log:** Plugin diagnostics are kept in a bounded per-profile in-memory ring buffer (200 entries) that redacts Bearer tokens and scoped secrets before storing or returning log lines.

## License

MIT — see [LICENSE](LICENSE).
"""


def _render_hermes_skill_md(version: str) -> str:
    return f"""---
name: x-search
description: Search X posts (recent & 2006+ archive), trends, and quotas.
version: {version}
author: Andrew
license: MIT
metadata:
  hermes:
    tags: [x, twitter, search, social, research]
    related_skills: []
    requires_toolsets: [x_api_search]
required_environment_variables:
  - name: X_BEARER_TOKEN
    prompt: "X (Twitter) API v2 App-Only Bearer Token"
    help: "https://developer.x.com/en/portal/dashboard"
    required_for:
      - search_recent_posts
      - search_full_archive_posts
      - get_post_counts
      - get_post
---

# X (Twitter) Search

## When to Use

Use this skill when the user wants to:
- Search recent X (Twitter) discussions, news, releases, or sentiment from the last 7 days.
- Search historical X posts back to March 2006 within specific UTC date ranges.
- Analyze post volume trends over time (`day`, `hour`, or `minute` buckets).
- Fetch a specific post by numeric status ID or `x.com` / `twitter.com` URL.
- Inspect remaining X API v2 rate-limit quotas and reset countdowns.

## Quick Reference

The `x_api_search` toolset provides five read-only native Hermes plugin tools, plus the `/x-search` slash command in Hermes chat:

| Tool | Purpose | Key Parameters |
| :--- | :--- | :--- |
| `search_recent_posts` | Last 7 days of posts | `query`, `max_results` (10–100), `start_time`, `end_time`, `sort_order` (`recency` \\| `relevancy`), `next_token` |
| `search_full_archive_posts` | Historical posts since March 2006 (Pro/Academic tier) | `query` (≤1024 chars), `start_time`, `end_time`, `max_results` (10–500), `sort_order`, `next_token` |
| `get_post_counts` | Aggregated post volume timeseries | `query`, `granularity` (`day` \\| `hour` \\| `minute`), `start_time`, `end_time`, `full_archive`, `next_token` |
| `get_post` | Single post lookup by ID or URL | `post_id_or_url` |
| `check_rate_limits` | Remaining quota & reset countdown | `endpoint` (`search` \\| `search_all` \\| `tweets` \\| `counts`) |

### Output Shape & Configuration

- Search tools return structured JSON: `{{scope, result_count, newest_id, oldest_id, next_token, posts}}` where `scope` is `"recent"` or `"full_archive"` and each post includes `{{id, text, url, created_at, author, metrics}}`.
- `get_post_counts` returns `{{query, scope, granularity, total_count, next_token, buckets}}`.
- Errors return `{{"error": "...", "code": "<error_code>"}}` (with optional `reset_seconds`, `reset_at`, or `hint`).
- Configure `X_BEARER_TOKEN` and defaults via `hermes plugins config x-search` or the X Search settings panel in Hermes Desktop, or invoke `/x-search` in Hermes chat.

### Query Operators & Pagination

Combine operators to maximize signal and reduce noise:
- `from:user`, `to:user`, `@user`, `#hashtag`, `"exact phrase"`
- `lang:en`, `-is:retweet`, `-is:reply`, `has:media`, `has:images`, `has:links`, `url:github.com`
- Use ISO 8601 / RFC 3339 UTC timestamps for `start_time` and `end_time` (e.g., `2025-01-01T00:00:00Z`).
- Pass the returned `next_token` back into `search_recent_posts`, `search_full_archive_posts`, or `get_post_counts` with identical query parameters to fetch subsequent pages.

## Pitfalls

- **Missing credentials (`missing_credentials`):** Tools require `X_BEARER_TOKEN` (or `TWITTER_BEARER_TOKEN`). Configure it via `hermes plugins config x-search` or the Hermes Desktop plugin settings before calling tools.
- **Full-archive tier (`auth_error`):** `search_full_archive_posts` and `get_post_counts(..., full_archive=True)` require X API Pro or Academic access; standard/Basic tiers return 403.
- **Rate limits (`rate_limit_exceeded`):** Do not retry blindly on 429; call `check_rate_limits(endpoint=...)` or read `reset_seconds` / `reset_at` from the error payload.
- **Input validation (`validation_error`, `invalid_arguments`):** `max_results` must be 10–100 for recent search (10–500 for full archive), and `query` must be non-empty.
- **Transient upstream errors (`api_error`, `unexpected_error`):** Inspect the error message before retrying; avoid tight retry loops.
- **Noisy results:** Always include `-is:retweet` (and `-is:reply` for top-level posts) unless reposts or replies are explicitly requested.

## Verification

1. Confirm credentials and plugin registration:
   - Run `hermes plugins config x-search` (or verify `X_BEARER_TOKEN` is configured in Hermes).
   - Run `hermes x-search status` to confirm readiness.
2. Smoke-test rate limits and search:
   - Call `check_rate_limits(endpoint="search")` to confirm the toolset responds.
   - Call `search_recent_posts(query="from:OpenAI -is:retweet", max_results=10)` or run `/x-search` in Hermes chat and verify `posts` and `result_count` are returned.
"""


def _strip_ambient_env_from_client(source: str) -> str:
    """Strip ambient os.getenv credential fallback from src/x_search/client.py for Hermes."""
    transformed = source

    # 1. Remove `import os` line (client.py only imports os for ambient credential fallback).
    transformed, os_count = re.subn(r"(?m)^import os\n", "", transformed, count=1)
    if os_count != 1:
        raise RuntimeError(
            "Expected exactly one top-level `import os` in src/x_search/client.py; "
            "update scripts/build_hermes_plugin.py if client.py imports changed."
        )

    # 2. Remove standalone `_resolve_env_bearer_token()` helper completely.
    helper_re = re.compile(
        r"(?m)^def _resolve_env_bearer_token\(\) -> str:\n"
        r'[ \t]+"""[^\n]*"""\n'
        r"[ \t]+return os\.getenv\([^\n]+\n\n\n"
    )
    transformed, helper_count = helper_re.subn("", transformed, count=1)
    if helper_count != 1:
        raise RuntimeError(
            "Expected `_resolve_env_bearer_token()` helper in src/x_search/client.py; "
            "cannot safely strip ambient credential fallback."
        )

    # 3. Change allow_env_fallback default from True to False in XClient.__init__.
    transformed, default_count = re.subn(
        r"(?m)^(\s*allow_env_fallback:\s*bool\s*=\s*)True(,?\s*)$",
        r"\1False\2",
        transformed,
        count=1,
    )
    if default_count != 1:
        raise RuntimeError(
            "Expected `allow_env_fallback: bool = True` in src/x_search/client.py; "
            "cannot safely strip ambient credential fallback."
        )

    # 4. Replace the ambient env fallback branch in XClient.__init__ with a hard refusal.
    env_block_re = re.compile(
        r'(?m)^(?P<indent>[ \t]+)if not raw_token\.strip\(" "\) and allow_env_fallback:\n'
        r"(?P=indent)[ \t]+raw_token = _resolve_env_bearer_token\(\)\n"
    )
    replacement = (
        r"\g<indent>if allow_env_fallback:"
        "\n"
        r"\g<indent>    raise XCredentialsError("
        "\n"
        r'\g<indent>        "Ambient environment credential fallback is disabled in the Hermes plugin."'
        "\n"
        r"\g<indent>    )"
        "\n"
    )
    transformed, block_count = env_block_re.subn(replacement, transformed, count=1)
    if block_count != 1:
        raise RuntimeError(
            "Expected ambient `_resolve_env_bearer_token()` fallback block in src/x_search/client.py; "
            "cannot safely generate Hermes-only client.py."
        )

    # 5. Update missing-token error message so it does not imply ambient env fallback.
    transformed = re.sub(
        r'(?m)^(?P<indent>[ \t]+)"X_BEARER_TOKEN or TWITTER_BEARER_TOKEN environment variable not set\. "\n'
        r'(?P=indent)"Please configure your X Bearer Token\.",$',
        r'\g<indent>"X Bearer Token is not configured. Please configure your X Bearer Token.",',
        transformed,
    )

    if "os.getenv" in transformed or "os.environ" in transformed:
        raise RuntimeError(
            "Transformed hermes-plugin client.py still references os.getenv/environ!"
        )

    return transformed


def _audit_python_source(rel_path: str, source: str) -> None:
    """Fail closed if any generated Python file uses forbidden imports or ambient env reads."""
    try:
        tree = ast.parse(source, filename=rel_path)
    except SyntaxError as exc:
        raise RuntimeError(f"Generated Python file {rel_path} has syntax error: {exc}") from exc

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if alias.name in FORBIDDEN_IMPORT_MODULES or root_mod in FORBIDDEN_IMPORT_MODULES:
                    raise RuntimeError(
                        f"Forbidden import {alias.name!r} in hermes-plugin/{rel_path}:{node.lineno}"
                    )
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            root_mod = mod.split(".")[0] if mod else ""
            if mod in FORBIDDEN_IMPORT_MODULES or root_mod in FORBIDDEN_IMPORT_MODULES:
                raise RuntimeError(
                    f"Forbidden from-import {mod!r} in hermes-plugin/{rel_path}:{node.lineno}"
                )
            if mod == "x_search":
                for alias in node.names:
                    if alias.name in FORBIDDEN_IMPORT_NAMES:
                        raise RuntimeError(
                            f"Forbidden x_search submodule import {alias.name!r} in "
                            f"hermes-plugin/{rel_path}:{node.lineno}"
                        )
        elif isinstance(node, ast.Attribute):
            if node.attr in FORBIDDEN_ATTR_OR_CALL_NAMES:
                raise RuntimeError(
                    f"Forbidden attribute .{node.attr} in hermes-plugin/{rel_path}:{node.lineno}"
                )
        elif isinstance(node, ast.Name):
            if node.id in FORBIDDEN_ATTR_OR_CALL_NAMES:
                raise RuntimeError(
                    f"Forbidden name {node.id!r} in hermes-plugin/{rel_path}:{node.lineno}"
                )


def _audit_pyproject(toml_text: str) -> None:
    """Verify hermes-plugin/pyproject.toml declares only minimal Hermes dependencies."""
    doc = tomllib.loads(toml_text)
    if "build-system" in doc:
        raise RuntimeError("hermes-plugin/pyproject.toml must not declare [build-system]")
    project = doc.get("project")
    if not isinstance(project, dict):
        raise RuntimeError("hermes-plugin/pyproject.toml missing [project] table")
    if "scripts" in project:
        raise RuntimeError("hermes-plugin/pyproject.toml must not declare [project.scripts]")
    deps = project.get("dependencies")
    if not isinstance(deps, list) or not deps:
        raise RuntimeError("hermes-plugin/pyproject.toml must declare [project].dependencies")
    dep_names = {re.split(r"[<>=!~;\[\s]", d, maxsplit=1)[0].strip().lower() for d in deps}
    if dep_names != ALLOWED_HERMES_DEP_NAMES:
        raise RuntimeError(
            f"hermes-plugin/pyproject.toml dependencies mismatch: got {sorted(dep_names)}, "
            f"expected {sorted(ALLOWED_HERMES_DEP_NAMES)}"
        )


def build_expected_tree() -> dict[str, bytes]:
    """Build the complete expected `{relative_posix_path: utf8_bytes}` map for `hermes-plugin/`."""
    version = _read_plugin_version()
    expected: dict[str, bytes] = {}

    for src_rel, dst_rel in VERBATIM_FILES:
        src_path = REPO_ROOT / src_rel
        if not src_path.is_file():
            raise RuntimeError(f"Required source file missing: {src_rel}")
        expected[dst_rel] = src_path.read_bytes()

    client_src = (REPO_ROOT / "src/x_search/client.py").read_text(encoding="utf-8")
    expected["src/x_search/client.py"] = _strip_ambient_env_from_client(client_src).encode("utf-8")

    expected["__init__.py"] = _HERMES_INIT_PY.encode("utf-8")
    pyproject_text = _render_pyproject_toml(version)
    _audit_pyproject(pyproject_text)
    expected["pyproject.toml"] = pyproject_text.encode("utf-8")
    expected["README.md"] = _render_hermes_readme().encode("utf-8")
    expected["skills/x-search/SKILL.md"] = _render_hermes_skill_md(version).encode("utf-8")

    for rel_path, content in sorted(expected.items()):
        if rel_path.endswith(".py"):
            _audit_python_source(rel_path, content.decode("utf-8"))

    return expected


def _scan_actual_tree(root: Path) -> tuple[dict[str, bytes], list[str]]:
    """Read all files on disk under `root` and record any symlinks encountered."""
    actual: dict[str, bytes] = {}
    symlinks: list[str] = []
    if not root.exists():
        return actual, symlinks
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            symlinks.append(rel)
            continue
        if path.is_file():
            actual[rel] = path.read_bytes()
    return actual, symlinks


def check_sync(expected: dict[str, bytes], out_dir: Path = OUT_DIR) -> list[str]:
    """Return a list of drift/violation messages, or an empty list when 100% in sync."""
    problems: list[str] = []
    if not out_dir.is_dir():
        return [f"{out_dir.relative_to(REPO_ROOT)} directory does not exist"]

    actual, symlinks = _scan_actual_tree(out_dir)
    for sym in symlinks:
        problems.append(f"unexpected symlink: hermes-plugin/{sym}")

    expected_keys = set(expected)
    actual_keys = set(actual)

    for missing in sorted(expected_keys - actual_keys):
        problems.append(f"missing file: hermes-plugin/{missing}")
    for extra in sorted(actual_keys - expected_keys):
        problems.append(f"unexpected extra file: hermes-plugin/{extra}")
    for shared in sorted(expected_keys & actual_keys):
        if actual[shared] != expected[shared]:
            problems.append(f"out of sync: hermes-plugin/{shared}")

    return problems


def write_tree(expected: dict[str, bytes], out_dir: Path = OUT_DIR) -> None:
    """Deterministically materialize `expected` into `out_dir`, removing stale files."""
    if out_dir.is_symlink():
        out_dir.unlink()
    elif out_dir.exists():
        shutil.rmtree(out_dir)

    out_dir.mkdir(parents=True, exist_ok=True)
    for rel_path, content in sorted(expected.items()):
        target = out_dir / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build or verify the Hermes-only plugin tree in hermes-plugin/."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify hermes-plugin/ matches generated output without modifying disk",
    )
    args = parser.parse_args(argv)

    expected = build_expected_tree()

    if args.check:
        problems = check_sync(expected)
        if problems:
            print("hermes-plugin/ is out of sync:", file=sys.stderr)
            for item in problems:
                print(f"  - {item}", file=sys.stderr)
            print("Run: python3 scripts/build_hermes_plugin.py", file=sys.stderr)
            return 1
        print(f"hermes-plugin/ is up to date ({len(expected)} files verified)")
        return 0

    write_tree(expected)
    print(f"Built hermes-plugin/ ({len(expected)} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
