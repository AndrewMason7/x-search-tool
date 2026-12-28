"""Profile-isolated, thread-safe redacted ring-buffer activity log and logging config."""

from __future__ import annotations

import logging
import re
import threading
from collections import OrderedDict, deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_ALLOWED_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
_LEVEL_RANK = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
}

_MAX_PROFILES = 32
_MAX_ENTRIES_PER_PROFILE = 200
_DEFAULT_PROFILE_KEY = "default"
_DEFAULT_LOG_LEVEL = "INFO"
_DEFAULT_LOG_REQUESTS = True

_QUOTED_BEARER_PATTERN = re.compile(
    r"(['\"])(Bearer\s+)(?:(?!\1).)+(\1)", re.IGNORECASE | re.DOTALL
)
_BEARER_PATTERN = re.compile(r"(Bearer\s+)([^\s\"']+)", re.IGNORECASE)
_SECRET_SPLIT_PATTERN = re.compile(r"[\r\n\t\x00]+")

_state_lock = threading.Lock()
_entries_by_profile: OrderedDict[str, deque[dict[str, Any]]] = OrderedDict()
_config_by_profile: OrderedDict[str, dict[str, Any]] = OrderedDict()
_handler_installed = False


def _canonical_path(raw: str | Path) -> str:
    return str(Path(raw).expanduser().resolve())


def current_profile_key() -> str:
    """Resolve the active Hermes profile key without falling back to launch-profile secrets."""
    try:
        from agent.secret_scope import current_secret_scope_home

        scoped_home = current_secret_scope_home()
        if isinstance(scoped_home, str) and scoped_home.strip():
            return _canonical_path(scoped_home.strip())
    except (ImportError, AttributeError, OSError, ValueError):
        pass

    try:
        from hermes_constants import get_hermes_home_override

        override = get_hermes_home_override()
        if isinstance(override, str) and override.strip():
            return _canonical_path(override.strip())
    except (ImportError, AttributeError, OSError, ValueError):
        pass

    try:
        from hermes_constants import get_hermes_home

        home = get_hermes_home()
        if home is not None and str(home).strip():
            return _canonical_path(home)
    except (ImportError, AttributeError, OSError, ValueError):
        pass

    return _DEFAULT_PROFILE_KEY


def _resolve_key(profile_key: str | None) -> str:
    if isinstance(profile_key, str) and profile_key.strip():
        return profile_key.strip()
    return current_profile_key()


def _get_or_create_config_unlocked(key: str) -> dict[str, Any]:
    cfg = _config_by_profile.get(key)
    if cfg is not None:
        _config_by_profile.move_to_end(key)
        return cfg
    cfg = {
        "log_level": _DEFAULT_LOG_LEVEL,
        "log_requests": _DEFAULT_LOG_REQUESTS,
    }
    _config_by_profile[key] = cfg
    while len(_config_by_profile) > _MAX_PROFILES:
        _config_by_profile.popitem(last=False)
    return cfg


def _get_or_create_entries_unlocked(key: str) -> deque[dict[str, Any]]:
    bucket = _entries_by_profile.get(key)
    if bucket is not None:
        _entries_by_profile.move_to_end(key)
        return bucket
    bucket = deque(maxlen=_MAX_ENTRIES_PER_PROFILE)
    _entries_by_profile[key] = bucket
    while len(_entries_by_profile) > _MAX_PROFILES:
        _entries_by_profile.popitem(last=False)
    return bucket


def _redact_secrets(text: str) -> str:
    """Mask Authorization Bearer strings and scoped X bearer tokens (never reads os.environ)."""
    cleaned = _QUOTED_BEARER_PATTERN.sub(r"\1\2[REDACTED]\3", text)
    cleaned = _BEARER_PATTERN.sub(r"\1[REDACTED]", cleaned)
    try:
        from agent.secret_scope import get_secret

        for env_name in ("X_BEARER_TOKEN", "TWITTER_BEARER_TOKEN"):
            raw_val = get_secret(env_name)
            if not isinstance(raw_val, str) or not raw_val:
                continue
            candidates = {raw_val, raw_val.strip(), repr(raw_val)[1:-1]}
            for part in _SECRET_SPLIT_PATTERN.split(raw_val):
                stripped_part = part.strip()
                if stripped_part:
                    candidates.add(stripped_part)
            for val in sorted(candidates, key=len, reverse=True):
                if val and len(val) >= 6 and val in cleaned:
                    cleaned = cleaned.replace(val, "[REDACTED]")
    except Exception:
        # Never fall back to os.environ and never break log emission when no scope is bound.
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
    """Captures x_search logger records into profile-isolated, redacted ring buffers."""

    def emit(self, record: logging.LogRecord) -> None:
        explicit_key = getattr(record, "_x_search_profile_key", None)
        key = _resolve_key(explicit_key if isinstance(explicit_key, str) else None)
        with _state_lock:
            cfg = _config_by_profile.get(key)
            min_level = cfg["log_level"] if cfg is not None else _DEFAULT_LOG_LEVEL
            if record.levelno < _LEVEL_RANK.get(min_level, logging.INFO):
                return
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
            _get_or_create_entries_unlocked(key).append(entry)


_ring_handler = _RingBufferHandler()
_ring_handler.setFormatter(logging.Formatter("%(message)s"))


def ensure_ring_handler() -> None:
    """Attach the ring-buffer handler idempotently without per-profile logger mutation."""
    global _handler_installed
    pkg_logger = logging.getLogger("x_search")
    with _state_lock:
        if not _handler_installed or _ring_handler not in pkg_logger.handlers:
            pkg_logger.addHandler(_ring_handler)
            pkg_logger.setLevel(logging.DEBUG)
            _handler_installed = True


def apply_logging_config(
    *,
    log_level: str | None = None,
    log_requests: bool | None = None,
    profile_key: str | None = None,
) -> dict[str, Any]:
    """Validate and apply logging level and request-logging toggle for one profile."""
    ensure_ring_handler()
    key = _resolve_key(profile_key)

    with _state_lock:
        cfg = _get_or_create_config_unlocked(key)
        if isinstance(log_level, str):
            upper = log_level.strip().upper()
            if upper in _LEVEL_RANK:
                cfg["log_level"] = upper
        if isinstance(log_requests, bool):
            cfg["log_requests"] = log_requests
        return {"log_level": cfg["log_level"], "log_requests": cfg["log_requests"]}


def get_logging_config(*, profile_key: str | None = None) -> dict[str, Any]:
    """Return the active profile's logging configuration."""
    key = _resolve_key(profile_key)
    with _state_lock:
        cfg = _config_by_profile.get(key)
        if cfg is None:
            return {
                "log_level": _DEFAULT_LOG_LEVEL,
                "log_requests": _DEFAULT_LOG_REQUESTS,
            }
        return {"log_level": cfg["log_level"], "log_requests": cfg["log_requests"]}


def is_request_logging_enabled(*, profile_key: str | None = None) -> bool:
    """Return whether API request activity logging is enabled for the active profile."""
    return bool(get_logging_config(profile_key=profile_key)["log_requests"])


def record_activity(level: str, message: str, *, profile_key: str | None = None) -> None:
    """Emit an activity log record respecting the active profile's log_requests flag."""
    ensure_ring_handler()
    key = _resolve_key(profile_key)
    upper = level.strip().upper()
    rank = _LEVEL_RANK.get(upper, logging.INFO)
    if rank < logging.WARNING and not is_request_logging_enabled(profile_key=key):
        return
    activity_logger = logging.getLogger("x_search.activity")
    activity_logger.log(rank, message, extra={"_x_search_profile_key": key})


def get_log_entries(
    *,
    level: str | None = None,
    limit: int = 100,
    profile_key: str | None = None,
) -> list[dict[str, Any]]:
    """Return captured log entries for the active profile, optionally filtered by severity."""
    key = _resolve_key(profile_key)
    min_rank = _LEVEL_RANK.get((level or "").strip().upper(), 0)
    bounded = max(1, min(limit, _MAX_ENTRIES_PER_PROFILE))
    with _state_lock:
        bucket = _entries_by_profile.get(key)
        items = list(bucket) if bucket is not None else []
    if min_rank:
        items = [e for e in items if _LEVEL_RANK.get(e["level"], 0) >= min_rank]
    return items[-bounded:]


def clear_log_entries(*, profile_key: str | None = None) -> None:
    """Clear buffered log entries for the active profile only."""
    key = _resolve_key(profile_key)
    with _state_lock:
        bucket = _entries_by_profile.get(key)
        if bucket is not None:
            bucket.clear()


def reset_all_state() -> None:
    """Clear all profile-isolated log buffers and configs (intended for tests)."""
    with _state_lock:
        _entries_by_profile.clear()
        _config_by_profile.clear()
