"""Unit tests for native Hermes Agent plugin integration."""

from __future__ import annotations

import importlib.util
import json
import sys
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from x_search import hermes_plugin, hermes_tools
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
    monkeypatch.delenv("X_BEARER_TOKEN", raising=False)
    monkeypatch.delenv("TWITTER_BEARER_TOKEN", raising=False)
    yield
    hermes_tools.reset_runtime()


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
        assert entry["toolset"] == "x_search"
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


def test_has_credentials_checks_env_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    assert hermes_tools.has_credentials() is False

    monkeypatch.setenv("TWITTER_BEARER_TOKEN", "tw_tok")
    assert hermes_tools.has_credentials() is True

    monkeypatch.delenv("TWITTER_BEARER_TOKEN")
    monkeypatch.setenv("X_BEARER_TOKEN", "x_tok")
    assert hermes_tools.has_credentials() is True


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

    mock_client.get_rate_limit_status.assert_called_once_with("search")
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
