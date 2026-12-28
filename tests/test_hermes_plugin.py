"""Unit tests for native Hermes Agent plugin integration."""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import tomllib
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from x_search import desktop_api, hermes_plugin, hermes_tools, logging_state
from x_search.client import (
    XAPIAuthError,
    XAPIError,
    XClient,
    XCredentialsError,
    XRateLimitError,
)
from x_search.models import (
    Author,
    CountBucket,
    Post,
    PostCountsResponse,
    PublicMetrics,
    RateLimitStatus,
    SearchResponse,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


class _FakeContext:
    """Minimal PluginContext double for testing register(ctx)."""

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = config or {}
        self.tools: list[dict[str, Any]] = []
        self.skills: list[tuple[str, Path]] = []

    def get_config(self, key: str, default: Any = None) -> Any:
        return self.config.get(key, default)

    def register_tool(
        self,
        *,
        name: str,
        toolset: str,
        schema: dict[str, Any],
        handler: Any,
        check_fn: Any = None,
    ) -> None:
        self.tools.append(
            {
                "name": name,
                "toolset": toolset,
                "schema": schema,
                "handler": handler,
                "check_fn": check_fn,
            }
        )

    def register_skill(self, name: str, path: Path) -> None:
        self.skills.append((name, path))


@pytest.fixture(autouse=True)
def _reset_hermes_runtime(monkeypatch: pytest.MonkeyPatch) -> Any:
    hermes_tools.reset_runtime()
    logging_state.reset_all_state()
    logging_state.apply_logging_config(log_level="INFO", log_requests=True)
    monkeypatch.delenv("X_BEARER_TOKEN", raising=False)
    monkeypatch.delenv("TWITTER_BEARER_TOKEN", raising=False)
    yield
    hermes_tools.reset_runtime()
    logging_state.reset_all_state()
    logging_state.apply_logging_config(log_level="INFO", log_requests=True)


def _install_scoped_secret_env(
    monkeypatch: pytest.MonkeyPatch,
    secrets: dict[str, str] | None = None,
    *,
    home: str = "/tmp/hermes-plugin-test",
    read_os_env: bool = False,
) -> None:
    fake_agent = types.ModuleType("agent")
    fake_secret_scope = types.ModuleType("agent.secret_scope")
    backing = secrets if secrets is not None else {}

    def _get_secret(name: str) -> str | None:
        if name in backing:
            return backing[name]
        if read_os_env:
            import os

            return os.environ.get(name)
        return None

    fake_secret_scope.get_secret = _get_secret  # type: ignore[attr-defined]
    fake_secret_scope.current_secret_scope_home = lambda: home  # type: ignore[attr-defined]
    fake_agent.secret_scope = fake_secret_scope  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "agent", fake_agent)
    monkeypatch.setitem(sys.modules, "agent.secret_scope", fake_secret_scope)


def test_register_registers_declared_tools_and_skill() -> None:
    ctx = _FakeContext({"default_max_results": 25, "default_sort_order": "relevancy"})
    hermes_plugin.register(ctx, plugin_dir=REPO_ROOT)

    tool_names = [t["name"] for t in ctx.tools]
    assert tool_names == [
        "search_recent_posts",
        "search_full_archive_posts",
        "get_post_counts",
        "get_post",
        "check_rate_limits",
    ]
    for entry in ctx.tools:
        assert entry["toolset"] == "x_api_search"
        assert entry["schema"]["name"] == entry["name"]
        assert "parameters" in entry["schema"]
        assert callable(entry["handler"])
        assert entry["check_fn"] is hermes_tools.has_credentials

    assert len(ctx.skills) == 1
    skill_name, skill_path = ctx.skills[0]
    assert skill_name == "x-search"
    assert skill_path == REPO_ROOT / "skills" / "x-search" / "SKILL.md"
    assert skill_path.is_file()


def test_root_init_registers_plugin() -> None:
    init_path = REPO_ROOT / "__init__.py"
    spec = importlib.util.spec_from_file_location("x_search_root_plugin_test", init_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    ctx = _FakeContext()
    mod.register(ctx)
    assert len(ctx.tools) == 5
    assert [s[0] for s in ctx.skills] == ["x-search"]


def test_has_credentials_uses_only_scoped_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    # Without agent.secret_scope installed, plugin credential resolution fails closed.
    monkeypatch.setitem(sys.modules, "agent", None)
    monkeypatch.setitem(sys.modules, "agent.secret_scope", None)
    monkeypatch.setenv("X_BEARER_TOKEN", "ambient_env_must_not_leak")
    monkeypatch.setenv("TWITTER_BEARER_TOKEN", "ambient_tw_must_not_leak")
    assert hermes_tools.resolve_bearer_token() == ""
    assert hermes_tools.has_credentials() is False

    # XClient with allow_env_fallback=False must also refuse ambient env credentials.
    with pytest.raises(XCredentialsError):
        XClient(bearer_token="", allow_env_fallback=False)

    # With agent.secret_scope installed, scoped secrets resolve properly.
    scoped: dict[str, str] = {"TWITTER_BEARER_TOKEN": "tw_tok"}
    _install_scoped_secret_env(monkeypatch, scoped)
    assert hermes_tools.has_credentials() is True
    assert hermes_tools.resolve_bearer_token() == "tw_tok"

    scoped.clear()
    scoped["X_BEARER_TOKEN"] = "x_tok"
    assert hermes_tools.has_credentials() is True
    assert hermes_tools.resolve_bearer_token() == "x_tok"


def test_resolve_bearer_token_prefers_hermes_secret_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_agent = types.ModuleType("agent")
    fake_secret_scope = types.ModuleType("agent.secret_scope")
    calls: list[str] = []

    def fake_get_secret(name: str) -> str | None:
        calls.append(name)
        return "scoped_secret_token" if name == "X_BEARER_TOKEN" else None

    fake_secret_scope.get_secret = fake_get_secret  # type: ignore[attr-defined]
    fake_agent.secret_scope = fake_secret_scope  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "agent", fake_agent)
    monkeypatch.setitem(sys.modules, "agent.secret_scope", fake_secret_scope)
    monkeypatch.setenv("X_BEARER_TOKEN", "env_token_should_not_win")

    assert hermes_tools.resolve_bearer_token() == "scoped_secret_token"
    assert calls == ["X_BEARER_TOKEN"]


def test_resolve_bearer_token_respects_profile_isolation_when_secret_scope_returns_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_agent = types.ModuleType("agent")
    fake_secret_scope = types.ModuleType("agent.secret_scope")
    fake_secret_scope.get_secret = lambda _name: None  # type: ignore[attr-defined]
    fake_agent.secret_scope = fake_secret_scope  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "agent", fake_agent)
    monkeypatch.setitem(sys.modules, "agent.secret_scope", fake_secret_scope)
    monkeypatch.setenv("X_BEARER_TOKEN", "leaked_process_env_token")

    assert hermes_tools.resolve_bearer_token() == ""
    assert hermes_tools.has_credentials() is False


def test_search_recent_posts_success_and_kwargs_and_defaults() -> None:
    mock_client = AsyncMock(spec=XClient)
    author = Author(id="1", username="alice", name="Alice", verified=True)
    metrics = PublicMetrics(like_count=10, retweet_count=2, reply_count=1, impression_count=100)
    post = Post(
        id="42",
        text="Hello Hermes!",
        created_at=datetime(2026, 11, 30, 12, 0, 0, tzinfo=UTC),
        author=author,
        metrics=metrics,
    )
    mock_client.search_recent.return_value = SearchResponse(
        posts=[post],
        result_count=1,
        newest_id="42",
        oldest_id="42",
        next_token="next_abc",
    )

    hermes_tools.configure_defaults(default_max_results=25, default_sort_order="relevancy")
    with patch("x_search.hermes_tools._get_client", return_value=mock_client):
        raw = hermes_tools.search_recent_posts(
            {"query": "hermes"},
            task_id="t1",
            session_id="s1",
            conversation_id="c1",
            turn_origin="plugin_fork:x-search",
        )

    mock_client.search_recent.assert_awaited_once_with(
        query="hermes",
        max_results=25,
        next_token=None,
        sort_order="relevancy",
    )
    data = json.loads(raw)
    assert data["scope"] == "recent"
    assert data["result_count"] == 1
    assert data["next_token"] == "next_abc"
    assert data["posts"][0]["author"]["username"] == "alice"
    assert data["posts"][0]["metrics"]["like_count"] == 10
    assert data["posts"][0]["url"] == "https://x.com/alice/status/42"


def test_search_full_archive_posts_success() -> None:
    mock_client = AsyncMock(spec=XClient)
    mock_client.search_all.return_value = SearchResponse(posts=[], result_count=0)

    with patch("x_search.hermes_tools._get_client", return_value=mock_client):
        raw = hermes_tools.search_full_archive_posts(
            {
                "query": "python",
                "start_time": "2020-01-01T00:00:00Z",
                "end_time": "2020-01-02T00:00:00Z",
                "max_results": 50,
            }
        )

    data = json.loads(raw)
    assert data["scope"] == "full_archive"
    assert data["result_count"] == 0
    assert data["posts"] == []


def test_get_post_counts_success() -> None:
    mock_client = AsyncMock(spec=XClient)
    bucket = CountBucket(
        start=datetime(2026, 11, 29, 0, 0, tzinfo=UTC),
        end=datetime(2026, 11, 30, 0, 0, tzinfo=UTC),
        tweet_count=123,
    )
    mock_client.get_counts.return_value = PostCountsResponse(
        total_count=123,
        granularity="day",
        buckets=[bucket],
    )

    with patch("x_search.hermes_tools._get_client", return_value=mock_client):
        raw = hermes_tools.get_post_counts({"query": "hermes", "full_archive": True})

    data = json.loads(raw)
    assert data["scope"] == "full_archive"
    assert data["total_count"] == 123
    assert data["buckets"][0]["tweet_count"] == 123


def test_get_post_success() -> None:
    mock_client = AsyncMock(spec=XClient)
    mock_client.get_post.return_value = Post(
        id="1840000000000000001",
        text="Single post",
        author=Author(id="9", username="bob", name="Bob"),
    )

    with patch("x_search.hermes_tools._get_client", return_value=mock_client):
        raw = hermes_tools.get_post({"post_id_or_url": "1840000000000000001"})

    data = json.loads(raw)
    assert data["post"]["id"] == "1840000000000000001"
    assert data["post"]["author"]["username"] == "bob"


def test_check_rate_limits_success() -> None:
    mock_client = MagicMock(spec=XClient)
    reset_at = datetime.now(UTC) + timedelta(seconds=60)
    mock_client.get_rate_limit_status.return_value = RateLimitStatus(
        limit=180,
        remaining=175,
        reset_at=reset_at,
    )

    with patch("x_search.hermes_tools._get_client", return_value=mock_client):
        raw = hermes_tools.check_rate_limits({"endpoint": "SEARCH"})

    mock_client.get_rate_limit_status.assert_called_once_with("search", fallback_to_last=False)
    data = json.loads(raw)
    assert data["endpoint"] == "search"
    assert data["limit"] == 180
    assert data["remaining"] == 175
    assert data["tracked"] is True
    assert isinstance(data["reset_seconds"], int)


def test_handlers_never_raise_and_return_error_json() -> None:
    # 1. Missing credentials
    raw = hermes_tools.search_recent_posts({"query": "python"})
    data = json.loads(raw)
    assert data["code"] == "missing_credentials"

    # 2. Validation error (empty query)
    raw = hermes_tools.search_recent_posts({"query": "   "})
    data = json.loads(raw)
    assert data["code"] == "validation_error"

    # 3. Invalid argument type (bool for max_results)
    raw = hermes_tools.search_recent_posts({"query": "python", "max_results": True})
    data = json.loads(raw)
    assert data["code"] == "invalid_arguments"

    # 4. Rate limit error with reset_seconds
    mock_client = AsyncMock(spec=XClient)
    reset_at = datetime.now(UTC) + timedelta(seconds=45)
    mock_client.search_recent.side_effect = XRateLimitError(
        "Rate limit exceeded",
        rate_limit=RateLimitStatus(limit=180, remaining=0, reset_at=reset_at),
    )
    with patch("x_search.hermes_tools._get_client", return_value=mock_client):
        data = json.loads(hermes_tools.search_recent_posts({"query": "python"}))
    assert data["code"] == "rate_limit_exceeded"
    assert isinstance(data["reset_seconds"], int)

    # 5. Auth error on full archive includes tier hint
    mock_client.search_all.side_effect = XAPIAuthError("Forbidden")
    with patch("x_search.hermes_tools._get_client", return_value=mock_client):
        data = json.loads(hermes_tools.search_full_archive_posts({"query": "python"}))
    assert data["code"] == "auth_error"
    assert "Pro or Academic" in data["hint"]

    # 6. Generic XAPIError
    mock_client.get_post.side_effect = XAPIError("Upstream 503")
    with patch("x_search.hermes_tools._get_client", return_value=mock_client):
        data = json.loads(hermes_tools.get_post({"post_id_or_url": "123"}))
    assert data["code"] == "api_error"

    # 7. Unexpected exception
    mock_client.get_counts.side_effect = RuntimeError("boom")
    with patch("x_search.hermes_tools._get_client", return_value=mock_client):
        data = json.loads(hermes_tools.get_post_counts({"query": "python"}))
    assert data["code"] == "unexpected_error"
    assert "boom" in data["error"]

    # 8. XCredentialsError from _get_client
    with patch("x_search.hermes_tools._get_client", side_effect=XCredentialsError("no token")):
        data = json.loads(hermes_tools.check_rate_limits({}))
    assert data["code"] == "missing_credentials"


class _RichContext(_FakeContext):
    """Full PluginContext double supporting metadata, commands, CLI, and on_unload."""

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        super().__init__(config=config)
        self.commands: dict[str, dict[str, Any]] = {}
        self.cli_commands: dict[str, dict[str, Any]] = {}
        self.unload_callbacks: list[Any] = []

    def register_tool(
        self,
        *,
        name: str,
        toolset: str,
        schema: dict[str, Any],
        handler: Any,
        check_fn: Any = None,
        requires_env: list[str] | None = None,
        emoji: str | None = None,
    ) -> None:
        self.tools.append(
            {
                "name": name,
                "toolset": toolset,
                "schema": schema,
                "handler": handler,
                "check_fn": check_fn,
                "requires_env": requires_env,
                "emoji": emoji,
            }
        )

    def register_command(
        self,
        name: str,
        handler: Any,
        *,
        description: str = "",
        args_hint: str = "",
        busy_policy: str = "",
    ) -> None:
        self.commands[name] = {
            "handler": handler,
            "description": description,
            "args_hint": args_hint,
            "busy_policy": busy_policy,
        }

    def register_cli_command(
        self,
        name: str,
        *,
        help: str = "",
        setup_fn: Any = None,
        handler_fn: Any = None,
        description: str = "",
    ) -> None:
        self.cli_commands[name] = {
            "help": help,
            "setup_fn": setup_fn,
            "handler_fn": handler_fn,
            "description": description,
        }

    def on_unload(self, callback: Any) -> None:
        self.unload_callbacks.append(callback)


def test_register_passes_requires_env_and_emoji_when_supported() -> None:
    ctx = _RichContext()
    hermes_plugin.register(ctx, plugin_dir=REPO_ROOT)

    assert len(ctx.tools) == 5
    for entry in ctx.tools:
        assert entry["requires_env"] == ["X_BEARER_TOKEN"]
        assert entry["emoji"] == "🔍"


def test_on_unload_closes_pooled_clients_and_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_scoped_secret_env(monkeypatch, {"X_BEARER_TOKEN": "unload_test_token_123456"})
    ctx = _RichContext()
    hermes_plugin.register(ctx, plugin_dir=REPO_ROOT)

    assert len(ctx.unload_callbacks) == 1
    unload_cb = ctx.unload_callbacks[0]

    def _ok_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [], "meta": {"result_count": 0}})

    real_async_client = httpx.AsyncClient

    def _patched_async_client(**kwargs: Any) -> httpx.AsyncClient:
        return real_async_client(transport=httpx.MockTransport(_ok_handler), **kwargs)

    with patch("x_search.client.httpx.AsyncClient", side_effect=_patched_async_client):
        raw = hermes_tools.search_recent_posts({"query": "unload"})
    assert json.loads(raw)["result_count"] == 0
    assert len(hermes_tools._client_leases) == 1
    runner = hermes_tools._active_runner
    assert runner is not None
    assert runner._thread.is_alive()

    with patch.object(
        desktop_api,
        "close_all_desktop_clients_sync",
        wraps=desktop_api.close_all_desktop_clients_sync,
    ) as mock_desktop_close:
        unload_cb()

    mock_desktop_close.assert_called_once()
    assert len(hermes_tools._client_leases) == 0
    assert hermes_tools._active_runner is None
    assert not runner._thread.is_alive()


def test_live_get_config_updates_without_reregistering() -> None:
    live_cfg: dict[str, Any] = {
        "default_max_results": 12,
        "default_sort_order": "recency",
        "log_level": "INFO",
        "log_requests": True,
    }
    ctx = _RichContext(config=live_cfg)
    hermes_plugin.register(ctx, plugin_dir=REPO_ROOT)

    mock_client = AsyncMock(spec=XClient)
    mock_client.search_recent.return_value = SearchResponse(posts=[], result_count=0)

    with patch("x_search.hermes_tools._get_client", return_value=mock_client):
        hermes_tools.search_recent_posts({"query": "first"})
    mock_client.search_recent.assert_awaited_once_with(
        query="first",
        max_results=12,
        next_token=None,
        sort_order="recency",
    )
    assert logging_state.get_logging_config() == {"log_level": "INFO", "log_requests": True}

    # Mutate live config without calling register() again
    live_cfg["default_max_results"] = 40
    live_cfg["default_sort_order"] = "relevancy"
    live_cfg["log_level"] = "DEBUG"
    live_cfg["log_requests"] = False

    mock_client.search_recent.reset_mock()
    with patch("x_search.hermes_tools._get_client", return_value=mock_client):
        hermes_tools.search_recent_posts({"query": "second"})
    mock_client.search_recent.assert_awaited_once_with(
        query="second",
        max_results=40,
        next_token=None,
        sort_order="relevancy",
    )
    assert logging_state.get_logging_config() == {"log_level": "DEBUG", "log_requests": False}


def test_slash_command_registration_and_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _RichContext()
    hermes_plugin.register(ctx, plugin_dir=REPO_ROOT)

    assert "x-search" in ctx.commands
    cmd = ctx.commands["x-search"]
    assert cmd["args_hint"] == "<query|status|limits>"
    assert cmd["busy_policy"] == "dispatch"
    handler = cmd["handler"]

    # Empty args and help return usage text
    help_empty = handler("")
    assert "Usage: /x-search" in help_empty
    assert "/x-search status" in help_empty
    assert "/x-search limits" in help_empty
    assert handler("--help") == help_empty

    # Status without credentials
    status_missing = handler("status")
    assert "missing credentials" in status_missing

    # Status with credentials
    _install_scoped_secret_env(monkeypatch, {"X_BEARER_TOKEN": "abcd1234567890wxyz"})
    status_ready = handler("status")
    assert "ready" in status_ready
    assert "abcd...wxyz" in status_ready
    assert "1234567890" not in status_ready

    # Limits
    mock_client = MagicMock(spec=XClient)
    reset_at = datetime.now(UTC) + timedelta(seconds=120)

    def _rl_side_effect(ep: str, *, fallback_to_last: bool = True) -> RateLimitStatus:
        if ep == "search":
            return RateLimitStatus(limit=180, remaining=170, reset_at=reset_at)
        return RateLimitStatus()

    mock_client.get_rate_limit_status.side_effect = _rl_side_effect
    with patch("x_search.hermes_tools._get_client", return_value=mock_client):
        limits_out = handler("limits")
    assert "search: 170/180 remaining" in limits_out
    assert "counts: not queried yet" in limits_out

    # Query search
    search_client = AsyncMock(spec=XClient)
    search_client.search_recent.return_value = SearchResponse(
        posts=[
            Post(
                id="101",
                text="Hermes slash search works",
                author=Author(id="1", username="alice", name="Alice"),
            )
        ],
        result_count=1,
    )
    with patch("x_search.hermes_tools._get_client", return_value=search_client):
        query_out = handler("hermes agent")
    assert "Found 1 recent post(s)" in query_out
    assert "@alice: Hermes slash search works" in query_out
    assert "https://x.com/alice/status/101" in query_out


def test_cli_subcommand_registration_and_dispatch(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _install_scoped_secret_env(monkeypatch, {"X_BEARER_TOKEN": "cli_tok_1234567890"})
    ctx = _RichContext()
    hermes_plugin.register(ctx, plugin_dir=REPO_ROOT)

    assert "x-search" in ctx.cli_commands
    cli_entry = ctx.cli_commands["x-search"]
    setup_fn = cli_entry["setup_fn"]
    handler_fn = cli_entry["handler_fn"]

    parser = argparse.ArgumentParser(prog="hermes x-search")
    setup_fn(parser)

    # 1. status
    rc = handler_fn(parser.parse_args(["status"]))
    assert rc == 0
    assert "x-search status: ready" in capsys.readouterr().out

    # 2. limits (all and single endpoint)
    mock_client = MagicMock(spec=XClient)
    mock_client.get_rate_limit_status.return_value = RateLimitStatus()
    with patch("x_search.hermes_tools._get_client", return_value=mock_client):
        rc_all = handler_fn(parser.parse_args(["limits"]))
        out_all = capsys.readouterr().out
        rc_one = handler_fn(parser.parse_args(["limits", "search"]))
        out_one = capsys.readouterr().out
    assert rc_all == 0
    assert "x-search rate limits:" in out_all
    assert rc_one == 0
    assert json.loads(out_one)["endpoint"] == "search"

    # 3. test (success and failure)
    with patch.object(
        desktop_api,
        "test_connection",
        new=AsyncMock(return_value={"ok": True, "latency_ms": 12}),
    ):
        rc_ok = handler_fn(parser.parse_args(["test"]))
    assert rc_ok == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    with patch.object(
        desktop_api,
        "test_connection",
        new=AsyncMock(return_value={"ok": False, "error": "Unauthorized"}),
    ):
        rc_fail = handler_fn(parser.parse_args(["test"]))
    assert rc_fail == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False

    # 4. search
    search_client = AsyncMock(spec=XClient)
    search_client.search_recent.return_value = SearchResponse(
        posts=[Post(id="55", text="CLI post")],
        result_count=1,
    )
    with patch("x_search.hermes_tools._get_client", return_value=search_client):
        rc_search = handler_fn(
            parser.parse_args(
                ["search", "python", "--max-results", "15", "--sort-order", "relevancy"]
            )
        )
    assert rc_search == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["result_count"] == 1
    search_client.search_recent.assert_awaited_once_with(
        query="python",
        max_results=15,
        next_token=None,
        sort_order="relevancy",
    )


def test_get_post_counts_forwards_next_token() -> None:
    mock_client = AsyncMock(spec=XClient)
    mock_client.get_counts.return_value = PostCountsResponse(
        total_count=50,
        granularity="hour",
        buckets=[],
        next_token="page_3_tok",
    )

    with patch("x_search.hermes_tools._get_client", return_value=mock_client):
        raw = hermes_tools.get_post_counts(
            {
                "query": "hermes",
                "granularity": "hour",
                "next_token": "page_2_tok",
            }
        )

    mock_client.get_counts.assert_awaited_once_with(
        query="hermes",
        granularity="hour",
        start_time=None,
        end_time=None,
        full_archive=False,
        next_token="page_2_tok",
    )
    data = json.loads(raw)
    assert data["next_token"] == "page_3_tok"


def test_search_recent_posts_forwards_start_time_and_end_time() -> None:
    mock_client = AsyncMock(spec=XClient)
    mock_client.search_recent.return_value = SearchResponse(posts=[], result_count=0)

    with patch("x_search.hermes_tools._get_client", return_value=mock_client):
        raw = hermes_tools.search_recent_posts(
            {
                "query": "hermes",
                "start_time": "2026-11-25T00:00:00Z",
                "end_time": "2026-11-30T00:00:00Z",
            }
        )

    mock_client.search_recent.assert_awaited_once_with(
        query="hermes",
        max_results=10,
        next_token=None,
        sort_order="recency",
        start_time="2026-11-25T00:00:00Z",
        end_time="2026-11-30T00:00:00Z",
    )
    assert json.loads(raw)["scope"] == "recent"


def test_check_rate_limits_does_not_fallback_to_other_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("X_BEARER_TOKEN", "rl_isolation_token_123")
    client = XClient(bearer_token="rl_isolation_token_123")
    client._update_rate_limit(
        "search",
        httpx.Headers(
            {
                "x-rate-limit-limit": "180",
                "x-rate-limit-remaining": "175",
                "x-rate-limit-reset": "1890000000",
            }
        ),
    )

    with patch("x_search.hermes_tools._get_client", return_value=client):
        search_rl = json.loads(hermes_tools.check_rate_limits({"endpoint": "search"}))
        counts_rl = json.loads(hermes_tools.check_rate_limits({"endpoint": "counts"}))

    assert search_rl["tracked"] is True
    assert search_rl["limit"] == 180
    assert search_rl["remaining"] == 175

    assert counts_rl["tracked"] is False
    assert counts_rl["limit"] is None
    assert counts_rl["remaining"] is None


def test_tool_calls_record_activity_only_when_log_requests_enabled() -> None:
    mock_client = AsyncMock(spec=XClient)
    mock_client.search_recent.return_value = SearchResponse(posts=[], result_count=0)

    logging_state.clear_log_entries()
    logging_state.apply_logging_config(log_level="INFO", log_requests=True)
    with patch("x_search.hermes_tools._get_client", return_value=mock_client):
        hermes_tools.search_recent_posts({"query": "recorded_query"})

    entries = logging_state.get_log_entries()
    assert any(
        "search_recent_posts" in e["message"] and "recorded_query" in e["message"] for e in entries
    )

    logging_state.clear_log_entries()
    logging_state.apply_logging_config(log_level="INFO", log_requests=False)
    with patch("x_search.hermes_tools._get_client", return_value=mock_client):
        hermes_tools.search_recent_posts({"query": "suppressed_query"})

    assert logging_state.get_log_entries() == []


def test_redact_secrets_survives_unscoped_secret_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class UnscopedSecretError(RuntimeError):
        pass

    fake_agent = types.ModuleType("agent")
    fake_secret_scope = types.ModuleType("agent.secret_scope")

    def _boom(_name: str) -> str:
        raise UnscopedSecretError("Secret access outside active profile scope")

    fake_secret_scope.get_secret = _boom  # type: ignore[attr-defined]
    fake_agent.secret_scope = fake_secret_scope  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "agent", fake_agent)
    monkeypatch.setitem(sys.modules, "agent.secret_scope", fake_secret_scope)
    monkeypatch.setenv("X_BEARER_TOKEN", "env_secret_value_9999")

    redacted = logging_state._redact_secrets(
        "Authorization: Bearer inline_tok_abc token=env_secret_value_9999"
    )
    assert "inline_tok_abc" not in redacted
    assert "Bearer [REDACTED]" in redacted
    # Must NOT read os.environ when secret_scope raises UnscopedSecretError.
    assert "env_secret_value_9999" in redacted


def test_hermes_tools_config_and_defaults_isolated_by_profile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active_home = {"value": "/tmp/hermes-profile-a"}
    fake_agent = types.ModuleType("agent")
    fake_secret_scope = types.ModuleType("agent.secret_scope")
    fake_secret_scope.current_secret_scope_home = lambda: active_home["value"]  # type: ignore[attr-defined]
    fake_secret_scope.get_secret = lambda _name: None  # type: ignore[attr-defined]
    fake_agent.secret_scope = fake_secret_scope  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "agent", fake_agent)
    monkeypatch.setitem(sys.modules, "agent.secret_scope", fake_secret_scope)

    ctx_a = _FakeContext({"default_max_results": 50, "default_sort_order": "relevancy"})
    hermes_plugin.register(ctx_a, plugin_dir=REPO_ROOT)

    active_home["value"] = "/tmp/hermes-profile-b"
    ctx_b = _FakeContext({"default_max_results": 15, "default_sort_order": "recency"})
    hermes_plugin.register(ctx_b, plugin_dir=REPO_ROOT)

    assert hermes_tools._get_default_max_results() == 15
    assert hermes_tools._get_default_sort_order() == "recency"

    active_home["value"] = "/tmp/hermes-profile-a"
    assert hermes_tools._get_default_max_results() == 50
    assert hermes_tools._get_default_sort_order() == "relevancy"


def test_entry_point_registration_falls_back_to_bundled_skills(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Build a fake site-packages layout without a repo-root skills/ directory
    fake_pkg_root = tmp_path / "site-packages" / "x_search"
    bundled_skill_md = fake_pkg_root / "_bundled_skills" / "x-search" / "SKILL.md"
    bundled_skill_md.parent.mkdir(parents=True)
    bundled_skill_md.write_text("---\nname: x-search\n---\n", encoding="utf-8")

    fake_plugin_file = fake_pkg_root / "hermes_plugin.py"
    fake_plugin_file.write_text("# stub\n", encoding="utf-8")

    monkeypatch.setattr(hermes_plugin, "__file__", str(fake_plugin_file))
    monkeypatch.setattr(hermes_plugin.importlib.resources, "files", lambda _pkg: fake_pkg_root)

    ctx = _FakeContext()
    hermes_plugin.register(ctx, plugin_dir=None)

    assert len(ctx.tools) == 5
    assert ctx.skills == [("x-search", bundled_skill_md)]


def test_cross_manifest_version_consistency() -> None:
    pyproject_data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pyproject_ver = pyproject_data["project"]["version"]

    plugin_yaml_text = (REPO_ROOT / "plugin.yaml").read_text(encoding="utf-8")
    yaml_match = re.search(r"^version:\s*[\"']?([^\"'\s]+)[\"']?\s*$", plugin_yaml_text, re.M)
    assert yaml_match is not None, "version not found in plugin.yaml"
    plugin_yaml_ver = yaml_match.group(1)

    plugin_json_ver = json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))["version"]
    dashboard_manifest_ver = json.loads(
        (REPO_ROOT / "dashboard" / "manifest.json").read_text(encoding="utf-8")
    )["version"]

    skill_text = (REPO_ROOT / "skills" / "x-search" / "SKILL.md").read_text(encoding="utf-8")
    fm_match = re.match(r"^---\n(.*?)\n---", skill_text, re.S)
    assert fm_match is not None, "frontmatter not found in skills/x-search/SKILL.md"
    skill_ver_match = re.search(r"^version:\s*[\"']?([^\"'\s]+)[\"']?\s*$", fm_match.group(1), re.M)
    assert skill_ver_match is not None, "version not found in SKILL.md frontmatter"
    skill_ver = skill_ver_match.group(1)

    versions = {
        "pyproject.toml": pyproject_ver,
        "plugin.yaml": plugin_yaml_ver,
        "plugin.json": plugin_json_ver,
        "dashboard/manifest.json": dashboard_manifest_ver,
        "skills/x-search/SKILL.md": skill_ver,
    }
    assert len(set(versions.values())) == 1, f"Version mismatch across manifests: {versions}"


def test_hermes_real_path_plugin_and_skill_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("hermes_cli")
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))

    from hermes_cli import plugins as hermes_plugins_cli

    validate_fn = getattr(hermes_plugins_cli, "validate_plugin", None)
    if callable(validate_fn):
        result = validate_fn(REPO_ROOT)
        assert getattr(result, "ok", True) is True

    lint_skill = getattr(hermes_plugins_cli, "lint_skill", None)
    if callable(lint_skill):
        skill_res = lint_skill(REPO_ROOT / "skills" / "x-search" / "SKILL.md")
        assert getattr(skill_res, "ok", True) is True


def test_hermes_tools_and_slash_status_reject_malformed_scoped_secret(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    bad_secret = "hermes_scoped_secret_888\r\nX-Injected: 1"
    _install_scoped_secret_env(monkeypatch, {"X_BEARER_TOKEN": bad_secret})

    caplog.set_level(logging.DEBUG, logger="x_search")
    logging_state.clear_log_entries()
    logging_state.apply_logging_config(log_level="DEBUG", log_requests=True)

    with patch("x_search.client.httpx.AsyncClient") as mock_http:
        tool_outputs = [
            json.loads(hermes_tools.search_recent_posts({"query": "hermes"})),
            json.loads(hermes_tools.search_full_archive_posts({"query": "hermes"})),
            json.loads(hermes_tools.get_post_counts({"query": "hermes"})),
            json.loads(hermes_tools.get_post({"post_id_or_url": "1840000000000000001"})),
            json.loads(hermes_tools.check_rate_limits({"endpoint": "search"})),
        ]
        slash_status = hermes_plugin._format_slash_status()

    mock_http.assert_not_called()

    for data in tool_outputs:
        assert data["code"] == "invalid_credentials"
        serialized = json.dumps(data)
        assert "hermes_scoped_secret_888" not in serialized
        assert "X-Injected" not in serialized

    assert "invalid credentials" in slash_status
    assert "hermes_scoped_secret_888" not in slash_status
    assert "X-Injected" not in slash_status

    ring_text = "\n".join(e["message"] for e in logging_state.get_log_entries())
    assert "hermes_scoped_secret_888" not in caplog.text
    assert "X-Injected" not in caplog.text
    assert "hermes_scoped_secret_888" not in ring_text
    assert "X-Injected" not in ring_text


def test_async_runner_propagates_contextvars_for_profile_log_isolation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import contextvars

    default_home = str((tmp_path / "profile-default").resolve())
    beta_home = str((tmp_path / "profile-beta").resolve())

    scope_home_var: contextvars.ContextVar[str] = contextvars.ContextVar(
        "test_scope_home", default=default_home
    )
    secrets_by_home = {
        default_home: "default_tok_123456",
        beta_home: "beta_tok_654321",
    }

    fake_agent = types.ModuleType("agent")
    fake_secret_scope = types.ModuleType("agent.secret_scope")
    fake_secret_scope.current_secret_scope_home = lambda: scope_home_var.get()  # type: ignore[attr-defined]
    fake_secret_scope.get_secret = (  # type: ignore[attr-defined]
        lambda name: secrets_by_home.get(scope_home_var.get()) if name == "X_BEARER_TOKEN" else None
    )
    fake_agent.secret_scope = fake_secret_scope  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "agent", fake_agent)
    monkeypatch.setitem(sys.modules, "agent.secret_scope", fake_secret_scope)

    logging_state.reset_all_state()
    logging_state.apply_logging_config(
        log_level="DEBUG", log_requests=True, profile_key=default_home
    )
    logging_state.apply_logging_config(log_level="DEBUG", log_requests=True, profile_key=beta_home)

    real_async_client = httpx.AsyncClient
    with patch(
        "x_search.client.httpx.AsyncClient",
        side_effect=lambda **kw: real_async_client(
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(200, json={"data": [], "meta": {"result_count": 0}})
            ),
            **kw,
        ),
    ):
        ctx_token = scope_home_var.set(beta_home)
        try:
            raw = hermes_tools.search_recent_posts({"query": "ctxvar_isolation"})
        finally:
            scope_home_var.reset(ctx_token)

    assert json.loads(raw)["result_count"] == 0

    default_entries = logging_state.get_log_entries(profile_key=default_home)
    beta_entries = logging_state.get_log_entries(profile_key=beta_home)
    assert default_entries == []
    assert any(e["logger"] == "x_search.client" for e in beta_entries)


def test_redact_secrets_handles_quoted_multiline_and_escaped_bearer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_scoped_secret_env(monkeypatch, {"X_BEARER_TOKEN": "part1_secret\r\npart2_secret"})
    quoted = "Illegal header value b'Bearer part1_secret\r\npart2_secret'"
    redacted_quoted = logging_state._redact_secrets(quoted)
    assert "part1_secret" not in redacted_quoted
    assert "part2_secret" not in redacted_quoted

    escaped = "Illegal header value b'Bearer part1_secret\\r\\npart2_secret'"
    redacted_escaped = logging_state._redact_secrets(escaped)
    assert "part1_secret" not in redacted_escaped
    assert "part2_secret" not in redacted_escaped
