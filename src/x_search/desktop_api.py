"""Pure async backend logic for the Hermes Desktop Plugin SDK (/api/plugins/x-search/)."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from x_search import hermes_tools, logging_state
from x_search.client import (
    XAPIAuthError,
    XAPIError,
    XClient,
    XCredentialsError,
    XRateLimitError,
    XValidationError,
    is_valid_bearer_token,
    validate_bearer_token,
)
from x_search.hermes_tools import (
    _ARCHIVE_AUTH_HINT,
    _CREDENTIALS_HELP,
    _coerce_bool,
    _coerce_int,
    _optional_str,
    _resolve_user_agent,
    _serialize_post,
    _serialize_post_counts,
    _serialize_rate_limit,
    _serialize_search_response,
    resolve_bearer_token,
)

logger = logging.getLogger("x_search.desktop_api")

_ALLOWED_SORT_ORDERS = {"recency", "relevancy"}
_ALLOWED_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR"}
_ENDPOINTS = ("search", "search_all", "tweets", "counts")


class PersistenceUnavailableError(RuntimeError):
    """Raised when Hermes secure credential persistence is unavailable or fails."""


class _AsyncClientLease:
    """Async reference-counted wrapper preventing client closure mid-request."""

    def __init__(self, client: XClient) -> None:
        self.client = client
        self._in_flight = 0
        self._retired = False

    def acquire(self) -> bool:
        if self._retired:
            return False
        self._in_flight += 1
        return True

    def release(self) -> bool:
        if self._in_flight > 0:
            self._in_flight -= 1
        return self._retired and self._in_flight == 0

    def retire(self) -> bool:
        self._retired = True
        return self._in_flight == 0


_MAX_CACHED_CLIENTS = 8

_client_lock: asyncio.Lock | None = None
_client_lock_loop: asyncio.AbstractEventLoop | None = None
_async_leases: OrderedDict[str, _AsyncClientLease] = OrderedDict()


def _get_lock() -> asyncio.Lock:
    global _client_lock, _client_lock_loop
    try:
        curr_loop = asyncio.get_running_loop()
    except RuntimeError:
        curr_loop = None
    if _client_lock is None or _client_lock_loop is not curr_loop:
        _client_lock = asyncio.Lock()
        _client_lock_loop = curr_loop
    return _client_lock


def _dig_dict(mapping: Any, *keys: str) -> dict[str, Any]:
    """Safely traverse nested dicts, returning {} on None or non-dict values."""
    cur: Any = mapping
    for key in keys:
        if not isinstance(cur, dict):
            return {}
        cur = cur.get(key)
    return cur if isinstance(cur, dict) else {}


def _mask_token(token: str) -> str | None:
    cleaned = token.strip(" ")
    if not cleaned:
        return None
    if not is_valid_bearer_token(cleaned):
        return "••••••••"
    if len(cleaned) > 8:
        return f"{cleaned[:4]}••••{cleaned[-4:]}"
    return "••••••••"


def _read_plugin_settings() -> dict[str, Any]:
    """Read plugins.entries.x-search.settings via Hermes config helper, scoped to active profile."""
    profile_key = logging_state.current_profile_key()
    current_log = logging_state.get_logging_config(profile_key=profile_key)
    defaults: dict[str, Any] = {
        "default_max_results": 10,
        "default_sort_order": "recency",
        "log_level": current_log["log_level"],
        "log_requests": current_log["log_requests"],
    }
    try:
        from hermes_cli.config import load_config_readonly

        cfg = load_config_readonly() or {}
    except ImportError:
        logging_state.ensure_ring_handler()
        return defaults
    except Exception as exc:
        logger.warning(
            "Failed to read x-search plugin config for profile %s (%s)",
            profile_key,
            type(exc).__name__,
        )
        logging_state.ensure_ring_handler()
        return defaults

    raw = _dig_dict(cfg, "plugins", "entries", "x-search", "settings")
    max_res = raw.get("default_max_results")
    if isinstance(max_res, int) and not isinstance(max_res, bool) and 10 <= max_res <= 100:
        defaults["default_max_results"] = max_res

    sort_ord = raw.get("default_sort_order")
    if isinstance(sort_ord, str) and sort_ord in _ALLOWED_SORT_ORDERS:
        defaults["default_sort_order"] = sort_ord

    log_lvl = raw.get("log_level")
    if isinstance(log_lvl, str) and log_lvl.strip().upper() in _ALLOWED_LOG_LEVELS:
        defaults["log_level"] = log_lvl.strip().upper()

    log_req = raw.get("log_requests")
    if isinstance(log_req, bool):
        defaults["log_requests"] = log_req

    logging_state.apply_logging_config(
        log_level=defaults["log_level"],
        log_requests=defaults["log_requests"],
        profile_key=profile_key,
    )
    return defaults


async def _get_or_create_async_lease(*, acquire: bool) -> tuple[XClient, _AsyncClientLease]:
    """Fetch or create a token-isolated async XClient and optionally acquire its lease."""
    token = resolve_bearer_token()
    if not token:
        raise XCredentialsError(_CREDENTIALS_HELP)
    token = validate_bearer_token(token)

    digest = hermes_tools.token_digest(token)
    evicted_to_close: list[XClient] = []
    async with _get_lock():
        lease = _async_leases.get(digest)
        if lease is not None:
            _async_leases.move_to_end(digest)
        else:
            client = XClient(
                bearer_token=token,
                user_agent=_resolve_user_agent(),
                allow_env_fallback=False,
            )
            lease = _AsyncClientLease(client)
            _async_leases[digest] = lease
            while len(_async_leases) > _MAX_CACHED_CLIENTS:
                _, evicted = _async_leases.popitem(last=False)
                if evicted.retire():
                    evicted_to_close.append(evicted.client)
        if acquire:
            lease.acquire()

    for stale in evicted_to_close:
        try:
            await stale.aclose()
        except Exception:
            pass

    return lease.client, lease


async def _get_async_client() -> XClient:
    """Return a lazily-created async XClient scoped to the active bearer token."""
    client, _ = await _get_or_create_async_lease(acquire=False)
    return client


_DEFAULT_GET_ASYNC_CLIENT = _get_async_client


@asynccontextmanager
async def _leased_async_client() -> AsyncIterator[XClient]:
    """Acquire an in-flight lease on the active async XClient atomically inside _get_lock()."""
    if _get_async_client is not _DEFAULT_GET_ASYNC_CLIENT:
        client = await _get_async_client()
        lease: _AsyncClientLease | None = None
        digest = ""
    else:
        client, lease = await _get_or_create_async_lease(acquire=True)
        digest = hermes_tools.token_digest(client.bearer_token)
    try:
        yield client
    finally:
        if digest:
            hermes_tools.record_rate_limits_from_client(digest, client)
        if lease is not None:
            should_close = False
            async with _get_lock():
                should_close = lease.release()
            if should_close:
                try:
                    await lease.client.aclose()
                except Exception:
                    pass


async def reset_desktop_client() -> None:
    """Close and reset all cached async XClient instances (intended for tests)."""
    clients_to_close: list[XClient] = []
    async with _get_lock():
        while _async_leases:
            _, lease = _async_leases.popitem(last=False)
            if lease.retire():
                clients_to_close.append(lease.client)
    for client in clients_to_close:
        try:
            await client.aclose()
        except Exception:
            pass


def close_all_desktop_clients_sync() -> None:
    """Best-effort synchronous cleanup of pooled async XClient instances on plugin unload."""
    if not _async_leases:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop is not None and loop.is_running():
        loop.create_task(reset_desktop_client())
    else:
        try:
            asyncio.run(reset_desktop_client())
        except Exception:
            pass


def _error_payload(
    code: str,
    message: str,
    *,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"ok": False, "code": code, "error": message}
    if extra:
        payload.update(extra)
    return payload


async def _run_endpoint(
    fn: Callable[[], Awaitable[dict[str, Any]]],
    *,
    auth_hint: str | None = None,
) -> dict[str, Any]:
    try:
        result = await fn()
        return {"ok": True, **result}
    except XCredentialsError as exc:
        if getattr(exc, "code", "missing_credentials") == "invalid_credentials":
            logging_state.record_activity("WARNING", f"Invalid X API credentials: {exc}")
            return _error_payload("invalid_credentials", str(exc))
        logging_state.record_activity("WARNING", "X API credentials missing.")
        return _error_payload("missing_credentials", _CREDENTIALS_HELP)
    except XValidationError as exc:
        logging_state.record_activity("WARNING", f"Validation error: {exc}")
        return _error_payload("validation_error", str(exc))
    except XRateLimitError as exc:
        logging_state.record_activity("WARNING", f"X API rate limit exceeded: {exc}")
        extra: dict[str, Any] = {}
        if exc.rate_limit is not None:
            extra["reset_seconds"] = exc.rate_limit.reset_seconds
            if exc.rate_limit.reset_at is not None:
                extra["reset_at"] = exc.rate_limit.reset_at.isoformat()
        return _error_payload("rate_limit_exceeded", str(exc), extra=extra)
    except XAPIAuthError as exc:
        logging_state.record_activity("ERROR", f"X API authentication error: {exc}")
        extra_auth = {"hint": auth_hint} if auth_hint else None
        return _error_payload("auth_error", str(exc), extra=extra_auth)
    except XAPIError as exc:
        logging_state.record_activity("ERROR", f"X API error: {exc}")
        return _error_payload("api_error", str(exc))
    except json.JSONDecodeError as exc:
        logging_state.record_activity("ERROR", f"Malformed JSON response from X API: {exc}")
        return _error_payload("api_error", f"Malformed JSON response from X API: {exc}")
    except (TypeError, ValueError) as exc:
        logging_state.record_activity("WARNING", f"Invalid request arguments: {exc}")
        return _error_payload("invalid_arguments", str(exc))
    except Exception as exc:
        safe_msg = logging_state._redact_secrets(str(exc))
        logger.error(
            "Unexpected error in desktop_api handler (%s): %s", type(exc).__name__, safe_msg
        )
        return _error_payload("unexpected_error", safe_msg)


async def get_status() -> dict[str, Any]:
    """Return plugin configuration readiness, masked token, settings, and tracked rate limits."""
    token = resolve_bearer_token()
    configured = bool(token)
    settings = _read_plugin_settings()
    rate_limits: dict[str, Any] = {}
    if configured:
        digest = hermes_tools.token_digest(token)
        shared = hermes_tools.get_shared_rate_limits_map(digest)
        async with _get_lock():
            lease = _async_leases.get(digest)
        for ep in _ENDPOINTS:
            status = shared.get(ep)
            if (status is None or status.limit is None) and lease is not None:
                status = lease.client.get_rate_limit_status(ep, fallback_to_last=False)
            rate_limits[ep] = _serialize_rate_limit(
                status if status is not None else hermes_tools.RateLimitStatus(),
                endpoint=ep,
            )
    else:
        for ep in _ENDPOINTS:
            rate_limits[ep] = {
                "endpoint": ep,
                "limit": None,
                "remaining": None,
                "reset_at": None,
                "reset_seconds": None,
                "tracked": False,
            }
    return {
        "ok": True,
        "configured": configured,
        "masked_token": _mask_token(token),
        "settings": settings,
        "rate_limits": rate_limits,
    }


async def _probe_client(client: XClient) -> tuple[int, dict[str, Any]]:
    """Probe X API v2 connectivity and return (latency_ms, rate_limit_dict)."""
    started = time.perf_counter()
    try:
        await client.get_counts("x", granularity="day")
        rl = _serialize_rate_limit(
            client.get_rate_limit_status("counts", fallback_to_last=False),
            endpoint="counts",
        )
    except XAPIAuthError:
        # Some X API tiers restrict counts; fall back to recent search probe.
        await client.search_recent("from:X", max_results=10)
        rl = _serialize_rate_limit(
            client.get_rate_limit_status("search", fallback_to_last=False),
            endpoint="search",
        )
    latency_ms = max(1, int((time.perf_counter() - started) * 1000))
    return latency_ms, rl


async def test_connection(body: dict[str, Any] | None = None) -> dict[str, Any]:
    """Verify X API v2 connectivity using a candidate token or stored credentials."""
    if body is not None and not isinstance(body, dict):
        return _error_payload("invalid_arguments", "Request body must be a JSON object.")

    async def _exec() -> dict[str, Any]:
        candidate = _optional_str((body or {}).get("bearer_token"), "bearer_token")
        if candidate is not None and candidate != "":
            if not candidate.strip(" "):
                raise XValidationError("Bearer token cannot be empty.")
            try:
                clean_token = validate_bearer_token(candidate)
            except XCredentialsError as exc:
                raise XValidationError(str(exc)) from None
            temp_client = XClient(
                bearer_token=clean_token,
                user_agent=_resolve_user_agent(),
                allow_env_fallback=False,
            )
            try:
                latency_ms, rl = await _probe_client(temp_client)
            finally:
                await temp_client.aclose()
            masked = _mask_token(clean_token)
        else:
            async with _leased_async_client() as client:
                latency_ms, rl = await _probe_client(client)
                token_for_mask = (
                    client.bearer_token
                    if isinstance(getattr(client, "bearer_token", None), str)
                    else resolve_bearer_token()
                )
            masked = _mask_token(token_for_mask)

        logging_state.record_activity(
            "INFO",
            f"Connection test succeeded ({latency_ms}ms, endpoint={rl.get('endpoint')}).",
        )
        return {
            "reachable": True,
            "latency_ms": latency_ms,
            "masked_token": masked,
            "rate_limit": rl,
        }

    return await _run_endpoint(_exec)


def _persist_bearer_token(token: str) -> None:
    """Persist X_BEARER_TOKEN via Hermes secure credential helper; fail closed if unavailable."""
    try:
        from hermes_cli.config import save_env_value_secure
    except ImportError as exc:
        raise PersistenceUnavailableError(
            "Secure credential persistence (hermes_cli.config.save_env_value_secure) is unavailable."
        ) from exc

    result = save_env_value_secure("X_BEARER_TOKEN", token)
    if isinstance(result, dict) and result.get("success") is False:
        reason = result.get("error") or "credential store rejected write"
        raise PersistenceUnavailableError(f"Failed to persist X_BEARER_TOKEN: {reason}")


def _broadcast_settings_changed() -> None:
    """Notify connected Desktop clients that x-search settings/credentials changed."""
    try:
        from hermes_cli.plugin_events import broadcast_plugin_event

        broadcast_plugin_event("x-search", "settings.changed", {"written": []})
    except ImportError:
        pass
    except Exception:
        pass


async def save_credentials(body: dict[str, Any]) -> dict[str, Any]:
    """Validate (optionally live-verify) and persist X_BEARER_TOKEN securely."""
    if not isinstance(body, dict):
        return _error_payload("invalid_arguments", "Request body must be a JSON object.")

    raw_token = body.get("bearer_token")
    if not isinstance(raw_token, str) or not raw_token.strip(" "):
        return _error_payload("validation_error", "Bearer token cannot be empty.")

    try:
        clean_token = validate_bearer_token(raw_token)
    except XCredentialsError as exc:
        logging_state.record_activity("WARNING", f"Validation error: {exc}")
        return _error_payload("validation_error", str(exc))

    try:
        verify = _coerce_bool(body.get("verify"), True, "verify")
    except ValueError as exc:
        return _error_payload("invalid_arguments", str(exc))

    latency_ms: int | None = None
    rate_limit: dict[str, Any] | None = None

    if verify:
        probe = await test_connection({"bearer_token": clean_token})
        if not probe.get("ok"):
            return probe
        latency_ms = probe.get("latency_ms")
        rate_limit = probe.get("rate_limit")

    try:
        _persist_bearer_token(clean_token)
        await reset_desktop_client()
        hermes_tools.reset_clients()
        _broadcast_settings_changed()
    except PersistenceUnavailableError as exc:
        safe_msg = logging_state._redact_secrets(str(exc))
        if len(clean_token) >= 6 and clean_token in safe_msg:
            safe_msg = safe_msg.replace(clean_token, "[REDACTED]")
        logger.warning("Credential persistence unavailable for X_BEARER_TOKEN: %s", safe_msg)
        return _error_payload("persistence_unavailable", safe_msg)
    except Exception as exc:
        logger.error("Failed to persist X_BEARER_TOKEN (%s)", type(exc).__name__)
        return _error_payload("unexpected_error", f"Failed to save token ({type(exc).__name__}).")

    masked = _mask_token(clean_token)
    logging_state.record_activity(
        "INFO",
        f"Saved X_BEARER_TOKEN ({masked}, verified={verify}).",
    )
    return {
        "ok": True,
        "configured": True,
        "verified": verify,
        "masked_token": masked,
        "latency_ms": latency_ms,
        "rate_limit": rate_limit,
    }


async def run_search(body: dict[str, Any]) -> dict[str, Any]:
    """Execute a recent or full-archive search request."""
    if not isinstance(body, dict):
        return _error_payload("invalid_arguments", "Request body must be a JSON object.")

    mode = str(body.get("mode") or "recent").strip().lower()
    if mode not in {"recent", "full_archive"}:
        return _error_payload(
            "validation_error",
            f"Unsupported search mode '{mode}'. Expected 'recent' or 'full_archive'.",
        )

    auth_hint = _ARCHIVE_AUTH_HINT if mode == "full_archive" else None

    async def _exec() -> dict[str, Any]:
        query = body.get("query")
        if not isinstance(query, str) or not query.strip():
            raise XValidationError("Missing required parameter 'query'.")

        settings = _read_plugin_settings()
        max_results = _coerce_int(
            body.get("max_results"),
            settings["default_max_results"],
            "max_results",
        )
        sort_order = (
            _optional_str(body.get("sort_order"), "sort_order") or (settings["default_sort_order"])
        )
        next_token = _optional_str(body.get("next_token"), "next_token")
        start_time = _optional_str(body.get("start_time"), "start_time")
        end_time = _optional_str(body.get("end_time"), "end_time")

        started = time.perf_counter()
        async with _leased_async_client() as client:
            if mode == "full_archive":
                res = await client.search_all(
                    query=query,
                    start_time=start_time,
                    end_time=end_time,
                    max_results=max_results,
                    next_token=next_token,
                    sort_order=sort_order,
                )
            else:
                recent_kwargs: dict[str, Any] = {}
                if start_time is not None:
                    recent_kwargs["start_time"] = start_time
                if end_time is not None:
                    recent_kwargs["end_time"] = end_time
                res = await client.search_recent(
                    query=query,
                    max_results=max_results,
                    next_token=next_token,
                    sort_order=sort_order,
                    **recent_kwargs,
                )
        latency_ms = max(1, int((time.perf_counter() - started) * 1000))
        logging_state.record_activity(
            "INFO",
            f"search({mode}) returned {res.result_count} post(s) in {latency_ms}ms.",
        )
        return _serialize_search_response(res, scope=mode)

    return await _run_endpoint(_exec, auth_hint=auth_hint)


async def run_counts(body: dict[str, Any]) -> dict[str, Any]:
    """Execute a post volume counts request."""
    if not isinstance(body, dict):
        return _error_payload("invalid_arguments", "Request body must be a JSON object.")

    try:
        full_archive_flag = _coerce_bool(body.get("full_archive"), False, "full_archive")
    except ValueError as exc:
        return _error_payload("invalid_arguments", str(exc))

    async def _exec() -> dict[str, Any]:
        _read_plugin_settings()
        query = body.get("query")
        if not isinstance(query, str) or not query.strip():
            raise XValidationError("Missing required parameter 'query'.")
        granularity = _optional_str(body.get("granularity"), "granularity") or "day"
        start_time = _optional_str(body.get("start_time"), "start_time")
        end_time = _optional_str(body.get("end_time"), "end_time")
        next_token = _optional_str(body.get("next_token"), "next_token")
        full_archive = _coerce_bool(body.get("full_archive"), False, "full_archive")
        started = time.perf_counter()
        async with _leased_async_client() as client:
            res = await client.get_counts(
                query=query,
                granularity=granularity,
                start_time=start_time,
                end_time=end_time,
                full_archive=full_archive,
                next_token=next_token,
            )
        latency_ms = max(1, int((time.perf_counter() - started) * 1000))
        logging_state.record_activity(
            "INFO",
            f"counts({'all' if full_archive else 'recent'}, {res.granularity}) total={res.total_count} in {latency_ms}ms.",
        )
        return _serialize_post_counts(res, query=query, full_archive=full_archive)

    return await _run_endpoint(_exec, auth_hint=_ARCHIVE_AUTH_HINT if full_archive_flag else None)


async def run_get_post(body: dict[str, Any]) -> dict[str, Any]:
    """Fetch a single post by ID or URL."""
    if not isinstance(body, dict):
        return _error_payload("invalid_arguments", "Request body must be a JSON object.")

    async def _exec() -> dict[str, Any]:
        _read_plugin_settings()
        post_id_or_url = body.get("post_id_or_url")
        if not isinstance(post_id_or_url, str) or not post_id_or_url.strip():
            raise XValidationError("Missing required parameter 'post_id_or_url'.")
        started = time.perf_counter()
        async with _leased_async_client() as client:
            post = await client.get_post(post_id_or_url)
        latency_ms = max(1, int((time.perf_counter() - started) * 1000))
        logging_state.record_activity(
            "INFO",
            f"get_post({post.id}) completed in {latency_ms}ms.",
        )
        return {"post": _serialize_post(post)}

    return await _run_endpoint(_exec)


async def get_rate_limits(endpoint: str | None = None) -> dict[str, Any]:
    """Return tracked rate limit status for one endpoint or all endpoints."""

    async def _exec() -> dict[str, Any]:
        clean_arg = _optional_str(endpoint, "endpoint")
        async with _leased_async_client() as client:
            raw_token = getattr(client, "bearer_token", None)
            digest = (
                hermes_tools.token_digest(raw_token)
                if isinstance(raw_token, str) and raw_token
                else ""
            )
            shared = hermes_tools.get_shared_rate_limits_map(digest)
            if clean_arg:
                clean = clean_arg.strip().lower()
                status = client.get_rate_limit_status(clean, fallback_to_last=False)
                if status.limit is None:
                    shared_ep = shared.get(clean)
                    if shared_ep is not None and shared_ep.limit is not None:
                        status = shared_ep
                return _serialize_rate_limit(status, endpoint=clean)
            result_limits: dict[str, Any] = {}
            for ep in _ENDPOINTS:
                status = client.get_rate_limit_status(ep, fallback_to_last=False)
                if status.limit is None:
                    shared_ep = shared.get(ep)
                    if shared_ep is not None and shared_ep.limit is not None:
                        status = shared_ep
                result_limits[ep] = _serialize_rate_limit(status, endpoint=ep)
            return {"rate_limits": result_limits}

    return await _run_endpoint(_exec)


async def get_logs(level: str | None = None, limit: int = 100) -> dict[str, Any]:
    """Return captured activity log entries and active logging configuration."""
    _read_plugin_settings()
    cfg = logging_state.get_logging_config()
    entries = logging_state.get_log_entries(level=level, limit=limit)
    return {"ok": True, **cfg, "entries": entries}


async def clear_logs() -> dict[str, Any]:
    """Clear all captured activity log entries."""
    logging_state.clear_log_entries()
    return {"ok": True}


async def update_logging(body: dict[str, Any]) -> dict[str, Any]:
    """Update runtime logging level and request-logging toggle immediately."""
    if not isinstance(body, dict):
        return _error_payload("invalid_arguments", "Request body must be a JSON object.")

    raw_level = body.get("log_level")
    if raw_level is not None:
        if not isinstance(raw_level, str) or raw_level.strip().upper() not in _ALLOWED_LOG_LEVELS:
            return _error_payload(
                "validation_error",
                "log_level must be one of DEBUG, INFO, WARNING, ERROR.",
            )

    try:
        log_requests = (
            _coerce_bool(body.get("log_requests"), True, "log_requests")
            if "log_requests" in body and body.get("log_requests") is not None
            else None
        )
    except ValueError as exc:
        return _error_payload("invalid_arguments", str(exc))

    cfg = logging_state.apply_logging_config(
        log_level=raw_level.strip().upper() if isinstance(raw_level, str) else None,
        log_requests=log_requests,
    )
    logging_state.record_activity(
        "INFO",
        f"Logging updated: level={cfg['log_level']}, log_requests={cfg['log_requests']}.",
    )
    return {"ok": True, **cfg}
