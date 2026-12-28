"""Hermes Agent native plugin registration for x-search-tool."""

from __future__ import annotations

import argparse
import importlib.resources
import inspect
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from x_search import desktop_api, hermes_schemas, hermes_tools, logging_state
from x_search.client import is_valid_bearer_token

_TOOL_REGISTRY: tuple[tuple[dict[str, Any], Callable[..., str]], ...] = (
    (hermes_schemas.SEARCH_RECENT_POSTS, hermes_tools.search_recent_posts),
    (hermes_schemas.SEARCH_FULL_ARCHIVE_POSTS, hermes_tools.search_full_archive_posts),
    (hermes_schemas.GET_POST_COUNTS, hermes_tools.get_post_counts),
    (hermes_schemas.GET_POST, hermes_tools.get_post),
    (hermes_schemas.CHECK_RATE_LIMITS, hermes_tools.check_rate_limits),
)

_SLASH_HELP = (
    "Usage: /x-search <query | status | limits>\n"
    "  /x-search status        Show X API credential readiness & settings\n"
    "  /x-search limits        Show tracked X API rate-limit quotas\n"
    "  /x-search <query>       Run a quick recent-posts search on X"
)


def _read_config(ctx: Any, key: str, default: Any) -> Any:
    getter = getattr(ctx, "get_config", None)
    if not callable(getter):
        return default
    try:
        return getter(key, default=default)
    except TypeError:
        try:
            value = getter(key)
            return default if value is None else value
        except Exception:
            return default
    except Exception:
        return default


def _on_unload() -> None:
    """Close pooled sync/async XClient instances and background runner on plugin unload."""
    hermes_tools.reset_runtime()
    desktop_api.close_all_desktop_clients_sync()


def _format_slash_status() -> str:
    configured = hermes_tools.has_credentials()
    token = hermes_tools.resolve_bearer_token() if configured else ""
    if not configured:
        state_label = "missing credentials"
        masked = "not configured"
    elif not is_valid_bearer_token(token):
        state_label = "invalid credentials"
        masked = "invalid (contains disallowed characters)"
    else:
        state_label = "ready"
        masked = f"{token[:4]}...{token[-4:]}" if len(token) > 8 else "configured"
    log_cfg = logging_state.get_logging_config()
    return (
        f"x-search status: {state_label}\n"
        f"  token: {masked}\n"
        f"  log_level: {log_cfg['log_level']} (log_requests={log_cfg['log_requests']})"
    )


def _format_slash_limits() -> str:
    lines = ["x-search rate limits:"]
    for ep in ("search", "search_all", "tweets", "counts"):
        data = json.loads(hermes_tools.check_rate_limits({"endpoint": ep}))
        if data.get("error"):
            return f"x-search limits error: {data['error']}"
        if data.get("tracked"):
            lines.append(
                f"  {ep}: {data.get('remaining')}/{data.get('limit')} remaining "
                f"(resets in {data.get('reset_seconds')}s)"
            )
        else:
            lines.append(f"  {ep}: not queried yet")
    return "\n".join(lines)


def _handle_slash_command(raw_args: str) -> str:
    """Handle in-session `/x-search <query|status|limits>` slash command."""
    cleaned = (raw_args or "").strip()
    if not cleaned or cleaned.lower() in {"help", "-h", "--help"}:
        return _SLASH_HELP
    lower = cleaned.lower()
    if lower == "status":
        return _format_slash_status()
    if lower == "limits":
        return _format_slash_limits()

    data = json.loads(hermes_tools.search_recent_posts({"query": cleaned}))
    if data.get("error"):
        return f"x-search error ({data.get('code', 'error')}): {data['error']}"
    posts = data.get("posts") or []
    if not posts:
        return f"No recent posts found for {cleaned!r}."
    lines = [f"Found {data.get('result_count', len(posts))} recent post(s) for {cleaned!r}:"]
    for post in posts[:5]:
        author = (post.get("author") or {}).get("username") or "unknown"
        snippet = " ".join(str(post.get("text") or "").split())
        if len(snippet) > 140:
            snippet = f"{snippet[:137]}..."
        lines.append(f"- @{author}: {snippet} ({post.get('url') or post.get('id')})")
    return "\n".join(lines)


def _setup_cli(parser: argparse.ArgumentParser) -> None:
    """Configure `hermes x-search ...` CLI subcommands."""
    subs = parser.add_subparsers(dest="x_search_command", required=False)
    subs.add_parser("status", help="Show X API credential status and settings")
    p_limits = subs.add_parser("limits", help="Show tracked X API rate limits")
    p_limits.add_argument(
        "endpoint",
        nargs="?",
        choices=("search", "search_all", "tweets", "counts"),
        default=None,
        help="Optional endpoint category",
    )
    subs.add_parser("test", help="Test live X API v2 connectivity")
    p_search = subs.add_parser("search", help="Search recent posts on X")
    p_search.add_argument("query", help="X search query string")
    p_search.add_argument("--max-results", type=int, default=10, help="Posts per page (10-100)")
    p_search.add_argument(
        "--sort-order",
        choices=("recency", "relevancy"),
        default=None,
        help="Sort order",
    )
    parser.set_defaults(func=_dispatch_cli)


def _dispatch_cli(args: argparse.Namespace) -> int:
    """Execute `hermes x-search` CLI subcommands."""
    sub = getattr(args, "x_search_command", None) or "status"
    if sub == "status":
        print(_format_slash_status())
        return 0
    if sub == "limits":
        ep = getattr(args, "endpoint", None)
        if ep:
            print(hermes_tools.check_rate_limits({"endpoint": ep}))
        else:
            print(_format_slash_limits())
        return 0
    if sub == "test":
        import asyncio

        res = asyncio.run(desktop_api.test_connection())
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("ok") else 1
    if sub == "search":
        payload: dict[str, Any] = {
            "query": args.query,
            "max_results": getattr(args, "max_results", 10),
        }
        sort_order = getattr(args, "sort_order", None)
        if sort_order:
            payload["sort_order"] = sort_order
        raw = hermes_tools.search_recent_posts(payload)
        print(raw)
        data = json.loads(raw)
        return 1 if data.get("error") else 0
    print(f"Unknown x-search subcommand: {sub}", file=sys.stderr)
    return 2


def _register_tool_with_metadata(
    ctx: Any,
    schema: dict[str, Any],
    handler: Callable[..., str],
) -> None:
    reg_kwargs: dict[str, Any] = {
        "name": schema["name"],
        "toolset": "x_api_search",
        "schema": schema,
        "handler": handler,
        "check_fn": hermes_tools.has_credentials,
    }
    try:
        params = inspect.signature(ctx.register_tool).parameters
        accepts_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        if accepts_var_kw or "requires_env" in params:
            reg_kwargs["requires_env"] = ["X_BEARER_TOKEN"]
        if accepts_var_kw or "emoji" in params:
            reg_kwargs["emoji"] = "🔍"
    except (TypeError, ValueError):
        reg_kwargs["requires_env"] = ["X_BEARER_TOKEN"]
        reg_kwargs["emoji"] = "🔍"
    ctx.register_tool(**reg_kwargs)


def _register_skills(ctx: Any, *, plugin_dir: Path | None) -> None:
    root = plugin_dir if plugin_dir is not None else Path(__file__).resolve().parent.parent.parent
    skills_dir = root / "skills"
    if skills_dir.is_dir():
        for child in sorted(skills_dir.iterdir()):
            skill_md = child / "SKILL.md"
            if child.is_dir() and skill_md.is_file():
                ctx.register_skill(child.name, skill_md)
        return

    try:
        bundled_root = importlib.resources.files("x_search").joinpath("_bundled_skills")
        for child in sorted(bundled_root.iterdir(), key=lambda p: p.name):
            skill_res = child.joinpath("SKILL.md")
            if child.is_dir() and skill_res.is_file():
                skill_path = Path(str(skill_res))
                if skill_path.is_file():
                    ctx.register_skill(child.name, skill_path)
    except Exception:
        pass


def register(ctx: Any, *, plugin_dir: Path | None = None) -> None:
    """Register x-search tools, commands, lifecycle hooks, and bundled skills."""
    profile_key = logging_state.current_profile_key()
    hermes_tools.set_config_getter(getattr(ctx, "get_config", None), profile_key=profile_key)

    default_max = _read_config(ctx, "default_max_results", 10)
    default_sort = _read_config(ctx, "default_sort_order", "recency")
    log_level = _read_config(ctx, "log_level", "INFO")
    log_requests = _read_config(ctx, "log_requests", True)

    hermes_tools.configure_defaults(
        default_max_results=default_max if isinstance(default_max, int) else None,
        default_sort_order=default_sort if isinstance(default_sort, str) else None,
        profile_key=profile_key,
    )
    logging_state.apply_logging_config(
        log_level=log_level if isinstance(log_level, str) else None,
        log_requests=log_requests if isinstance(log_requests, bool) else None,
        profile_key=profile_key,
    )

    for schema, handler in _TOOL_REGISTRY:
        _register_tool_with_metadata(ctx, schema, handler)

    if hasattr(ctx, "register_command"):
        ctx.register_command(
            "x-search",
            _handle_slash_command,
            description="Search X posts or inspect x-search status and rate limits.",
            args_hint="<query|status|limits>",
            busy_policy="dispatch",
        )

    if hasattr(ctx, "register_cli_command"):
        ctx.register_cli_command(
            "x-search",
            help="Search X (Twitter) posts, check status, or inspect rate limits.",
            setup_fn=_setup_cli,
            handler_fn=_dispatch_cli,
            description="X (Twitter) search and diagnostics CLI.",
        )

    if hasattr(ctx, "on_unload"):
        ctx.on_unload(_on_unload)

    _register_skills(ctx, plugin_dir=plugin_dir)
