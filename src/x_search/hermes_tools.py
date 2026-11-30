"""Hermes native plugin tool handlers for X (Twitter) search."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import logging
import os
import threading
from collections.abc import Callable, Coroutine, Iterator
from contextlib import contextmanager
from typing import Any, TypeVar

from x_search.client import (
    XAPIAuthError,
    XAPIError,
    XClient,
    XCredentialsError,
    XRateLimitError,
    XValidationError,
)
from x_search.models import Post, PostCountsResponse, RateLimitStatus, SearchResponse

try:
    from plugins.plugin_utils import SingletonSlot
except ImportError:  # pragma: no cover - fallback when running standalone outside Hermes

    class SingletonSlot:  # type: ignore[no-redef]
        """Minimal thread-safe lazy singleton slot for standalone environments."""

        def __init__(self) -> None:
            self._lock = threading.Lock()
            self._value: Any = None
            self._set = False

        def get(self, factory: Callable[[], Any]) -> Any:
            if self._set:
                return self._value
            with self._lock:
                if not self._set:
                    self._value = factory()
                    self._set = True
                return self._value

        def reset(self) -> None:
            with self._lock:
                self._value = None
                self._set = False


logger = logging.getLogger("x_search.hermes_tools")

T = TypeVar("T")

_CREDENTIALS_HELP = (
    "X API Bearer Token is not configured. Set X_BEARER_TOKEN (or TWITTER_BEARER_TOKEN) "
    "via `hermes plugins config x-search` or your environment."
)
_ARCHIVE_AUTH_HINT = (
    "Full-archive search requires an X developer account tier with archive "
    "access (Pro or Academic)."
)


class _AsyncRunner:
    """Lazily-started background event loop thread for running async XClient calls."""

    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="x-search-async-runner",
            daemon=True,
        )
        self._thread.start()
        if not self._ready.wait(timeout=5.0):
            raise RuntimeError("Background async runner thread failed to initialize in time.")

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._ready.set()
        self._loop.run_forever()

    def run(self, coro: Coroutine[Any, Any, T], timeout: float = 45.0) -> T:
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        try:
            return future.result(timeout=timeout)
        except (TimeoutError, concurrent.futures.TimeoutError) as exc:
            future.cancel()
            raise XAPIError("X API request timed out.") from exc

    def close(self) -> None:
        if self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread.is_alive():
            self._thread.join(timeout=2.0)
        if not self._loop.is_closed():
            self._loop.close()


class _ClientLease:
    """Reference-counted wrapper preventing client closure while requests are in flight."""

    def __init__(self, client: XClient) -> None:
        self.client = client
        self._lock = threading.Lock()
        self._in_flight = 0
        self._retired = False

    def acquire(self) -> bool:
        with self._lock:
            if self._retired:
                return False
            self._in_flight += 1
            return True

    def release(self) -> bool:
        """Decrement in-flight count; return True if retired and now idle."""
        with self._lock:
            if self._in_flight > 0:
                self._in_flight -= 1
            return self._retired and self._in_flight == 0

    def retire(self) -> bool:
        """Mark retired; return True if already idle and safe to close immediately."""
        with self._lock:
            self._retired = True
            return self._in_flight == 0


_runner_slot: SingletonSlot = SingletonSlot()
_runner_lock = threading.Lock()
_client_slot: SingletonSlot = SingletonSlot()
_client_token_lock = threading.Lock()
_client_token_cache: str | None = None
_active_runner: _AsyncRunner | None = None
_active_lease: _ClientLease | None = None

_DEFAULT_MAX_RESULTS = 10
_DEFAULT_SORT_ORDER = "recency"
_ALLOWED_SORT_ORDERS = {"recency", "relevancy"}


def configure_defaults(
    *,
    default_max_results: int | None = None,
    default_sort_order: str | None = None,
) -> None:
    """Apply validated plugin settings from Hermes config."""
    global _DEFAULT_MAX_RESULTS, _DEFAULT_SORT_ORDER
    if isinstance(default_max_results, int) and not isinstance(default_max_results, bool):
        if 10 <= default_max_results <= 100:
            _DEFAULT_MAX_RESULTS = default_max_results
    if isinstance(default_sort_order, str) and default_sort_order in _ALLOWED_SORT_ORDERS:
        _DEFAULT_SORT_ORDER = default_sort_order


def _resolve_secret(name: str) -> str:
    """Resolve a secret via Hermes secret_scope; never bypass profile isolation."""
    try:
        from agent.secret_scope import get_secret
    except ImportError:
        return (os.getenv(name) or "").strip()
    return (get_secret(name) or "").strip()


def resolve_bearer_token() -> str:
    """Return the configured X API Bearer Token or empty string."""
    return _resolve_secret("X_BEARER_TOKEN") or _resolve_secret("TWITTER_BEARER_TOKEN")


def has_credentials() -> bool:
    """Cheap, network-free credential check for Hermes tool check_fn."""
    return bool(resolve_bearer_token())


def _resolve_user_agent() -> str:
    """Build a Hermes-compliant User-Agent string when running inside Hermes."""
    try:
        from hermes_cli.version_info import hermes_user_agent

        return str(hermes_user_agent("x-search-tool"))
    except ImportError:
        return "x-search-tool/0.2.0"


def _get_runner() -> _AsyncRunner:
    with _runner_lock:

        def _build_runner() -> _AsyncRunner:
            global _active_runner
            runner = _AsyncRunner()
            _active_runner = runner
            return runner

        return _runner_slot.get(_build_runner)


def _close_client_safely(client: XClient, runner: _AsyncRunner | None = None) -> None:
    target_runner = runner or _active_runner
    if target_runner is None:
        return
    try:
        target_runner.run(client.aclose(), timeout=5.0)
    except Exception:
        pass


def _get_client() -> XClient:
    """Return a thread-safe lazy XClient, retiring stale clients without mid-flight close."""
    global _client_token_cache, _active_lease
    token = resolve_bearer_token()
    if not token:
        raise XCredentialsError(_CREDENTIALS_HELP)

    stale_to_close: XClient | None = None
    with _client_token_lock:
        if _client_token_cache is not None and _client_token_cache != token:
            if _active_lease is not None and _active_lease.retire():
                stale_to_close = _active_lease.client
            _active_lease = None
            _client_slot.reset()
        _client_token_cache = token

        def _build() -> XClient:
            global _active_lease
            client = XClient(bearer_token=token, user_agent=_resolve_user_agent())
            _active_lease = _ClientLease(client)
            return client

        client = _client_slot.get(_build)

    if stale_to_close is not None:
        _close_client_safely(stale_to_close)

    return client


@contextmanager
def _leased_client() -> Iterator[XClient]:
    """Acquire an in-flight lease on the active XClient (supports _get_client patching)."""
    client = _get_client()
    lease: _ClientLease | None = None
    with _client_token_lock:
        if _active_lease is not None and _active_lease.client is client:
            if _active_lease.acquire():
                lease = _active_lease
    try:
        yield client
    finally:
        if lease is not None and lease.release():
            _close_client_safely(lease.client)


def reset_runtime() -> None:
    """Reset cached client, token, runner, and defaults (intended for tests)."""
    global _client_token_cache, _active_lease, _active_runner
    global _DEFAULT_MAX_RESULTS, _DEFAULT_SORT_ORDER
    with _client_token_lock:
        _client_token_cache = None
        lease = _active_lease
        _active_lease = None
        _client_slot.reset()

    with _runner_lock:
        runner = _active_runner
        _active_runner = None
        _runner_slot.reset()

    if lease is not None and lease.retire() and runner is not None:
        _close_client_safely(lease.client, runner=runner)

    if runner is not None:
        try:
            runner.close()
        except Exception:
            pass
    _DEFAULT_MAX_RESULTS = 10
    _DEFAULT_SORT_ORDER = "recency"


def _serialize_post(post: Post) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": post.id,
        "text": post.text,
        "url": post.url,
        "created_at": post.created_at.isoformat() if post.created_at else None,
        "author": None,
        "metrics": None,
    }
    if post.author is not None:
        data["author"] = {
            "id": post.author.id,
            "username": post.author.username,
            "name": post.author.name,
            "verified": post.author.verified,
            "profile_image_url": post.author.profile_image_url,
        }
    if post.metrics is not None:
        data["metrics"] = {
            "like_count": post.metrics.like_count,
            "retweet_count": post.metrics.retweet_count,
            "reply_count": post.metrics.reply_count,
            "quote_count": post.metrics.quote_count,
            "impression_count": post.metrics.impression_count,
        }
    return data


def _serialize_search_response(res: SearchResponse, scope: str) -> dict[str, Any]:
    return {
        "scope": scope,
        "result_count": res.result_count,
        "newest_id": res.newest_id,
        "oldest_id": res.oldest_id,
        "next_token": res.next_token,
        "posts": [_serialize_post(p) for p in res.posts],
    }


def _serialize_post_counts(
    res: PostCountsResponse, query: str, full_archive: bool
) -> dict[str, Any]:
    return {
        "query": query,
        "scope": "full_archive" if full_archive else "recent",
        "granularity": res.granularity,
        "total_count": res.total_count,
        "next_token": res.next_token,
        "buckets": [
            {
                "start": b.start.isoformat(),
                "end": b.end.isoformat(),
                "tweet_count": b.tweet_count,
            }
            for b in res.buckets
        ],
    }


def _serialize_rate_limit(status: RateLimitStatus, endpoint: str) -> dict[str, Any]:
    return {
        "endpoint": endpoint,
        "limit": status.limit,
        "remaining": status.remaining,
        "reset_at": status.reset_at.isoformat() if status.reset_at else None,
        "reset_seconds": status.reset_seconds,
        "tracked": status.limit is not None,
    }


def _error_json(
    code: str,
    message: str,
    *,
    extra: dict[str, Any] | None = None,
) -> str:
    payload: dict[str, Any] = {"error": message, "code": code}
    if extra:
        payload.update(extra)
    return json.dumps(payload, ensure_ascii=False)


def _run_tool(
    fn: Callable[[], dict[str, Any]],
    *,
    auth_hint: str | None = None,
) -> str:
    """Execute a synchronous tool body and guarantee a JSON string return value."""
    try:
        return json.dumps(fn(), ensure_ascii=False)
    except XCredentialsError:
        logger.warning("X credentials missing during Hermes tool call.")
        return _error_json("missing_credentials", _CREDENTIALS_HELP)
    except XValidationError as exc:
        logger.warning("Validation error in Hermes tool call: %s", exc)
        return _error_json("validation_error", str(exc))
    except XRateLimitError as exc:
        logger.warning("Rate limit exceeded in Hermes tool call: %s", exc)
        extra: dict[str, Any] = {}
        if exc.rate_limit is not None:
            extra["reset_seconds"] = exc.rate_limit.reset_seconds
            if exc.rate_limit.reset_at is not None:
                extra["reset_at"] = exc.rate_limit.reset_at.isoformat()
        return _error_json("rate_limit_exceeded", str(exc), extra=extra)
    except XAPIAuthError as exc:
        logger.error("X API auth failure in Hermes tool call: %s", exc)
        extra_auth = {"hint": auth_hint} if auth_hint else None
        return _error_json("auth_error", str(exc), extra=extra_auth)
    except XAPIError as exc:
        logger.error("X API error in Hermes tool call: %s", exc)
        return _error_json("api_error", str(exc))
    except json.JSONDecodeError as exc:
        logger.error("Malformed JSON from X API in Hermes tool call: %s", exc)
        return _error_json("api_error", f"Malformed JSON response from X API: {exc}")
    except (TypeError, ValueError) as exc:
        logger.warning("Invalid argument type/value in Hermes tool call: %s", exc)
        return _error_json("invalid_arguments", str(exc))
    except Exception as exc:
        logger.exception("Unexpected error in Hermes x-search tool")
        return _error_json("unexpected_error", str(exc))


def _require_args_dict(args: Any) -> dict[str, Any]:
    if not isinstance(args, dict):
        raise ValueError("Tool arguments must be a JSON object.")
    return args


def _coerce_int(value: Any, default: int, name: str) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        raise ValueError(f"'{name}' must be an integer, got bool.")
    return int(value)


def _coerce_bool(value: Any, default: bool, name: str) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ValueError(f"'{name}' must be a boolean, got {type(value).__name__}.")
    return value


def _optional_str(value: Any, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise XValidationError(f"'{name}' must be a string, got {type(value).__name__}.")
    return value


def search_recent_posts(args: dict[str, Any], **kwargs: Any) -> str:
    """Hermes handler for searching recent posts (last 7 days) on X."""

    def _exec() -> dict[str, Any]:
        payload = _require_args_dict(args)
        query = payload.get("query")
        if not isinstance(query, str) or not query.strip():
            raise XValidationError("Missing required parameter 'query'.")
        max_results = _coerce_int(payload.get("max_results"), _DEFAULT_MAX_RESULTS, "max_results")
        next_token = _optional_str(payload.get("next_token"), "next_token")
        sort_order = _optional_str(payload.get("sort_order"), "sort_order") or _DEFAULT_SORT_ORDER
        with _leased_client() as client:
            res = _get_runner().run(
                client.search_recent(
                    query=query,
                    max_results=max_results,
                    next_token=next_token,
                    sort_order=sort_order,
                )
            )
        return _serialize_search_response(res, scope="recent")

    return _run_tool(_exec)


def search_full_archive_posts(args: dict[str, Any], **kwargs: Any) -> str:
    """Hermes handler for full-archive search on X (March 2006 to present)."""

    def _exec() -> dict[str, Any]:
        payload = _require_args_dict(args)
        query = payload.get("query")
        if not isinstance(query, str) or not query.strip():
            raise XValidationError("Missing required parameter 'query'.")
        start_time = _optional_str(payload.get("start_time"), "start_time")
        end_time = _optional_str(payload.get("end_time"), "end_time")
        max_results = _coerce_int(payload.get("max_results"), _DEFAULT_MAX_RESULTS, "max_results")
        next_token = _optional_str(payload.get("next_token"), "next_token")
        sort_order = _optional_str(payload.get("sort_order"), "sort_order") or _DEFAULT_SORT_ORDER
        with _leased_client() as client:
            res = _get_runner().run(
                client.search_all(
                    query=query,
                    start_time=start_time,
                    end_time=end_time,
                    max_results=max_results,
                    next_token=next_token,
                    sort_order=sort_order,
                )
            )
        return _serialize_search_response(res, scope="full_archive")

    return _run_tool(_exec, auth_hint=_ARCHIVE_AUTH_HINT)


def get_post_counts(args: dict[str, Any], **kwargs: Any) -> str:
    """Hermes handler for retrieving X post volume counts."""
    full_archive_flag = False
    if isinstance(args, dict):
        full_archive_flag = args.get("full_archive") is True

    def _exec() -> dict[str, Any]:
        payload = _require_args_dict(args)
        query = payload.get("query")
        if not isinstance(query, str) or not query.strip():
            raise XValidationError("Missing required parameter 'query'.")
        granularity = _optional_str(payload.get("granularity"), "granularity") or "day"
        start_time = _optional_str(payload.get("start_time"), "start_time")
        end_time = _optional_str(payload.get("end_time"), "end_time")
        full_archive = _coerce_bool(payload.get("full_archive"), False, "full_archive")
        with _leased_client() as client:
            res = _get_runner().run(
                client.get_counts(
                    query=query,
                    granularity=granularity,
                    start_time=start_time,
                    end_time=end_time,
                    full_archive=full_archive,
                )
            )
        return _serialize_post_counts(res, query=query, full_archive=full_archive)

    return _run_tool(_exec, auth_hint=_ARCHIVE_AUTH_HINT if full_archive_flag else None)


def get_post(args: dict[str, Any], **kwargs: Any) -> str:
    """Hermes handler for fetching a single X post by ID or URL."""

    def _exec() -> dict[str, Any]:
        payload = _require_args_dict(args)
        post_id_or_url = payload.get("post_id_or_url")
        if not isinstance(post_id_or_url, str) or not post_id_or_url.strip():
            raise XValidationError("Missing required parameter 'post_id_or_url'.")
        with _leased_client() as client:
            post = _get_runner().run(client.get_post(post_id_or_url))
        return {"post": _serialize_post(post)}

    return _run_tool(_exec)


def check_rate_limits(args: dict[str, Any], **kwargs: Any) -> str:
    """Hermes handler for inspecting X API rate limit status."""

    def _exec() -> dict[str, Any]:
        payload = _require_args_dict(args)
        raw_endpoint = _optional_str(payload.get("endpoint"), "endpoint")
        endpoint = (raw_endpoint or "search").strip().lower()
        with _leased_client() as client:
            status = client.get_rate_limit_status(endpoint)
        return _serialize_rate_limit(status, endpoint=endpoint)

    return _run_tool(_exec)
