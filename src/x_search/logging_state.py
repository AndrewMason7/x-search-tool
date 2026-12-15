"""Thread-safe redacted ring-buffer activity log and logging config for x-search."""

from __future__ import annotations

import logging
import os
import re
import threading
from collections import deque
from datetime import UTC, datetime
from typing import Any

_ALLOWED_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
_LEVEL_RANK = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
}

_BEARER_PATTERN = re.compile(r"(Bearer\s+)([^\s\"']+)", re.IGNORECASE)

_state_lock = threading.Lock()
_log_level: str = "INFO"
_log_requests: bool = True
_entries: deque[dict[str, Any]] = deque(maxlen=200)
_handler_installed = False


def _redact_secrets(text: str) -> str:
    """Mask any configured X bearer tokens or Authorization Bearer strings."""
    cleaned = _BEARER_PATTERN.sub(r"\1[REDACTED]", text)
    for env_name in ("X_BEARER_TOKEN", "TWITTER_BEARER_TOKEN"):
        val = (os.getenv(env_name) or "").strip()
        if val and len(val) >= 6 and val in cleaned:
            cleaned = cleaned.replace(val, "[REDACTED]")
    try:
        from agent.secret_scope import get_secret

        for env_name in ("X_BEARER_TOKEN", "TWITTER_BEARER_TOKEN"):
            val = (get_secret(env_name) or "").strip()
            if val and len(val) >= 6 and val in cleaned:
                cleaned = cleaned.replace(val, "[REDACTED]")
    except Exception:
        pass
    try:
        from agent.redact import redact_sensitive_text

        redacted = redact_sensitive_text(cleaned, force=True)
        if isinstance(redacted, str):
            cleaned = redacted
    except Exception:
        pass
    return cleaned


class _RingBufferHandler(logging.Handler):
    """Captures x_search logger records into a bounded, secret-redacted ring buffer."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
        except Exception:
            msg = record.getMessage()
        safe_msg = _redact_secrets(msg)
        entry = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": safe_msg,
        }
        with _state_lock:
            _entries.append(entry)


_ring_handler = _RingBufferHandler()
_ring_handler.setFormatter(logging.Formatter("%(message)s"))


def ensure_ring_handler() -> None:
    """Attach the ring-buffer handler idempotently to the x_search package logger."""
    global _handler_installed
    pkg_logger = logging.getLogger("x_search")
    with _state_lock:
        if not _handler_installed or _ring_handler not in pkg_logger.handlers:
            pkg_logger.addHandler(_ring_handler)
            _handler_installed = True


def apply_logging_config(
    *,
    log_level: str | None = None,
    log_requests: bool | None = None,
) -> dict[str, Any]:
    """Validate and apply x-search logging level and request-logging flag."""
    global _log_level, _log_requests
    ensure_ring_handler()

    with _state_lock:
        if isinstance(log_level, str):
            upper = log_level.strip().upper()
            if upper in _LEVEL_RANK:
                _log_level = upper
        if isinstance(log_requests, bool):
            _log_requests = log_requests

        target_level = _log_level
        target_requests = _log_requests

    logging.getLogger("x_search").setLevel(_LEVEL_RANK[target_level])
    return {"log_level": target_level, "log_requests": target_requests}


def get_logging_config() -> dict[str, Any]:
    """Return the active logging configuration."""
    with _state_lock:
        return {"log_level": _log_level, "log_requests": _log_requests}


def is_request_logging_enabled() -> bool:
    """Return whether API request activity logging is enabled."""
    with _state_lock:
        return _log_requests


def record_activity(level: str, message: str) -> None:
    """Emit an activity log record respecting log_requests for INFO/DEBUG."""
    ensure_ring_handler()
    upper = level.strip().upper()
    rank = _LEVEL_RANK.get(upper, logging.INFO)
    if rank < logging.WARNING and not is_request_logging_enabled():
        return
    activity_logger = logging.getLogger("x_search.activity")
    activity_logger.log(rank, message)


def get_log_entries(*, level: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    """Return captured log entries, optionally filtered by minimum severity."""
    min_rank = _LEVEL_RANK.get((level or "").strip().upper(), 0)
    bounded = max(1, min(limit, 200))
    with _state_lock:
        items = list(_entries)
    if min_rank:
        items = [e for e in items if _LEVEL_RANK.get(e["level"], 0) >= min_rank]
    return items[-bounded:]


def clear_log_entries() -> None:
    """Clear all buffered log entries."""
    with _state_lock:
        _entries.clear()
