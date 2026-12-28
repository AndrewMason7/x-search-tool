"""Hermes native plugin tool handlers for X (Twitter) search."""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextvars
import hashlib
import json
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Coroutine, Iterator
from contextlib import contextmanager
from typing import Any, TypeVar

from x_search import logging_state
from x_search.client import (
    XAPIAuthError,
    XAPIError,
    XClient,
    XCredentialsError,
    XRateLimitError,
    XValidationError,
    validate_bearer_token,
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
        ctx = contextvars.copy_context()
        result_future: concurrent.futures.Future[T] = concurrent.futures.Future()
        task_holder: list[asyncio.Task[T]] = []

        def _schedule() -> None:
            if result_future.cancelled():
                coro.close()
                return
            try:
                task = self._loop.create_task(coro, context=ctx)
            except TypeError:  # pragma: no cover - Python <3.11 fallback
                task = ctx.run(self._loop.create_task, coro)
            task_holder.append(task)

            def _on_done(done_task: asyncio.Task[T]) -> None:
                if result_future.done():
                    return
                if done_task.cancelled():
                    result_future.cancel()
                else:
                    exc = done_task.exception()
                    if exc is not None:
                        result_future.set_exception(exc)
                    else:
                        result_future.set_result(done_task.result())

            task.add_done_callback(_on_done)

        try:
            self._loop.call_soon_threadsafe(_schedule)
        except RuntimeError:
            coro.close()
            raise

        try:
            return result_future.result(timeout=timeout)
        except (TimeoutError, concurrent.futures.TimeoutError) as exc:
            result_future.cancel()
            if task_holder:
                try:
                    self._loop.call_soon_threadsafe(task_holder[0].cancel)
                except RuntimeError:
                    pass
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


_MAX_CACHED_CLIENTS = 8
_RATE_LIMIT_ENDPOINTS = ("search", "search_all", "tweets", "counts")

_runner_slot: SingletonSlot = SingletonSlot()
_runner_lock = threading.Lock()
_client_token_lock = threading.Lock()
_client_leases: OrderedDict[str, _ClientLease] = OrderedDict()
_active_runner: _AsyncRunner | None = None

_rate_limit_lock = threading.Lock()
_rate_limit_snapshots: OrderedDict[str, dict[str, RateLimitStatus]] = OrderedDict()

_MAX_PROFILES = 32
_DEFAULT_MAX_RESULTS = 10
_DEFAULT_SORT_ORDER = "recency"
_ALLOWED_SORT_ORDERS = {"recency", "relevancy"}
_config_lock = threading.Lock()
_config_getters: OrderedDict[str, Callable[..., Any]] = OrderedDict()
_defaults_by_profile: OrderedDict[str, dict[str, Any]] = OrderedDict()


def token_digest(token: str) -> str:
    """Return a non-reversible SHA-256 hex digest for keying per-profile state."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _resolve_profile_key(profile_key: str | None) -> str:
    if isinstance(profile_key, str) and profile_key.strip():
        return profile_key.strip()
    return logging_state.current_profile_key()


def set_config_getter(
    getter: Callable[..., Any] | None,
    *,
    profile_key: str | None = None,
) -> None:
    """Register or clear the live Hermes plugin config getter for the active profile."""
    key = _resolve_profile_key(profile_key)
    with _config_lock:
        if callable(getter):
            _config_getters[key] = getter
            _config_getters.move_to_end(key)
            while len(_config_getters) > _MAX_PROFILES:
                _config_getters.popitem(last=False)
        else:
            _config_getters.pop(key, None)


def _get_config_getter(profile_key: str | None = None) -> Callable[..., Any] | None:
    key = _resolve_profile_key(profile_key)
    with _config_lock:
        getter = _config_getters.get(key)
        if getter is not None:
            _config_getters.move_to_end(key)
        return getter


def _get_profile_defaults(profile_key: str | None = None) -> dict[str, Any]:
    key = _resolve_profile_key(profile_key)
    with _config_lock:
        cfg = _defaults_by_profile.get(key)
        if cfg is None:
            return {
                "default_max_results": _DEFAULT_MAX_RESULTS,
                "default_sort_order": _DEFAULT_SORT_ORDER,
            }
        _defaults_by_profile.move_to_end(key)
        return dict(cfg)


def _read_live_config(key: str, default: Any, *, profile_key: str | None = None) -> Any:
    getter = _get_config_getter(profile_key)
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


def _get_default_max_results(*, profile_key: str | None = None) -> int:
    fallback = _get_profile_defaults(profile_key)["default_max_results"]
    val = _read_live_config("default_max_results", fallback, profile_key=profile_key)
    if isinstance(val, int) and not isinstance(val, bool) and 10 <= val <= 100:
        return val
    return fallback


def _get_default_sort_order(*, profile_key: str | None = None) -> str:
    fallback = _get_profile_defaults(profile_key)["default_sort_order"]
    val = _read_live_config("default_sort_order", fallback, profile_key=profile_key)
    if isinstance(val, str) and val in _ALLOWED_SORT_ORDERS:
        return val
    return fallback


def _refresh_live_logging_config(*, profile_key: str | None = None) -> None:
    key = _resolve_profile_key(profile_key)
    if _get_config_getter(key) is None:
        return
    current = logging_state.get_logging_config(profile_key=key)
    raw_level = _read_live_config("log_level", current["log_level"], profile_key=key)
    raw_requests = _read_live_config("log_requests", current["log_requests"], profile_key=key)
    new_level = raw_level if isinstance(raw_level, str) else None
    new_requests = raw_requests if isinstance(raw_requests, bool) else None
    if (new_level and new_level.strip().upper() != current["log_level"]) or (
        new_requests is not None and new_requests != current["log_requests"]
    ):
        logging_state.apply_logging_config(
            log_level=new_level,
            log_requests=new_requests,
            profile_key=key,
        )


def configure_defaults(
    *,
    default_max_results: int | None = None,
    default_sort_order: str | None = None,
    profile_key: str | None = None,
) -> None:
    """Apply validated plugin settings for the active profile."""
    key = _resolve_profile_key(profile_key)
    with _config_lock:
        cfg = _defaults_by_profile.get(key)
        if cfg is None:
            cfg = {
                "default_max_results": _DEFAULT_MAX_RESULTS,
                "default_sort_order": _DEFAULT_SORT_ORDER,
            }
            _defaults_by_profile[key] = cfg
        else:
            _defaults_by_profile.move_to_end(key)
        if isinstance(default_max_results, int) and not isinstance(default_max_results, bool):
            if 10 <= default_max_results <= 100:
                cfg["default_max_results"] = default_max_results
        if isinstance(default_sort_order, str) and default_sort_order in _ALLOWED_SORT_ORDERS:
            cfg["default_sort_order"] = default_sort_order
        while len(_defaults_by_profile) > _MAX_PROFILES:
            _defaults_by_profile.popitem(last=False)


def _resolve_secret(name: str) -> str:
    """Resolve a secret strictly via Hermes secret_scope; fail closed if unavailable."""
    try:
        from agent.secret_scope import get_secret
    except ImportError:
        return ""
    raw = get_secret(name)
    if not isinstance(raw, str):
        return ""
    return raw.strip(" ")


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


def record_rate_limits_from_client(digest: str, client: XClient) -> None:
    """Sync observed endpoint rate limits from an XClient into the shared token-scoped store."""
    if not digest:
        return
    observed: dict[str, RateLimitStatus] = {}
    for ep in _RATE_LIMIT_ENDPOINTS:
        try:
            status = client.get_rate_limit_status(ep, fallback_to_last=False)
        except Exception:
            continue
        if status.limit is not None or status.remaining is not None or status.reset_at is not None:
            observed[ep] = status
    if not observed:
        return
    with _rate_limit_lock:
        bucket = _rate_limit_snapshots.get(digest)
        if bucket is None:
            bucket = {}
            _rate_limit_snapshots[digest] = bucket
        else:
            _rate_limit_snapshots.move_to_end(digest)
        bucket.update(observed)
        while len(_rate_limit_snapshots) > _MAX_CACHED_CLIENTS:
            _rate_limit_snapshots.popitem(last=False)


def get_shared_rate_limit_status(digest: str, endpoint: str) -> RateLimitStatus:
    """Return the shared rate-limit snapshot for a token digest and endpoint."""
    if not digest:
        return RateLimitStatus()
    with _rate_limit_lock:
        bucket = _rate_limit_snapshots.get(digest)
        if bucket is None:
            return RateLimitStatus()
        return bucket.get(endpoint, RateLimitStatus())


def get_shared_rate_limits_map(digest: str) -> dict[str, RateLimitStatus]:
    """Return a snapshot dict of all endpoint rate limits for a token digest."""
    if not digest:
        return {ep: RateLimitStatus() for ep in _RATE_LIMIT_ENDPOINTS}
    with _rate_limit_lock:
        bucket = _rate_limit_snapshots.get(digest) or {}
        return {ep: bucket.get(ep, RateLimitStatus()) for ep in _RATE_LIMIT_ENDPOINTS}


def _get_or_create_client_lease(*, acquire: bool) -> tuple[XClient, _ClientLease]:
    """Fetch or create a token-isolated XClient and optionally acquire its lease atomically."""
    token = resolve_bearer_token()
    if not token:
        raise XCredentialsError(_CREDENTIALS_HELP)
    token = validate_bearer_token(token)

    digest = token_digest(token)
    evicted_to_close: list[XClient] = []
    with _client_token_lock:
        lease = _client_leases.get(digest)
        if lease is not None:
            _client_leases.move_to_end(digest)
        else:
            client = XClient(
                bearer_token=token,
                user_agent=_resolve_user_agent(),
                allow_env_fallback=False,
            )
            lease = _ClientLease(client)
            _client_leases[digest] = lease
            while len(_client_leases) > _MAX_CACHED_CLIENTS:
                _, evicted = _client_leases.popitem(last=False)
                if evicted.retire():
                    evicted_to_close.append(evicted.client)
        if acquire:
            lease.acquire()

    for stale in evicted_to_close:
        _close_client_safely(stale)

    return lease.client, lease


def _get_client() -> XClient:
    """Return a thread-safe lazy XClient scoped to the active bearer token."""
    client, _ = _get_or_create_client_lease(acquire=False)
    return client


_DEFAULT_GET_CLIENT = _get_client


@contextmanager
def _leased_client() -> Iterator[XClient]:
    """Acquire an in-flight lease on the active XClient (supports _get_client patching)."""
    if _get_client is not _DEFAULT_GET_CLIENT:
        client = _get_client()
        lease: _ClientLease | None = None
        digest = ""
    else:
        client, lease = _get_or_create_client_lease(acquire=True)
        digest = token_digest(client.bearer_token)
    try:
        yield client
    finally:
        if digest:
            record_rate_limits_from_client(digest, client)
        if lease is not None and lease.release():
            _close_client_safely(lease.client)


def reset_clients() -> None:
    """Retire and close all cached XClient instances without resetting defaults."""
    to_close: list[XClient] = []
    with _client_token_lock:
        while _client_leases:
            _, lease = _client_leases.popitem(last=False)
            if lease.retire():
                to_close.append(lease.client)

    runner = _active_runner
    if runner is not None:
        for client in to_close:
            _close_client_safely(client, runner=runner)


def reset_runtime() -> None:
    """Reset cached clients, runner, rate-limit snapshots, and profile-scoped defaults."""
    global _active_runner
    reset_clients()

    with _runner_lock:
        runner = _active_runner
        _active_runner = None
        _runner_slot.reset()

    if runner is not None:
        try:
            runner.close()
        except Exception:
            pass

    with _rate_limit_lock:
        _rate_limit_snapshots.clear()

    with _config_lock:
        _defaults_by_profile.clear()
        _config_getters.clear()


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
    except XCredentialsError as exc:
        if getattr(exc, "code", "missing_credentials") == "invalid_credentials":
            logger.warning("Invalid X credentials during Hermes tool call: %s", exc)
            return _error_json("invalid_credentials", str(exc))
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
        safe_msg = logging_state._redact_secrets(str(exc))
        logger.error(
            "Unexpected error in Hermes x-search tool (%s): %s",
            type(exc).__name__,
            safe_msg,
        )
        return _error_json("unexpected_error", safe_msg)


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


def _sanitize_log_target(text: str, max_len: int = 120) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) > max_len:
        return f"{collapsed[: max_len - 3]}..."
    return collapsed


def _format_remaining_quota(client: XClient, endpoint: str) -> str:
    try:
        rl = client.get_rate_limit_status(endpoint, fallback_to_last=False)
        if rl.remaining is not None:
            return str(rl.remaining)
    except Exception:
        pass
    return "unknown"


def search_recent_posts(args: dict[str, Any], **kwargs: Any) -> str:
    """Hermes handler for searching recent posts (last 7 days) on X."""

    def _exec() -> dict[str, Any]:
        _refresh_live_logging_config()
        payload = _require_args_dict(args)
        query = payload.get("query")
        if not isinstance(query, str) or not query.strip():
            raise XValidationError("Missing required parameter 'query'.")
        max_results = _coerce_int(
            payload.get("max_results"), _get_default_max_results(), "max_results"
        )
        next_token = _optional_str(payload.get("next_token"), "next_token")
        sort_order = _optional_str(payload.get("sort_order"), "sort_order") or (
            _get_default_sort_order()
        )
        start_time = _optional_str(payload.get("start_time"), "start_time")
        end_time = _optional_str(payload.get("end_time"), "end_time")
        extra_kwargs: dict[str, Any] = {}
        if start_time is not None:
            extra_kwargs["start_time"] = start_time
        if end_time is not None:
            extra_kwargs["end_time"] = end_time

        started = time.perf_counter()
        with _leased_client() as client:
            res = _get_runner().run(
                client.search_recent(
                    query=query,
                    max_results=max_results,
                    next_token=next_token,
                    sort_order=sort_order,
                    **extra_kwargs,
                )
            )
            remaining = _format_remaining_quota(client, "search")
        latency_ms = max(1, int((time.perf_counter() - started) * 1000))
        logging_state.record_activity(
            "INFO",
            f"search_recent_posts query={_sanitize_log_target(query)!r} scope=recent "
            f"results={res.result_count} latency={latency_ms}ms remaining={remaining}",
        )
        return _serialize_search_response(res, scope="recent")

    return _run_tool(_exec)


def search_full_archive_posts(args: dict[str, Any], **kwargs: Any) -> str:
    """Hermes handler for full-archive search on X (March 2006 to present)."""

    def _exec() -> dict[str, Any]:
        _refresh_live_logging_config()
        payload = _require_args_dict(args)
        query = payload.get("query")
        if not isinstance(query, str) or not query.strip():
            raise XValidationError("Missing required parameter 'query'.")
        start_time = _optional_str(payload.get("start_time"), "start_time")
        end_time = _optional_str(payload.get("end_time"), "end_time")
        max_results = _coerce_int(
            payload.get("max_results"), _get_default_max_results(), "max_results"
        )
        next_token = _optional_str(payload.get("next_token"), "next_token")
        sort_order = _optional_str(payload.get("sort_order"), "sort_order") or (
            _get_default_sort_order()
        )

        started = time.perf_counter()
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
            remaining = _format_remaining_quota(client, "search_all")
        latency_ms = max(1, int((time.perf_counter() - started) * 1000))
        logging_state.record_activity(
            "INFO",
            f"search_full_archive_posts query={_sanitize_log_target(query)!r} scope=full_archive "
            f"results={res.result_count} latency={latency_ms}ms remaining={remaining}",
        )
        return _serialize_search_response(res, scope="full_archive")

    return _run_tool(_exec, auth_hint=_ARCHIVE_AUTH_HINT)


def get_post_counts(args: dict[str, Any], **kwargs: Any) -> str:
    """Hermes handler for retrieving X post volume counts."""
    full_archive_flag = False
    if isinstance(args, dict):
        full_archive_flag = args.get("full_archive") is True

    def _exec() -> dict[str, Any]:
        _refresh_live_logging_config()
        payload = _require_args_dict(args)
        query = payload.get("query")
        if not isinstance(query, str) or not query.strip():
            raise XValidationError("Missing required parameter 'query'.")
        granularity = _optional_str(payload.get("granularity"), "granularity") or "day"
        start_time = _optional_str(payload.get("start_time"), "start_time")
        end_time = _optional_str(payload.get("end_time"), "end_time")
        full_archive = _coerce_bool(payload.get("full_archive"), False, "full_archive")
        next_token = _optional_str(payload.get("next_token"), "next_token")
        extra_kwargs: dict[str, Any] = {}
        if next_token is not None:
            extra_kwargs["next_token"] = next_token

        started = time.perf_counter()
        with _leased_client() as client:
            res = _get_runner().run(
                client.get_counts(
                    query=query,
                    granularity=granularity,
                    start_time=start_time,
                    end_time=end_time,
                    full_archive=full_archive,
                    **extra_kwargs,
                )
            )
            remaining = _format_remaining_quota(client, "counts")
        latency_ms = max(1, int((time.perf_counter() - started) * 1000))
        scope = "full_archive" if full_archive else "recent"
        logging_state.record_activity(
            "INFO",
            f"get_post_counts query={_sanitize_log_target(query)!r} scope={scope} "
            f"results={res.total_count} latency={latency_ms}ms remaining={remaining}",
        )
        return _serialize_post_counts(res, query=query, full_archive=full_archive)

    return _run_tool(_exec, auth_hint=_ARCHIVE_AUTH_HINT if full_archive_flag else None)


def get_post(args: dict[str, Any], **kwargs: Any) -> str:
    """Hermes handler for fetching a single X post by ID or URL."""

    def _exec() -> dict[str, Any]:
        _refresh_live_logging_config()
        payload = _require_args_dict(args)
        post_id_or_url = payload.get("post_id_or_url")
        if not isinstance(post_id_or_url, str) or not post_id_or_url.strip():
            raise XValidationError("Missing required parameter 'post_id_or_url'.")

        started = time.perf_counter()
        with _leased_client() as client:
            post = _get_runner().run(client.get_post(post_id_or_url))
            remaining = _format_remaining_quota(client, "tweets")
        latency_ms = max(1, int((time.perf_counter() - started) * 1000))
        logging_state.record_activity(
            "INFO",
            f"get_post target={_sanitize_log_target(post.id)!r} scope=tweets "
            f"results=1 latency={latency_ms}ms remaining={remaining}",
        )
        return {"post": _serialize_post(post)}

    return _run_tool(_exec)


def check_rate_limits(args: dict[str, Any], **kwargs: Any) -> str:
    """Hermes handler for inspecting X API rate limit status."""

    def _exec() -> dict[str, Any]:
        _refresh_live_logging_config()
        payload = _require_args_dict(args)
        raw_endpoint = _optional_str(payload.get("endpoint"), "endpoint")
        endpoint = (raw_endpoint or "search").strip().lower()

        started = time.perf_counter()
        with _leased_client() as client:
            status = client.get_rate_limit_status(endpoint, fallback_to_last=False)
            if status.limit is None:
                token = resolve_bearer_token()
                if token:
                    shared = get_shared_rate_limit_status(token_digest(token), endpoint)
                    if shared.limit is not None:
                        status = shared
        latency_ms = max(1, int((time.perf_counter() - started) * 1000))
        logging_state.record_activity(
            "INFO",
            f"check_rate_limits target={endpoint!r} scope={endpoint} "
            f"results={1 if status.limit is not None else 0} latency={latency_ms}ms "
            f"remaining={status.remaining if status.remaining is not None else 'unknown'}",
        )
        return _serialize_rate_limit(status, endpoint=endpoint)

    return _run_tool(_exec)
