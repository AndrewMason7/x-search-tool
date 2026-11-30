"""Hermes Agent native plugin registration for x-search-tool."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from x_search import hermes_schemas, hermes_tools, logging_state

_TOOL_REGISTRY: tuple[tuple[dict[str, Any], Callable[..., str]], ...] = (
    (hermes_schemas.SEARCH_RECENT_POSTS, hermes_tools.search_recent_posts),
    (hermes_schemas.SEARCH_FULL_ARCHIVE_POSTS, hermes_tools.search_full_archive_posts),
    (hermes_schemas.GET_POST_COUNTS, hermes_tools.get_post_counts),
    (hermes_schemas.GET_POST, hermes_tools.get_post),
    (hermes_schemas.CHECK_RATE_LIMITS, hermes_tools.check_rate_limits),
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


def register(ctx: Any, *, plugin_dir: Path | None = None) -> None:
    """Register x-search tools and bundled skills with Hermes PluginContext."""
    default_max = _read_config(ctx, "default_max_results", 10)
    default_sort = _read_config(ctx, "default_sort_order", "recency")
    log_level = _read_config(ctx, "log_level", "INFO")
    log_requests = _read_config(ctx, "log_requests", True)

    hermes_tools.configure_defaults(
        default_max_results=default_max if isinstance(default_max, int) else None,
        default_sort_order=default_sort if isinstance(default_sort, str) else None,
    )
    logging_state.apply_logging_config(
        log_level=log_level if isinstance(log_level, str) else None,
        log_requests=log_requests if isinstance(log_requests, bool) else None,
    )

    for schema, handler in _TOOL_REGISTRY:
        ctx.register_tool(
            name=schema["name"],
            toolset="x_search",
            schema=schema,
            handler=handler,
            check_fn=hermes_tools.has_credentials,
        )

    root = plugin_dir if plugin_dir is not None else Path(__file__).resolve().parent.parent.parent
    skills_dir = root / "skills"
    if skills_dir.is_dir():
        for child in sorted(skills_dir.iterdir()):
            skill_md = child / "SKILL.md"
            if child.is_dir() and skill_md.is_file():
                ctx.register_skill(child.name, skill_md)
