"""Hermes tool schemas for X (Twitter) search, lookup, volume counts, and rate limits."""

from __future__ import annotations

from typing import Any

_OPERATOR_GUIDE = (
    "Supports X search operators: from:username, to:username, @username, #hashtag, "
    '"exact phrase", url:domain.com, lang:en, -is:retweet, -is:reply, has:images, '
    "has:media, has:links."
)

SEARCH_RECENT_POSTS: dict[str, Any] = {
    "name": "search_recent_posts",
    "description": (
        "Search recent posts (last 7 days) on X (Twitter) (read-only). "
        "Use this for current discussions, breaking news, sentiment, releases, or "
        "recent posts by or mentioning a user. Returns hydrated author details, "
        "timestamps, engagement metrics, post URLs, and a next_token for pagination. "
        f"{_OPERATOR_GUIDE}"
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": (
                    "X search query string with optional operators "
                    "(e.g. 'from:OpenAI -is:retweet', '\"deep learning\" lang:en')."
                ),
            },
            "max_results": {
                "type": "integer",
                "description": "Number of posts to retrieve per page (10 to 100, default 10).",
                "minimum": 10,
                "maximum": 100,
            },
            "next_token": {
                "type": "string",
                "description": "Optional pagination token from a previous search_recent_posts result.",
            },
            "sort_order": {
                "type": "string",
                "enum": ["recency", "relevancy"],
                "description": "Sort order for matching posts: 'recency' (default) or 'relevancy'.",
            },
            "start_time": {
                "type": "string",
                "description": (
                    "Oldest UTC timestamp in RFC 3339 / ISO 8601 format within the last 7 days "
                    "(e.g. '2026-09-01T00:00:00Z')."
                ),
            },
            "end_time": {
                "type": "string",
                "description": (
                    "Most recent UTC timestamp in RFC 3339 / ISO 8601 format within the last 7 days "
                    "(e.g. '2026-09-07T23:59:59Z')."
                ),
            },
        },
        "required": ["query"],
    },
}

SEARCH_FULL_ARCHIVE_POSTS: dict[str, Any] = {
    "name": "search_full_archive_posts",
    "description": (
        "Search the complete historical archive of posts on X (Twitter) from March 2006 "
        "to present (read-only). Use this when the user needs posts older than 7 days or "
        "bounded by historical UTC timestamps. Requires an X API account tier with "
        f"full-archive search access (Pro or Academic). {_OPERATOR_GUIDE}"
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "X search query string (up to 1024 characters) with boolean/search operators.",
            },
            "start_time": {
                "type": "string",
                "description": (
                    "Oldest UTC timestamp in RFC 3339 / ISO 8601 format "
                    "(e.g. '2020-01-01T00:00:00Z')."
                ),
            },
            "end_time": {
                "type": "string",
                "description": (
                    "Most recent UTC timestamp in RFC 3339 / ISO 8601 format "
                    "(e.g. '2020-12-31T23:59:59Z')."
                ),
            },
            "max_results": {
                "type": "integer",
                "description": "Number of posts to retrieve per page (10 to 500, default 10).",
                "minimum": 10,
                "maximum": 500,
            },
            "next_token": {
                "type": "string",
                "description": "Optional pagination token from a previous full-archive search.",
            },
            "sort_order": {
                "type": "string",
                "enum": ["recency", "relevancy"],
                "description": "Sort order for matching posts: 'recency' (default) or 'relevancy'.",
            },
        },
        "required": ["query"],
    },
}

GET_POST_COUNTS: dict[str, Any] = {
    "name": "get_post_counts",
    "description": (
        "Analyze post volume and time-series trend counts on X without fetching "
        "individual posts (read-only). Use this for buzz, volume spikes, or "
        "historical count trends grouped by day, hour, or minute."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "X search query string to count matching posts.",
            },
            "granularity": {
                "type": "string",
                "enum": ["day", "hour", "minute"],
                "description": "Time bucket grouping: 'day' (default), 'hour', or 'minute'.",
            },
            "start_time": {
                "type": "string",
                "description": "Oldest UTC timestamp in RFC 3339 / ISO 8601 format (e.g. '2026-09-01T00:00:00Z').",
            },
            "end_time": {
                "type": "string",
                "description": "Most recent UTC timestamp in RFC 3339 / ISO 8601 format.",
            },
            "full_archive": {
                "type": "boolean",
                "description": (
                    "Set true for historical counts back to 2006 (requires archive access). "
                    "Default false queries the last 7 days."
                ),
            },
            "next_token": {
                "type": "string",
                "description": "Optional pagination token from a previous get_post_counts result.",
            },
        },
        "required": ["query"],
    },
}

GET_POST: dict[str, Any] = {
    "name": "get_post",
    "description": (
        "Fetch full details, author profile, and engagement metrics for a single X post "
        "by numeric post ID or x.com / twitter.com status URL (read-only)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "post_id_or_url": {
                "type": "string",
                "description": (
                    "Numeric post ID (e.g. '1840000000000000001') or full status URL "
                    "(e.g. 'https://x.com/username/status/1840000000000000001')."
                ),
            },
        },
        "required": ["post_id_or_url"],
    },
}

CHECK_RATE_LIMITS: dict[str, Any] = {
    "name": "check_rate_limits",
    "description": (
        "Inspect remaining X API request quota, reset timestamp, and countdown seconds "
        "for a given endpoint category based on responses observed in the current session "
        "(read-only)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "endpoint": {
                "type": "string",
                "enum": ["search", "search_all", "tweets", "counts"],
                "description": (
                    "Endpoint category to inspect: 'search' (recent search, default), "
                    "'search_all' (full archive), 'tweets' (post lookup), or 'counts' (volume)."
                ),
            },
        },
    },
}

ALL_SCHEMAS: tuple[dict[str, Any], ...] = (
    SEARCH_RECENT_POSTS,
    SEARCH_FULL_ARCHIVE_POSTS,
    GET_POST_COUNTS,
    GET_POST,
    CHECK_RATE_LIMITS,
)
