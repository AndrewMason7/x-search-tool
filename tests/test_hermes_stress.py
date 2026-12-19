"""Stress tests for the native Hermes Agent plugin runtime and handlers."""

from __future__ import annotations

import json
import sys
import threading
import time
import types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import pytest

from x_search import hermes_plugin, hermes_tools
from x_search.client import XClient

REPO_ROOT = Path(__file__).resolve().parent.parent


def _runner_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name == "x-search-async-runner" and t.is_alive()]


def _make_mock_transport_client(
    handler: Any,
    *,
    bearer_token: str = "stress_token",
    max_retries: int = 0,
) -> XClient:
    transport = httpx.MockTransport(handler)
    http_client = httpx.AsyncClient(transport=transport)
    return XClient(
        bearer_token=bearer_token,
        http_client=http_client,
        max_retries=max_retries,
        backoff_base=0.0001,
        timeout=5.0,
    )


def _ok_search_payload(count: int = 2) -> dict[str, Any]:
    posts = [
        {
            "id": str(1840000000000000000 + i),
            "text": f"Stress post #{i} #Python",
            "created_at": "2026-11-30T12:00:00.000Z",
            "author_id": "2244994945",
            "public_metrics": {
                "retweet_count": i,
                "reply_count": 1,
                "like_count": i * 10,
                "quote_count": 0,
                "impression_count": i * 100,
            },
        }
        for i in range(count)
    ]
    return {
        "data": posts,
        "includes": {
            "users": [
                {
                    "id": "2244994945",
                    "name": "Stress User",
                    "username": "stressuser",
                    "verified": True,
                }
            ]
        },
        "meta": {"result_count": count, "next_token": "next_stress_tok"},
    }


def _ok_counts_payload() -> dict[str, Any]:
    return {
        "data": [
            {
                "start": "2026-11-29T00:00:00.000Z",
                "end": "2026-11-30T00:00:00.000Z",
                "tweet_count": 42,
            }
        ],
        "meta": {"total_tweet_count": 42},
    }


def _ok_single_post_payload() -> dict[str, Any]:
    return {
        "data": {
            "id": "1840000000000000001",
            "text": "Single stress post",
            "created_at": "2026-11-30T12:00:00.000Z",
            "author_id": "2244994945",
        },
        "includes": {
            "users": [
                {
                    "id": "2244994945",
                    "name": "Stress User",
                    "username": "stressuser",
                    "verified": False,
                }
            ]
        },
    }


def _router_handler(request: httpx.Request) -> httpx.Response:
    headers = {
        "x-rate-limit-limit": "180",
        "x-rate-limit-remaining": "179",
        "x-rate-limit-reset": "1800000000",
    }
    path = request.url.path
    if path.endswith("/tweets/search/recent"):
        return httpx.Response(200, json=_ok_search_payload(2), headers=headers)
    if path.endswith("/tweets/search/all"):
        return httpx.Response(200, json=_ok_search_payload(3), headers=headers)
    if path.endswith("/tweets/counts/recent") or path.endswith("/tweets/counts/all"):
        return httpx.Response(200, json=_ok_counts_payload(), headers=headers)
    if "/tweets/" in path:
        return httpx.Response(200, json=_ok_single_post_payload(), headers=headers)
    return httpx.Response(404, json={"detail": "Not found"})


@pytest.fixture(autouse=True)
def _clean_runtime(monkeypatch: pytest.MonkeyPatch) -> Any:
    hermes_tools.reset_runtime()
    monkeypatch.setenv("X_BEARER_TOKEN", "stress_token_initial")
    yield
    hermes_tools.reset_runtime()


def test_high_concurrency_32_threads_320_calls() -> None:
    """32 threads firing 320 mixed tool calls through one shared XClient & _AsyncRunner."""
    client = _make_mock_transport_client(_router_handler)

    def _call(idx: int) -> dict[str, Any]:
        op = idx % 5
        if op == 0:
            raw = hermes_tools.search_recent_posts({"query": f"python {idx}"}, task_id=f"t-{idx}")
        elif op == 1:
            raw = hermes_tools.search_full_archive_posts({"query": f"archive {idx}"})
        elif op == 2:
            raw = hermes_tools.get_post_counts({"query": f"counts {idx}"})
        elif op == 3:
            raw = hermes_tools.get_post({"post_id_or_url": "1840000000000000001"})
        else:
            raw = hermes_tools.check_rate_limits({"endpoint": "search"})
        return json.loads(raw)

    with patch("x_search.hermes_tools._get_client", return_value=client):
        with ThreadPoolExecutor(max_workers=32) as pool:
            results = list(pool.map(_call, range(320)))

    assert len(results) == 320
    for idx, res in enumerate(results):
        assert "error" not in res, f"Unexpected error on call {idx}: {res}"
        op = idx % 5
        if op == 0:
            assert res["scope"] == "recent"
            assert res["result_count"] == 2
        elif op == 1:
            assert res["scope"] == "full_archive"
            assert res["result_count"] == 3
        elif op == 2:
            assert res["total_count"] == 42
        elif op == 3:
            assert res["post"]["id"] == "1840000000000000001"
        else:
            assert res["endpoint"] == "search"

    # Exactly one lazy background runner thread should exist.
    assert len(_runner_threads()) == 1


def test_concurrent_token_rotation_under_load(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rotate X_BEARER_TOKEN mid-flight while 16 threads hammer _get_client()."""
    seen_tokens: list[str] = []
    seen_lock = threading.Lock()

    def _capture_handler(request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("authorization", "")
        with seen_lock:
            seen_tokens.append(auth)
        return httpx.Response(200, json=_ok_search_payload(1))

    def _build_mock_client(
        bearer_token: str | None = None,
        user_agent: str | None = None,
        **kwargs: Any,
    ) -> XClient:
        return _make_mock_transport_client(
            _capture_handler,
            bearer_token=bearer_token or "fallback",
        )

    tokens = [f"rot_tok_{i}" for i in range(6)]
    active_token = {"value": tokens[0]}
    fake_agent = types.ModuleType("agent")
    fake_secret_scope = types.ModuleType("agent.secret_scope")
    fake_secret_scope.get_secret = (  # type: ignore[attr-defined]
        lambda name: active_token["value"] if name == "X_BEARER_TOKEN" else None
    )
    fake_agent.secret_scope = fake_secret_scope  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "agent", fake_agent)
    monkeypatch.setitem(sys.modules, "agent.secret_scope", fake_secret_scope)
    stop_flag = threading.Event()

    def _rotator() -> None:
        for tok in tokens:
            active_token["value"] = tok
            time.sleep(0.005)
        stop_flag.set()

    def _worker(idx: int) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        while not stop_flag.is_set() or len(out) < 5:
            raw = hermes_tools.search_recent_posts({"query": f"rotate {idx}"})
            out.append(json.loads(raw))
            if len(out) >= 25:
                break
        return out

    with patch("x_search.hermes_tools.XClient", side_effect=_build_mock_client):
        rot_thread = threading.Thread(target=_rotator)
        rot_thread.start()
        with ThreadPoolExecutor(max_workers=16) as pool:
            worker_batches = list(pool.map(_worker, range(16)))
        rot_thread.join(timeout=5.0)

    all_results = [item for batch in worker_batches for item in batch]
    assert len(all_results) >= 80
    for res in all_results:
        assert "error" not in res
        assert res["result_count"] == 1

    # After rotation settles, _get_client() must hold the final token.
    with patch("x_search.hermes_tools.XClient", side_effect=_build_mock_client):
        final_client = hermes_tools._get_client()
        assert final_client.bearer_token == tokens[-1]


@pytest.mark.asyncio
async def test_sync_handlers_work_inside_active_asyncio_loop() -> None:
    """Calling sync Hermes handlers from an async thread must not deadlock or raise."""
    client = _make_mock_transport_client(_router_handler)
    with patch("x_search.hermes_tools._get_client", return_value=client):
        res1 = json.loads(hermes_tools.search_recent_posts({"query": "asyncio"}))
        res2 = json.loads(hermes_tools.get_post({"post_id_or_url": "1840000000000000001"}))

    assert res1["result_count"] == 2
    assert res2["post"]["id"] == "1840000000000000001"


def test_rate_limit_and_upstream_failure_storm() -> None:
    """Concurrent upstream 429, 500, 401, bad JSON, and timeouts never raise."""
    counter = {"n": 0}
    lock = threading.Lock()

    def _chaos_handler(request: httpx.Request) -> httpx.Response:
        with lock:
            idx = counter["n"]
            counter["n"] += 1
        mode = idx % 5
        if mode == 0:
            return httpx.Response(
                429,
                json={"title": "Too Many Requests"},
                headers={"retry-after": "30"},
            )
        if mode == 1:
            return httpx.Response(503, json={"title": "Service Unavailable"})
        if mode == 2:
            return httpx.Response(401, json={"title": "Unauthorized"})
        if mode == 3:
            return httpx.Response(200, content=b"{not-valid-json")
        raise httpx.ReadTimeout("simulated timeout", request=request)

    client = _make_mock_transport_client(_chaos_handler, max_retries=0)

    def _call(idx: int) -> dict[str, Any]:
        return json.loads(hermes_tools.search_recent_posts({"query": f"chaos {idx}"}))

    with patch("x_search.hermes_tools._get_client", return_value=client):
        with ThreadPoolExecutor(max_workers=16) as pool:
            results = list(pool.map(_call, range(100)))

    assert len(results) == 100
    codes = {r.get("code") for r in results}
    assert codes.issubset({"rate_limit_exceeded", "api_error", "auth_error"})
    assert "rate_limit_exceeded" in codes
    assert "api_error" in codes
    assert "auth_error" in codes


@pytest.mark.parametrize(
    ("fn", "bad_args", "expected_code"),
    [
        (hermes_tools.search_recent_posts, None, "invalid_arguments"),
        (hermes_tools.search_recent_posts, ["not", "a", "dict"], "invalid_arguments"),
        (hermes_tools.search_recent_posts, "bad", "invalid_arguments"),
        (hermes_tools.search_recent_posts, {"query": ""}, "validation_error"),
        (hermes_tools.search_recent_posts, {"query": "   \t\n"}, "validation_error"),
        (hermes_tools.search_recent_posts, {"query": "x" * 5000}, "validation_error"),
        (
            hermes_tools.search_recent_posts,
            {"query": "ok", "max_results": True},
            "invalid_arguments",
        ),
        (
            hermes_tools.search_recent_posts,
            {"query": "ok", "max_results": "not_int"},
            "invalid_arguments",
        ),
        (
            hermes_tools.search_full_archive_posts,
            {"query": "ok", "start_time": "not-a-timestamp"},
            "validation_error",
        ),
        (
            hermes_tools.search_full_archive_posts,
            {
                "query": "ok",
                "start_time": "2026-12-01T00:00:00Z",
                "end_time": "2026-01-01T00:00:00Z",
            },
            "validation_error",
        ),
        (hermes_tools.get_post, {"post_id_or_url": ""}, "validation_error"),
        (
            hermes_tools.get_post,
            {"post_id_or_url": "https://evil.com/user/status/123456"},
            "validation_error",
        ),
        (hermes_tools.get_post_counts, {"query": "ok", "granularity": "week"}, "validation_error"),
    ],
)
def test_adversarial_and_fuzz_inputs_never_raise(
    fn: Any,
    bad_args: Any,
    expected_code: str,
) -> None:
    client = _make_mock_transport_client(_router_handler)
    with patch("x_search.hermes_tools._get_client", return_value=client):
        raw = fn(bad_args)
    data = json.loads(raw)
    assert data["code"] == expected_code
    assert isinstance(data["error"], str) and data["error"]


def test_adversarial_unicode_and_injection_payload_roundtrip() -> None:
    """Unicode, emoji, control chars, and XSS/Markdown payloads serialize safely to JSON."""

    def _injection_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "1840000000000000999",
                        "text": '🚀 <script>alert(1)</script>\x00\n> [link](javascript:alert(1)) "quotes"',
                        "created_at": "2026-11-30T12:00:00.000Z",
                        "author_id": "1",
                    }
                ],
                "includes": {
                    "users": [
                        {
                            "id": "1",
                            "name": "Evil \u202e Override",
                            "username": "attacker",
                            "verified": False,
                        }
                    ]
                },
                "meta": {"result_count": 1},
            },
        )

    client = _make_mock_transport_client(_injection_handler)
    with patch("x_search.hermes_tools._get_client", return_value=client):
        raw = hermes_tools.search_recent_posts({"query": "🔥 unicode test"})

    data = json.loads(raw)
    assert data["result_count"] == 1
    assert "<script>alert(1)</script>" in data["posts"][0]["text"]
    assert data["posts"][0]["author"]["name"] == "Evil \u202e Override"


def test_large_payload_500_posts_throughput() -> None:
    """500 hydrated posts from full-archive search serialize cleanly and quickly."""

    def _big_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_ok_search_payload(500))

    client = _make_mock_transport_client(_big_handler)
    start = time.perf_counter()
    with patch("x_search.hermes_tools._get_client", return_value=client):
        raw = hermes_tools.search_full_archive_posts({"query": "big", "max_results": 500})
    elapsed = time.perf_counter() - start

    data = json.loads(raw)
    assert data["result_count"] == 500
    assert len(data["posts"]) == 500
    assert elapsed < 2.0


def test_lifecycle_register_call_reset_no_thread_leaks() -> None:
    """20 register -> tool call -> reset_runtime cycles leave 0 leaked runner threads."""

    class _Ctx:
        def get_config(self, key: str, default: Any = None) -> Any:
            return default

        def register_tool(self, **kwargs: Any) -> None:
            pass

        def register_skill(self, name: str, path: Path) -> None:
            pass

    for i in range(20):
        hermes_plugin.register(_Ctx(), plugin_dir=REPO_ROOT)
        client = _make_mock_transport_client(_router_handler)
        with patch("x_search.hermes_tools._get_client", return_value=client):
            data = json.loads(hermes_tools.search_recent_posts({"query": f"cycle {i}"}))
        assert data["result_count"] == 2
        hermes_tools.reset_runtime()
        assert len(_runner_threads()) == 0


def test_real_internal_client_token_rotation_mid_flight_no_closed_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rotate token while real _internal_client requests are mid-flight (slow transport)."""
    import asyncio

    class _SlowMockTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(0.01)
            return httpx.Response(200, json=_ok_search_payload(1))

    real_async_client = httpx.AsyncClient

    def _patched_async_client(**kwargs: Any) -> httpx.AsyncClient:
        return real_async_client(transport=_SlowMockTransport(), **kwargs)

    tokens = [f"real_rot_{i}" for i in range(6)]
    active_token = {"value": tokens[0]}
    fake_agent = types.ModuleType("agent")
    fake_secret_scope = types.ModuleType("agent.secret_scope")
    fake_secret_scope.get_secret = (  # type: ignore[attr-defined]
        lambda name: active_token["value"] if name == "X_BEARER_TOKEN" else None
    )
    fake_agent.secret_scope = fake_secret_scope  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "agent", fake_agent)
    monkeypatch.setitem(sys.modules, "agent.secret_scope", fake_secret_scope)
    stop_flag = threading.Event()

    def _rotator() -> None:
        for tok in tokens:
            active_token["value"] = tok
            time.sleep(0.008)
        stop_flag.set()

    def _worker(idx: int) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        while not stop_flag.is_set() or len(out) < 4:
            out.append(json.loads(hermes_tools.search_recent_posts({"query": f"slow {idx}"})))
            if len(out) >= 15:
                break
        return out

    with patch("x_search.client.httpx.AsyncClient", side_effect=_patched_async_client):
        rot_thread = threading.Thread(target=_rotator)
        rot_thread.start()
        with ThreadPoolExecutor(max_workers=16) as pool:
            batches = list(pool.map(_worker, range(16)))
        rot_thread.join(timeout=5.0)

    all_res = [r for b in batches for r in b]
    assert len(all_res) >= 64
    for r in all_res:
        assert "error" not in r, f"Mid-flight close error leaked: {r}"
        assert r["result_count"] == 1


def test_async_runner_timeout_cancels_future_and_returns_api_error() -> None:
    """_AsyncRunner.run() timeout cancels the hung coroutine and maps to api_error."""
    import asyncio

    mock_client = _make_mock_transport_client(_router_handler)

    async def _hang(*args: Any, **kwargs: Any) -> Any:
        await asyncio.sleep(5.0)

    mock_client.search_recent = _hang  # type: ignore[method-assign]
    runner = hermes_tools._get_runner()
    orig_run = runner.run

    def _fast_timeout_run(coro: Any, timeout: float = 0.02) -> Any:
        return orig_run(coro, timeout=0.02)

    with (
        patch("x_search.hermes_tools._get_client", return_value=mock_client),
        patch.object(runner, "run", side_effect=_fast_timeout_run),
    ):
        data = json.loads(hermes_tools.search_recent_posts({"query": "timeout"}))

    assert data["code"] == "api_error"
    assert "timed out" in data["error"].lower()


@pytest.mark.parametrize(
    ("fn", "bad_args", "expected_code"),
    [
        (
            hermes_tools.search_recent_posts,
            {"query": "ok", "next_token": 123},
            "validation_error",
        ),
        (
            hermes_tools.search_full_archive_posts,
            {"query": "ok", "start_time": 123},
            "validation_error",
        ),
        (
            hermes_tools.get_post_counts,
            {"query": "ok", "granularity": 123},
            "validation_error",
        ),
        (
            hermes_tools.get_post_counts,
            {"query": "ok", "full_archive": "false"},
            "invalid_arguments",
        ),
        (
            hermes_tools.get_post_counts,
            {"query": "x" * 513, "full_archive": False},
            "validation_error",
        ),
    ],
)
def test_non_string_and_counts_length_validation(
    fn: Any,
    bad_args: Any,
    expected_code: str,
) -> None:
    client = _make_mock_transport_client(_router_handler)
    with patch("x_search.hermes_tools._get_client", return_value=client):
        data = json.loads(fn(bad_args))
    assert data["code"] == expected_code


def test_concurrent_multi_profile_leased_client_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Concurrent alternating multi-profile tokens keep leases, LRU, and quotas isolated."""
    import asyncio

    token_a = "profile_a_secret_token_1111"
    token_b = "profile_b_secret_token_2222"
    ephemeral_tokens = [f"profile_tmp_token_{i:02d}_9999" for i in range(10)]

    tls = threading.local()
    fake_agent = types.ModuleType("agent")
    fake_secret_scope = types.ModuleType("agent.secret_scope")

    def _scoped_get_secret(name: str) -> str | None:
        if name == "X_BEARER_TOKEN":
            return getattr(tls, "token", None)
        return None

    fake_secret_scope.get_secret = _scoped_get_secret  # type: ignore[attr-defined]
    fake_agent.secret_scope = fake_secret_scope  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "agent", fake_agent)
    monkeypatch.setitem(sys.modules, "agent.secret_scope", fake_secret_scope)

    class _ProfileSlowTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(0.005)
            auth = request.headers.get("authorization", "")
            if auth == f"Bearer {token_a}":
                headers = {
                    "x-rate-limit-limit": "180",
                    "x-rate-limit-remaining": "111",
                    "x-rate-limit-reset": "1890000001",
                }
                return httpx.Response(200, json=_ok_search_payload(1), headers=headers)
            if auth == f"Bearer {token_b}":
                headers = {
                    "x-rate-limit-limit": "300",
                    "x-rate-limit-remaining": "222",
                    "x-rate-limit-reset": "1890000002",
                }
                return httpx.Response(200, json=_ok_search_payload(2), headers=headers)
            headers = {
                "x-rate-limit-limit": "90",
                "x-rate-limit-remaining": "77",
                "x-rate-limit-reset": "1890000003",
            }
            return httpx.Response(200, json=_ok_search_payload(3), headers=headers)

    real_async_client = httpx.AsyncClient

    def _patched_async_client(**kwargs: Any) -> httpx.AsyncClient:
        return real_async_client(transport=_ProfileSlowTransport(), **kwargs)

    def _worker(idx: int) -> list[tuple[str, dict[str, Any]]]:
        results: list[tuple[str, dict[str, Any]]] = []
        for step in range(10):
            if (idx + step) % 5 == 0:
                tok = ephemeral_tokens[(idx + step) % len(ephemeral_tokens)]
                expected_count = 3
            elif (idx + step) % 2 == 0:
                tok = token_a
                expected_count = 1
            else:
                tok = token_b
                expected_count = 2
            tls.token = tok
            data = json.loads(hermes_tools.search_recent_posts({"query": f"mp-{idx}-{step}"}))
            results.append((tok, data))
            assert "error" not in data, f"Closed-client or unexpected error for {tok}: {data}"
            assert data["result_count"] == expected_count
        return results

    with patch("x_search.client.httpx.AsyncClient", side_effect=_patched_async_client):
        with ThreadPoolExecutor(max_workers=16) as pool:
            batches = list(pool.map(_worker, range(16)))

        # Re-touch Profile A and Profile B so both are active in LRU
        tls.token = token_a
        res_a = json.loads(hermes_tools.search_recent_posts({"query": "final-a"}))
        assert res_a["result_count"] == 1
        client_a = hermes_tools._get_client()

        tls.token = token_b
        res_b = json.loads(hermes_tools.search_recent_posts({"query": "final-b"}))
        assert res_b["result_count"] == 2
        client_b = hermes_tools._get_client()

        # Verify LRU cap and distinct client instances per profile
        assert len(hermes_tools._client_leases) <= hermes_tools._MAX_CACHED_CLIENTS
        assert client_a is not client_b
        assert client_a.bearer_token == token_a
        assert client_b.bearer_token == token_b

        # Verify zero cross-profile rate-limit leakage
        tls.token = token_a
        rl_a = json.loads(hermes_tools.check_rate_limits({"endpoint": "search"}))
        tls.token = token_b
        rl_b = json.loads(hermes_tools.check_rate_limits({"endpoint": "search"}))

    total_calls = sum(len(b) for b in batches)
    assert total_calls == 160
    assert rl_a["tracked"] is True
    assert rl_a["limit"] == 180
    assert rl_a["remaining"] == 111

    assert rl_b["tracked"] is True
    assert rl_b["limit"] == 300
    assert rl_b["remaining"] == 222

    shared_a = hermes_tools.get_shared_rate_limit_status(
        hermes_tools.token_digest(token_a), "search"
    )
    shared_b = hermes_tools.get_shared_rate_limit_status(
        hermes_tools.token_digest(token_b), "search"
    )
    assert (shared_a.limit, shared_a.remaining) == (180, 111)
    assert (shared_b.limit, shared_b.remaining) == (300, 222)
