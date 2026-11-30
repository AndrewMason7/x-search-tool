export const PLUGIN_ID = 'x-search'
export const PANE_ID = `${PLUGIN_ID}:pane`
export const WORKSPACE_PANE_ID = `plugin-workspace:${PLUGIN_ID}`
export const AGENT_SETTINGS_PATH = '/settings?tab=plugins&agent=x-search'
export const DEV_PORTAL_URL = 'https://developer.x.com/en/portal/dashboard'

export const STORAGE_RECENT_KEY = 'recentQueries'
export const STORAGE_PANE_OPEN_KEY = 'paneOpen'
export const MAX_RECENT_QUERIES = 8
export const MAX_ACCUMULATED_POSTS = 1000

export const ALLOWED_EXTERNAL_HOSTS = new Set([
  'x.com',
  'www.x.com',
  'twitter.com',
  'www.twitter.com',
  'developer.x.com',
])

export const SIDEBAR_TAB_OPTIONS = [
  { id: 'search', label: 'Search' },
  { id: 'counts', label: 'Trends' },
  { id: 'settings', label: 'Settings' },
]

export const SEARCH_SCOPE_OPTIONS = [
  { id: 'recent', label: 'Last 7 Days' },
  { id: 'full_archive', label: 'Full Archive' },
]

export const SORT_OPTIONS = [
  { id: 'recency', label: 'Most Recent' },
  { id: 'relevancy', label: 'Most Relevant' },
]

export const GRANULARITY_OPTIONS = [
  { id: 'day', label: 'Day' },
  { id: 'hour', label: 'Hour' },
  { id: 'minute', label: 'Minute' },
]

export const DATE_PRESET_OPTIONS = [
  { id: 'any', label: 'Any time' },
  { id: '24h', label: 'Last 24h' },
  { id: '7d', label: 'Last 7d' },
  { id: '30d', label: 'Last 30d' },
  { id: 'year', label: 'This Year' },
  { id: 'custom', label: 'Custom' },
]

export const MAX_RESULTS_OPTIONS = [
  { id: '10', label: '10' },
  { id: '25', label: '25' },
  { id: '50', label: '50' },
  { id: '100', label: '100' },
]

export const LOG_LEVEL_OPTIONS = [
  { id: 'DEBUG', label: 'DEBUG' },
  { id: 'INFO', label: 'INFO' },
  { id: 'WARNING', label: 'WARNING' },
  { id: 'ERROR', label: 'ERROR' },
]

export const LOG_FILTER_OPTIONS = [
  { id: 'ALL', label: 'All' },
  { id: 'INFO', label: 'Info+' },
  { id: 'WARNING', label: 'Warn+' },
  { id: 'ERROR', label: 'Error' },
]

export const OPERATOR_CHIPS = [
  { token: '-is:retweet', label: 'No Reposts', hint: 'Exclude reposts (-is:retweet)' },
  { token: '-is:reply', label: 'No Replies', hint: 'Top-level posts only (-is:reply)' },
  { token: 'lang:en', label: 'English', hint: 'English posts only (lang:en)' },
  { token: 'has:media', label: 'Has Media', hint: 'Posts with images/video (has:media)' },
  { token: 'has:links', label: 'Has Links', hint: 'Posts containing links (has:links)' },
]

export const STARTER_QUERIES = [
  'from:NousResearch -is:retweet',
  '"AI agents" lang:en -is:retweet',
  'url:github.com "mcp" -is:retweet',
]

export const SEARCH_HINTS = [
  'from:OpenAI -is:retweet',
  'lang:en has:media "AI agents"',
  'Paste any x.com/user/status/... link to inspect a post',
]

export const ENDPOINT_LABELS = {
  search: 'Recent Search',
  search_all: 'Full Archive',
  tweets: 'Post Lookup',
  counts: 'Post Counts',
}

export const POST_URL_RE = /^https?:\/\/(?:www\.)?(?:x|twitter)\.com\/[^/]+\/status(?:es)?\/\d{1,30}/i
export const NUMERIC_ID_RE = /^\d{10,30}$/
