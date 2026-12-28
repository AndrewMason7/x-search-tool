"""HTTP client for interacting with the X (Twitter) API v2."""

import asyncio
import logging
import os
import random
import re
import threading
from datetime import datetime
from types import TracebackType
from typing import Any, Self
from urllib.parse import urlparse

import httpx

from x_search.models import (
    Author,
    CountBucket,
    Post,
    PostCountsResponse,
    PublicMetrics,
    RateLimitStatus,
    SearchResponse,
)

logger = logging.getLogger("x_search.client")


class XSearchError(Exception):
    """Base exception for X search errors."""


class XCredentialsError(XSearchError):
    """Authentication credentials missing or invalid in configuration."""

    def __init__(self, message: str, *, code: str = "missing_credentials") -> None:
        super().__init__(message)
        self.code = code


class XValidationError(XSearchError):
    """Input query or argument validation failed."""


class XAPIError(XSearchError):
    """General X API error or network failure."""


class XAPIAuthError(XSearchError):
    """Authentication or authorization failure (HTTP 401/403)."""


class XRateLimitError(XSearchError):
    """Rate limit exceeded (HTTP 429)."""

    def __init__(self, message: str, rate_limit: RateLimitStatus | None = None) -> None:
        super().__init__(message)
        self.rate_limit = rate_limit


_POST_URL_PATTERN = re.compile(r"(?:^|/)status(?:es)?/(\d{1,30})(?:[/?#]|$)")
_NUMERIC_ID_PATTERN = re.compile(r"^\d{1,30}$")
_MAX_POST_INPUT_LEN = 512
_ALLOWED_DOMAINS = {"x.com", "www.x.com", "twitter.com", "www.twitter.com"}
_ALLOWED_SORT_ORDERS = {"recency", "relevancy"}
_VALID_BEARER_TOKEN_PATTERN = re.compile(r"^[\x21-\x7e]+$")
_HEADER_CONTROL_PATTERN = re.compile(r"[\x00-\x1f\x7f]")
_QUOTED_BEARER_REDACT_PATTERN = re.compile(
    r"(['\"])(Bearer\s+)(?:(?!\1).)+(\1)", re.IGNORECASE | re.DOTALL
)
_BEARER_REDACT_PATTERN = re.compile(r"(Bearer\s+)([^\s\"']+)", re.IGNORECASE)
_MAX_ERROR_RESPONSE_LEN = 500
_INVALID_BEARER_TOKEN_MESSAGE = (
    "Invalid X API Bearer Token: must contain only printable ASCII characters "
    "with no whitespace or control characters."
)

DEFAULT_TIMEOUT = httpx.Timeout(connect=5.0, read=15.0, write=10.0, pool=5.0)


def is_valid_bearer_token(token: str) -> bool:
    """Return True if token (ignoring outer ASCII spaces) is a valid HTTP Bearer token value."""
    if not isinstance(token, str):
        return False
    cleaned = token.strip(" ")
    return bool(cleaned) and _VALID_BEARER_TOKEN_PATTERN.fullmatch(cleaned) is not None


def validate_bearer_token(token: str) -> str:
    """Validate and normalize an X API Bearer Token before storage or header construction.

    Rejects empty values, embedded control characters (\\x00-\\x1f, \\x7f, including \\r, \\n, \\t),
    internal whitespace, and non-ASCII characters without ever echoing the raw token value.
    """
    if not isinstance(token, str):
        raise XCredentialsError(_INVALID_BEARER_TOKEN_MESSAGE, code="invalid_credentials")
    cleaned = token.strip(" ")
    if not cleaned:
        raise XCredentialsError(
            "X_BEARER_TOKEN or TWITTER_BEARER_TOKEN environment variable not set. "
            "Please configure your X Bearer Token.",
            code="missing_credentials",
        )
    if _VALID_BEARER_TOKEN_PATTERN.fullmatch(cleaned) is None:
        raise XCredentialsError(_INVALID_BEARER_TOKEN_MESSAGE, code="invalid_credentials")
    return cleaned


def _resolve_env_bearer_token() -> str:
    """Read ambient X Bearer Token from process environment (standalone CLI/MCP fallback only)."""
    return os.getenv("X_BEARER_TOKEN") or os.getenv("TWITTER_BEARER_TOKEN") or ""


def _summarize_transport_error(exc: BaseException) -> str:
    """Return a safe, categorized summary for an httpx transport/request exception."""
    exc_name = type(exc).__name__
    if isinstance(exc, httpx.TimeoutException):
        category = "timeout"
    elif isinstance(exc, httpx.ConnectError):
        category = "connection error"
    elif isinstance(exc, httpx.ProtocolError):
        category = "protocol error"
    elif isinstance(exc, httpx.TransportError):
        category = "transport error"
    else:
        category = "request error"
    return f"{category} ({exc_name})"


def extract_post_id(post_id_or_url: str) -> str:
    """Extract numeric post ID from a raw ID or an X/Twitter URL."""
    cleaned = post_id_or_url.strip().strip("<>\"'")
    if not cleaned or len(cleaned) > _MAX_POST_INPUT_LEN:
        raise XValidationError(f"Invalid post ID or URL: {post_id_or_url}")

    if _NUMERIC_ID_PATTERN.fullmatch(cleaned):
        return cleaned

    try:
        parsed = urlparse(cleaned if "://" in cleaned else f"https://{cleaned}")
        domain = (parsed.hostname or "").lower()
        if domain and domain not in _ALLOWED_DOMAINS:
            raise XValidationError(f"Invalid post ID or URL: untrusted domain '{domain}'")

        match = _POST_URL_PATTERN.search(parsed.path)
        if match:
            return match.group(1)
    except Exception as err:
        if isinstance(err, XValidationError):
            raise
        raise XValidationError(f"Invalid post ID or URL: {post_id_or_url}") from err

    raise XValidationError(f"Invalid post ID or URL: {post_id_or_url}")


def validate_iso_timestamp(param_name: str, ts_str: str) -> str:
    """Validate that timestamp string conforms to RFC 3339 / ISO 8601 with timezone."""
    cleaned = ts_str.strip()
    if not cleaned:
        raise XValidationError(f"Timestamp '{param_name}' cannot be empty.")
    try:
        dt = datetime.fromisoformat(cleaned)
        # RFC 3339 requires time and timezone offset (e.g. 'Z' or '+00:00')
        if dt.tzinfo is None:
            raise ValueError("Missing timezone offset")
        if "T" not in cleaned and " " not in cleaned:
            raise ValueError("Date-only strings not allowed for X API RFC 3339 timestamps")
        return cleaned
    except ValueError as e:
        raise XValidationError(
            f"Invalid '{param_name}' timestamp format: '{ts_str}'. Expected RFC 3339 with timezone (e.g. '2026-01-01T00:00:00Z')."
        ) from e


def validate_time_range(start_time: str | None, end_time: str | None) -> None:
    """Validate that start_time is chronologically before end_time."""
    if start_time and end_time:
        st_dt = datetime.fromisoformat(start_time)
        et_dt = datetime.fromisoformat(end_time)
        if st_dt >= et_dt:
            raise XValidationError(
                f"Invalid time range: start_time ('{start_time}') must be earlier than end_time ('{end_time}')."
            )


class XClient:
    """Client for X API v2 recent search, full-archive search, counts, and post endpoints."""

    BASE_URL = "https://api.x.com/2"

    def __init__(
        self,
        bearer_token: str | None = None,
        http_client: httpx.AsyncClient | None = None,
        timeout: float | httpx.Timeout = DEFAULT_TIMEOUT,
        max_retries: int = 2,
        backoff_base: float = 0.2,
        user_agent: str | None = None,
        allow_env_fallback: bool = True,
    ) -> None:
        raw_token = "" if bearer_token is None else bearer_token
        if not isinstance(raw_token, str):
            raise XCredentialsError(_INVALID_BEARER_TOKEN_MESSAGE, code="invalid_credentials")
        if not raw_token.strip(" ") and allow_env_fallback:
            raw_token = _resolve_env_bearer_token()
        token = validate_bearer_token(raw_token)
        resolved_ua = (user_agent or "x-search-tool/0.2.0").strip(" ")
        if (
            not resolved_ua
            or not resolved_ua.isascii()
            or _HEADER_CONTROL_PATTERN.search(resolved_ua)
        ):
            raise XValidationError(
                "Invalid User-Agent header value: must contain only printable ASCII characters."
            )
        self._bearer_token = token
        self._timeout = timeout if isinstance(timeout, httpx.Timeout) else httpx.Timeout(timeout)
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._rate_limit_lock = threading.Lock()
        self._rate_limits: dict[str, RateLimitStatus] = {}

        self._headers = {
            "Authorization": f"Bearer {self._bearer_token}",
            "User-Agent": resolved_ua,
            "Accept": "application/json",
        }

        self._external_client = http_client
        self._internal_client: httpx.AsyncClient | None = None
        self._client_lock: asyncio.Lock | None = None
        self._lock_loop: asyncio.AbstractEventLoop | None = None

    @property
    def bearer_token(self) -> str:
        """Returns the configured Bearer Token."""
        return self._bearer_token

    def __repr__(self) -> str:
        masked = (
            f"{self._bearer_token[:4]}...{self._bearer_token[-4:]}"
            if len(self._bearer_token) > 8
            else "****"
        )
        return f"<XClient base_url={self.BASE_URL!r} token={masked!r}>"

    def __str__(self) -> str:
        return self.__repr__()

    def _get_lock(self) -> asyncio.Lock:
        try:
            curr_loop = asyncio.get_running_loop()
        except RuntimeError:
            curr_loop = None
        if self._client_lock is None or self._lock_loop is not curr_loop:
            self._client_lock = asyncio.Lock()
            self._lock_loop = curr_loop
        return self._client_lock

    async def _get_http_client(self) -> httpx.AsyncClient:
        """Returns the shared connection-pooled HTTP client, scoped safely to the active loop."""
        if self._external_client:
            return self._external_client

        try:
            curr_loop = asyncio.get_running_loop()
        except RuntimeError:
            curr_loop = None

        async with self._get_lock():
            if (
                self._internal_client is not None
                and not self._internal_client.is_closed
                and self._lock_loop is not None
                and self._lock_loop is not curr_loop
            ):
                logger.debug("Event loop changed; refreshing internal HTTP client")
                try:
                    await self._internal_client.aclose()
                except Exception:
                    pass
                self._internal_client = None

            if self._internal_client is None or self._internal_client.is_closed:
                verify: Any = True
                try:
                    from agent.ssl_verify import resolve_httpx_verify

                    verify = resolve_httpx_verify(base_url=self.BASE_URL)
                except ImportError:
                    verify = True
                self._internal_client = httpx.AsyncClient(
                    timeout=self._timeout,
                    verify=verify,
                    follow_redirects=False,
                    limits=httpx.Limits(
                        max_keepalive_connections=10,
                        max_connections=20,
                        keepalive_expiry=30.0,
                    ),
                )
            return self._internal_client

    async def aclose(self) -> None:
        """Close managed network resources."""
        async with self._get_lock():
            if self._internal_client and not self._internal_client.is_closed:
                logger.debug("Closing persistent HTTP client connection pool")
                await self._internal_client.aclose()
                self._internal_client = None

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    def _get_headers(self) -> dict[str, str]:
        return self._headers

    def _update_rate_limit(self, endpoint_key: str, headers: httpx.Headers) -> None:
        status = RateLimitStatus.from_headers(headers)
        if status.limit is None and status.remaining is None and status.reset_at is None:
            return
        with self._rate_limit_lock:
            self._rate_limits[endpoint_key] = status
            self._rate_limits["_last"] = status
        logger.debug(
            "Rate limit updated for %s: %s/%s remaining (resets in %ss)",
            endpoint_key,
            status.remaining,
            status.limit,
            status.reset_seconds,
        )

    def get_rate_limit_status(
        self, endpoint_key: str = "search", *, fallback_to_last: bool = True
    ) -> RateLimitStatus:
        """Returns the rate limit status for a specific endpoint category or most recent."""
        with self._rate_limit_lock:
            status = self._rate_limits.get(endpoint_key)
            if status is not None:
                return status
            if fallback_to_last:
                return self._rate_limits.get("_last") or RateLimitStatus()
            return RateLimitStatus()

    def _sanitize_error_text(self, raw: str, fallback: str) -> str:
        cleaned = _QUOTED_BEARER_REDACT_PATTERN.sub(r"\1\2[REDACTED]\3", raw)
        cleaned = _BEARER_REDACT_PATTERN.sub(r"\1[REDACTED]", cleaned)
        if len(self._bearer_token) >= 6 and self._bearer_token in cleaned:
            cleaned = cleaned.replace(self._bearer_token, "[REDACTED]")
        cleaned = _HEADER_CONTROL_PATTERN.sub(" ", cleaned)
        cleaned = " ".join(cleaned.split())
        if not cleaned:
            return fallback
        if len(cleaned) > _MAX_ERROR_RESPONSE_LEN:
            return f"{cleaned[: _MAX_ERROR_RESPONSE_LEN - 3]}..."
        return cleaned

    def _parse_error_response(self, response: httpx.Response) -> str:
        fallback = f"HTTP {response.status_code}"
        try:
            data = response.json()
            if isinstance(data, dict):
                if "errors" in data and isinstance(data["errors"], list) and data["errors"]:
                    err = data["errors"][0]
                    if isinstance(err, dict) and "message" in err:
                        return self._sanitize_error_text(str(err["message"]), fallback)
                if "detail" in data:
                    return self._sanitize_error_text(str(data["detail"]), fallback)
                if "title" in data:
                    return self._sanitize_error_text(str(data["title"]), fallback)
            return self._sanitize_error_text(response.text, fallback)
        except (ValueError, KeyError):
            return self._sanitize_error_text(response.text, fallback)

    def _extract_retry_after(self, headers: httpx.Headers) -> float | None:
        try:
            from agent.retry_utils import parse_retry_after_seconds

            return parse_retry_after_seconds(headers)
        except ImportError:
            pass
        retry_after = headers.get("retry-after")
        if not retry_after:
            return None
        stripped = retry_after.strip()
        if stripped.isdigit():
            return float(stripped)
        return None

    def _calculate_backoff(self, attempt: int, retry_after: float | None = None) -> float:
        """Calculate retry delay with full jitter to avoid thundering herds."""
        if retry_after is not None:
            jitter = random.uniform(0.01, 0.5) if retry_after > 0 else 0.0
            return min(retry_after, 60.0) + jitter
        ceiling = self._backoff_base * (2**attempt)
        return random.uniform(0.01, max(0.01, ceiling))

    async def _send_request(
        self,
        method: str,
        url: str,
        params: dict[str, Any] | None = None,
        endpoint_key: str = "search",
    ) -> dict[str, Any]:
        headers = self._get_headers()

        attempt = 0
        while True:
            try:
                client = await self._get_http_client()
                logger.debug(
                    "Sending HTTP %s request to %s (endpoint=%s, attempt=%d)",
                    method,
                    url,
                    endpoint_key,
                    attempt + 1,
                )
                res = await client.request(method, url, headers=headers, params=params)
                self._update_rate_limit(endpoint_key, res.headers)

                # Retry on transient server errors (500, 502, 503, 504)
                if res.status_code in (500, 502, 503, 504) and attempt < self._max_retries:
                    attempt += 1
                    retry_after = self._extract_retry_after(res.headers)
                    sleep_time = self._calculate_backoff(attempt, retry_after)
                    logger.warning(
                        "Transient HTTP %d from X API; retrying in %.2fs (attempt %d/%d)",
                        res.status_code,
                        sleep_time,
                        attempt,
                        self._max_retries,
                    )
                    await asyncio.sleep(sleep_time)
                    continue

                return self._handle_response(res, endpoint_key=endpoint_key)

            except httpx.LocalProtocolError as e:
                summary = _summarize_transport_error(e)
                logger.error("HTTP protocol error communicating with X API: %s", summary)
                raise XAPIError(f"Network error communicating with X API: {summary}") from None
            except (
                httpx.ConnectError,
                httpx.TimeoutException,
                httpx.ProtocolError,
                httpx.TransportError,
            ) as e:
                if attempt < self._max_retries:
                    attempt += 1
                    sleep_time = self._calculate_backoff(attempt)
                    logger.warning(
                        "Transient network error (%s); retrying in %.2fs (attempt %d/%d)",
                        type(e).__name__,
                        sleep_time,
                        attempt,
                        self._max_retries,
                    )
                    await asyncio.sleep(sleep_time)
                    continue
                summary = _summarize_transport_error(e)
                logger.error("Network failure communicating with X API: %s", summary)
                raise XAPIError(f"Network error communicating with X API: {summary}") from None
            except httpx.RequestError as e:
                summary = _summarize_transport_error(e)
                logger.error("HTTP request error communicating with X API: %s", summary)
                raise XAPIError(f"Network error communicating with X API: {summary}") from None

    def _handle_response(self, res: httpx.Response, endpoint_key: str = "search") -> dict[str, Any]:
        if res.status_code == 200:
            return res.json()

        error_msg = self._parse_error_response(res)
        if res.status_code in (401, 403):
            raise XAPIAuthError(f"Unauthorized ({res.status_code}): {error_msg}")
        if res.status_code == 429:
            raise XRateLimitError(
                f"Rate limit exceeded (429): {error_msg}",
                rate_limit=self.get_rate_limit_status(endpoint_key),
            )
        raise XAPIError(f"X API Error ({res.status_code}): {error_msg}")

    def _parse_users(self, data: dict[str, Any]) -> dict[str, Author]:
        users_map: dict[str, Author] = {}
        includes = data.get("includes")
        if isinstance(includes, dict):
            raw_users = includes.get("users")
            if isinstance(raw_users, list):
                for u in raw_users:
                    if isinstance(u, dict) and "id" in u:
                        verified = bool(u.get("verified", False)) or (
                            bool(u.get("verified_type")) and u.get("verified_type") != "none"
                        )
                        users_map[str(u["id"])] = Author(
                            id=str(u["id"]),
                            username=u.get("username", ""),
                            name=u.get("name", ""),
                            verified=verified,
                            profile_image_url=u.get("profile_image_url"),
                        )
        return users_map

    def _parse_post(self, item: dict[str, Any], users_map: dict[str, Author]) -> Post:
        author_id = item.get("author_id")
        author = users_map.get(str(author_id)) if author_id else None

        metrics = None
        if "public_metrics" in item and isinstance(item["public_metrics"], dict):
            pm = item["public_metrics"]
            metrics = PublicMetrics(
                retweet_count=pm.get("retweet_count", 0),
                reply_count=pm.get("reply_count", 0),
                like_count=pm.get("like_count", 0),
                quote_count=pm.get("quote_count", 0),
                impression_count=pm.get("impression_count"),
            )

        created_at = None
        if item.get("created_at"):
            try:
                created_at = datetime.fromisoformat(item["created_at"])
            except (ValueError, TypeError):
                created_at = None

        return Post(
            id=str(item["id"]),
            text=item.get("text", ""),
            created_at=created_at,
            author=author,
            metrics=metrics,
            edit_history_tweet_ids=item.get("edit_history_tweet_ids", []),
        )

    async def search_recent(
        self,
        query: str,
        max_results: int = 10,
        next_token: str | None = None,
        sort_order: str = "recency",
        start_time: str | None = None,
        end_time: str | None = None,
    ) -> SearchResponse:
        """Search recent posts (last 7 days) on X."""
        clean_query = query.strip()
        if not clean_query:
            raise XValidationError("Search query cannot be empty.")
        if len(clean_query) > 512:
            raise XValidationError(
                f"Search query exceeds X API limit of 512 characters (length: {len(clean_query)})."
            )
        if sort_order not in _ALLOWED_SORT_ORDERS:
            raise XValidationError(
                f"Invalid sort_order '{sort_order}'. Must be one of: {sorted(_ALLOWED_SORT_ORDERS)}"
            )

        clamped_max = max(10, min(max_results, 100))
        params: dict[str, Any] = {
            "query": clean_query,
            "max_results": clamped_max,
            "tweet.fields": "created_at,public_metrics,author_id,edit_history_tweet_ids",
            "expansions": "author_id",
            "user.fields": "username,name,verified,profile_image_url",
            "sort_order": sort_order,
        }
        validated_start = None
        validated_end = None
        if start_time and start_time.strip():
            validated_start = validate_iso_timestamp("start_time", start_time)
            params["start_time"] = validated_start
        if end_time and end_time.strip():
            validated_end = validate_iso_timestamp("end_time", end_time)
            params["end_time"] = validated_end
        validate_time_range(validated_start, validated_end)

        if next_token and next_token.strip():
            params["next_token"] = next_token.strip()

        url = f"{self.BASE_URL}/tweets/search/recent"
        payload = await self._send_request("GET", url, params=params, endpoint_key="search")

        users_map = self._parse_users(payload)
        posts: list[Post] = []
        raw_posts = payload.get("data")
        if isinstance(raw_posts, list):
            for item in raw_posts:
                if isinstance(item, dict) and "id" in item:
                    posts.append(self._parse_post(item, users_map))

        meta = payload.get("meta") or {}
        return SearchResponse(
            posts=posts,
            result_count=meta.get("result_count", len(posts)),
            newest_id=meta.get("newest_id"),
            oldest_id=meta.get("oldest_id"),
            next_token=meta.get("next_token"),
        )

    async def get_post(self, post_id_or_url: str) -> Post:
        """Fetch details for a single post by ID or URL."""
        post_id = extract_post_id(post_id_or_url)
        params: dict[str, Any] = {
            "tweet.fields": "created_at,public_metrics,author_id,edit_history_tweet_ids",
            "expansions": "author_id",
            "user.fields": "username,name,verified,profile_image_url",
        }
        url = f"{self.BASE_URL}/tweets/{post_id}"
        payload = await self._send_request("GET", url, params=params, endpoint_key="tweets")

        data = payload.get("data")
        if not data or not isinstance(data, dict):
            raise XAPIError(f"Post not found: {post_id}")

        users_map = self._parse_users(payload)
        return self._parse_post(data, users_map)

    async def search_all(
        self,
        query: str,
        start_time: str | None = None,
        end_time: str | None = None,
        max_results: int = 10,
        next_token: str | None = None,
        sort_order: str = "recency",
    ) -> SearchResponse:
        """Search full historical post archive (2006 to present) on X."""
        clean_query = query.strip()
        if not clean_query:
            raise XValidationError("Search query cannot be empty.")
        if len(clean_query) > 1024:
            raise XValidationError(
                f"Search query exceeds full-archive limit of 1024 characters (length: {len(clean_query)})."
            )
        if sort_order not in _ALLOWED_SORT_ORDERS:
            raise XValidationError(
                f"Invalid sort_order '{sort_order}'. Must be one of: {sorted(_ALLOWED_SORT_ORDERS)}"
            )

        clamped_max = max(10, min(max_results, 500))
        params: dict[str, Any] = {
            "query": clean_query,
            "max_results": clamped_max,
            "tweet.fields": "created_at,public_metrics,author_id,edit_history_tweet_ids",
            "expansions": "author_id",
            "user.fields": "username,name,verified,profile_image_url",
            "sort_order": sort_order,
        }
        validated_start = None
        validated_end = None
        if start_time and start_time.strip():
            validated_start = validate_iso_timestamp("start_time", start_time)
            params["start_time"] = validated_start
        if end_time and end_time.strip():
            validated_end = validate_iso_timestamp("end_time", end_time)
            params["end_time"] = validated_end
        validate_time_range(validated_start, validated_end)

        if next_token and next_token.strip():
            params["next_token"] = next_token.strip()

        url = f"{self.BASE_URL}/tweets/search/all"
        payload = await self._send_request("GET", url, params=params, endpoint_key="search_all")

        users_map = self._parse_users(payload)
        posts: list[Post] = []
        raw_posts = payload.get("data")
        if isinstance(raw_posts, list):
            for item in raw_posts:
                if isinstance(item, dict) and "id" in item:
                    posts.append(self._parse_post(item, users_map))

        meta = payload.get("meta") or {}
        return SearchResponse(
            posts=posts,
            result_count=meta.get("result_count", len(posts)),
            newest_id=meta.get("newest_id"),
            oldest_id=meta.get("oldest_id"),
            next_token=meta.get("next_token"),
        )

    async def get_counts(
        self,
        query: str,
        granularity: str = "day",
        start_time: str | None = None,
        end_time: str | None = None,
        full_archive: bool = False,
        next_token: str | None = None,
    ) -> PostCountsResponse:
        """Get post volume counts grouped by day, hour, or minute."""
        clean_query = query.strip()
        if not clean_query:
            raise XValidationError("Query cannot be empty.")
        max_query_len = 1024 if full_archive else 512
        if len(clean_query) > max_query_len:
            raise XValidationError(
                f"Query too long ({len(clean_query)} chars); maximum is {max_query_len} characters."
            )
        clean_granularity = granularity.strip().lower()
        if clean_granularity not in ("day", "hour", "minute"):
            raise XValidationError(
                f"Invalid granularity: '{granularity}'. Must be 'day', 'hour', or 'minute'."
            )

        endpoint = "all" if full_archive else "recent"
        url = f"{self.BASE_URL}/tweets/counts/{endpoint}"
        params: dict[str, Any] = {
            "query": clean_query,
            "granularity": clean_granularity,
        }
        validated_start = None
        validated_end = None
        if start_time and start_time.strip():
            validated_start = validate_iso_timestamp("start_time", start_time)
            params["start_time"] = validated_start
        if end_time and end_time.strip():
            validated_end = validate_iso_timestamp("end_time", end_time)
            params["end_time"] = validated_end
        validate_time_range(validated_start, validated_end)

        if next_token and next_token.strip():
            params["next_token"] = next_token.strip()

        payload = await self._send_request("GET", url, params=params, endpoint_key="counts")

        buckets: list[CountBucket] = []
        raw_data = payload.get("data")
        if isinstance(raw_data, list):
            for b in raw_data:
                if isinstance(b, dict) and "start" in b and "end" in b:
                    try:
                        start_dt = datetime.fromisoformat(b["start"])
                        end_dt = datetime.fromisoformat(b["end"])
                        buckets.append(
                            CountBucket(
                                start=start_dt,
                                end=end_dt,
                                tweet_count=int(b.get("tweet_count", 0)),
                            )
                        )
                    except (ValueError, TypeError):
                        continue

        meta = payload.get("meta") or {}
        raw_total = meta.get("total_tweet_count")
        if raw_total is not None:
            try:
                total_count = int(raw_total)
            except (ValueError, TypeError):
                total_count = sum(b.tweet_count for b in buckets)
        else:
            total_count = sum(b.tweet_count for b in buckets)

        return PostCountsResponse(
            total_count=total_count,
            granularity=clean_granularity,
            buckets=buckets,
            next_token=meta.get("next_token"),
        )
