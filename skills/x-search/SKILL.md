---
name: x-search
description: Search X posts (recent & 2006+ archive), trends, and quotas.
version: 0.2.0
author: Andrew
license: MIT
metadata:
  hermes:
    tags: [x, twitter, search, social, research]
    related_skills: []
    requires_toolsets: [x_api_search]
required_environment_variables:
  - name: X_BEARER_TOKEN
    prompt: "X (Twitter) API v2 App-Only Bearer Token"
    help: "https://developer.x.com/en/portal/dashboard"
    required_for:
      - search_recent_posts
      - search_full_archive_posts
      - get_post_counts
      - get_post
---

# X (Twitter) Search

## When to Use

Use this skill when the user wants to:
- Search recent X (Twitter) discussions, news, releases, or sentiment from the last 7 days.
- Search historical X posts back to March 2006 within specific UTC date ranges.
- Analyze post volume trends over time (`day`, `hour`, or `minute` buckets).
- Fetch a specific post by numeric status ID or `x.com` / `twitter.com` URL.
- Inspect remaining X API v2 rate-limit quotas and reset countdowns.

## Quick Reference

The `x_api_search` toolset (available as native Hermes plugin tools and via the `x-search` MCP server) provides five read-only tools, plus the `/x-search` slash command in Hermes chat:

| Tool | Purpose | Key Parameters |
| :--- | :--- | :--- |
| `search_recent_posts` | Last 7 days of posts | `query`, `max_results` (10–100), `start_time`, `end_time`, `sort_order` (`recency` \| `relevancy`), `next_token` |
| `search_full_archive_posts` | Historical posts since March 2006 (Pro/Academic tier) | `query` (≤1024 chars), `start_time`, `end_time`, `max_results` (10–500), `sort_order`, `next_token` |
| `get_post_counts` | Aggregated post volume timeseries | `query`, `granularity` (`day` \| `hour` \| `minute`), `start_time`, `end_time`, `full_archive`, `next_token` |
| `get_post` | Single post lookup by ID or URL | `post_id_or_url` |
| `check_rate_limits` | Remaining quota & reset countdown | `endpoint` (`search` \| `search_all` \| `tweets` \| `counts`) |

### Native Hermes Plugin vs. MCP Output

- **Native Hermes plugin:** Tool handlers return structured JSON strings:
  - Search tools return `{scope, result_count, newest_id, oldest_id, next_token, posts}` where `scope` is `"recent"` or `"full_archive"` and each item in `posts` includes `{id, text, url, created_at, author, metrics}`.
  - `get_post_counts` returns `{query, scope, granularity, total_count, next_token, buckets}`.
  - Errors return `{"error": "...", "code": "<error_code>"}` (with optional `reset_seconds`, `reset_at`, or `hint`).
- **MCP server:** Returns formatted Markdown with a `Next Page Token` footer for pagination.
- **Configuration & Slash Command:** Configure `X_BEARER_TOKEN` and defaults via `hermes plugins config x-search`, or invoke `/x-search` in Hermes chat.

### Query Operators & Pagination

Combine operators to maximize signal and reduce noise:
- `from:user`, `to:user`, `@user`, `#hashtag`, `"exact phrase"`
- `lang:en`, `-is:retweet`, `-is:reply`, `has:media`, `has:images`, `has:links`, `url:github.com`
- Use ISO 8601 / RFC 3339 UTC timestamps for `start_time` and `end_time` (e.g., `2025-01-01T00:00:00Z`).
- Pass the returned `next_token` back into `search_recent_posts`, `search_full_archive_posts`, or `get_post_counts` with identical query parameters to fetch subsequent pages.

## Pitfalls

- **Missing credentials (`missing_credentials`):** Tools require `X_BEARER_TOKEN` (or `TWITTER_BEARER_TOKEN`). Run `hermes plugins config x-search` or set it in `.env` before calling tools.
- **Full-archive tier (`auth_error`):** `search_full_archive_posts` and `get_post_counts(..., full_archive=True)` require X API Pro or Academic access; standard/Basic tiers return 403.
- **Rate limits (`rate_limit_exceeded`):** Do not retry blindly on 429; call `check_rate_limits(endpoint=...)` or read `reset_seconds` / `reset_at` from the error payload.
- **Input validation (`validation_error`, `invalid_arguments`):** `max_results` must be 10–100 for recent search (10–500 for full archive), and `query` must be non-empty.
- **Transient upstream errors (`api_error`, `unexpected_error`):** Inspect the error message before retrying; avoid tight retry loops.
- **Noisy results:** Always include `-is:retweet` (and `-is:reply` for top-level posts) unless reposts or replies are explicitly requested.

## Verification

1. Confirm credentials and plugin registration:
   - Run `hermes plugins config x-search` (or verify `X_BEARER_TOKEN` is set).
   - Run `hermes plugins doctor . --ci` when developing locally.
2. Smoke-test rate limits and search:
   - Call `check_rate_limits(endpoint="search")` to confirm the toolset responds.
   - Call `search_recent_posts(query="from:OpenAI -is:retweet", max_results=10)` or run `/x-search` in Hermes chat and verify `posts` and `result_count` are returned.
