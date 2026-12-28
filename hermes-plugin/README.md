# X (Twitter) Search — Hermes Agent Plugin

Native [Hermes Agent](https://hermes-agent.nousresearch.com/docs/developer-guide/plugins) plugin for searching recent and historical posts on X (Twitter) back to March 2006, analyzing post volume trends, inspecting engagement metrics, looking up individual posts, and monitoring API rate limits via X API v2.

## Features

- **Recent Search (`search_recent_posts`):** Search posts from the last 7 days with full X query operator support (`from:`, `to:`, `@mention`, `#hashtag`, `url:`, `lang:en`, `-is:retweet`, `-is:reply`, `has:media`, `has:links`).
- **Full-Archive Search (`search_full_archive_posts`):** Search historical posts back to **March 2006** with RFC 3339 UTC bounds (`start_time`, `end_time`) and up to 500 posts per page (requires X API Pro or Academic tier).
- **Post Volume Trends (`get_post_counts`):** Retrieve aggregated time-series counts grouped by `day`, `hour`, or `minute` for recent or full-archive windows.
- **Post Lookup (`get_post`):** Fetch a single post with hydrated author metadata and engagement metrics by numeric status ID or `x.com` / `twitter.com` status URL.
- **Rate-Limit Inspection (`check_rate_limits`):** Inspect tracked per-endpoint quota (`limit`, `remaining`, `reset_at`, `reset_seconds`).
- **Chat Slash Command & CLI:** Run `/x-search <query | status | limits>` directly in Hermes chat or `hermes x-search <status | limits | test | search>` from the terminal.
- **Hermes Desktop Surface:** Adds a toggleable right-sidebar workspace (`⌘⇧X` / `Ctrl+Shift+X`), status bar chip, ⌘K command palette actions, and native Settings page backed by `/api/plugins/x-search/`.
- **Bundled Skill:** Registers the `x-search` skill so the agent knows query operators, pagination, and error handling out of the box.

## Installation & Configuration

```bash
# Install from the Hermes plugin catalog
hermes plugins install x-search

# Enable the plugin
hermes plugins enable x-search

# Configure X_BEARER_TOKEN and optional search/logging defaults
hermes plugins config x-search
```

Obtain an X API v2 App-Only Bearer Token from the [X Developer Portal](https://developer.x.com/en/portal/dashboard). You can also enter and test your token inside **Settings → Plugins → X Search** or the **Settings** tab of the X Search sidebar in Hermes Desktop.

## Provided Tools

All five tools are **read-only** and return structured JSON strings:

| Tool | Purpose | Key Parameters |
| :--- | :--- | :--- |
| `search_recent_posts` | Last 7 days of posts | `query`, `max_results` (10–100), `start_time`, `end_time`, `sort_order`, `next_token` |
| `search_full_archive_posts` | Historical posts since March 2006 (Pro/Academic) | `query`, `start_time`, `end_time`, `max_results` (10–500), `sort_order`, `next_token` |
| `get_post_counts` | Aggregated post volume timeseries | `query`, `granularity` (`day` \| `hour` \| `minute`), `start_time`, `end_time`, `full_archive`, `next_token` |
| `get_post` | Single post lookup by ID or URL | `post_id_or_url` |
| `check_rate_limits` | Remaining quota & reset countdown | `endpoint` (`search` \| `search_all` \| `tweets` \| `counts`) |

## Security & Network Disclosures

- **Outbound Network Access:** All network calls are read-only HTTPS requests sent exclusively to `https://api.x.com` (X API v2). No telemetry, analytics, or third-party endpoints are contacted.
- **Scoped Credentials Only:** `X_BEARER_TOKEN` (and optional `TWITTER_BEARER_TOKEN`) are resolved strictly through Hermes `agent.secret_scope` (with fail-closed behavior if no secret scope is bound). This Hermes plugin tree contains **no** ambient environment-variable credential fallback, **no** standalone MCP launcher, and **no** OAuth server. Credentials saved from Hermes Desktop are written exclusively via `hermes_cli.config.save_env_value_secure`.
- **Configuration Reads:** Non-secret plugin settings (`default_max_results`, `default_sort_order`, `log_level`, `log_requests`) are read via Hermes plugin config APIs (`ctx.get_config` / `hermes_cli.config.load_config_readonly`) scoped to the active profile.
- **Redacted Activity Log:** Plugin diagnostics are kept in a bounded per-profile in-memory ring buffer (200 entries) that redacts Bearer tokens and scoped secrets before storing or returning log lines.

## License

MIT — see [LICENSE](LICENSE).
