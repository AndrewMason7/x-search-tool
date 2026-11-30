import {
  Badge,
  Button,
  Codicon,
  CopyButton,
  EmptyState,
  ErrorState,
  Input,
  KEYBINDS_AREA,
  KbdGroup,
  LogView,
  PALETTE_AREA,
  PANES_AREA,
  Popover,
  PopoverContent,
  PopoverTrigger,
  ROUTES_AREA,
  SIDEBAR_NAV_AREA,
  STATUSBAR_AREAS,
  ScrollArea,
  SearchField,
  SegmentedControl,
  Separator,
  Skeleton,
  StatusDot,
  Switch,
  Tabs,
  TabsList,
  TabsTrigger,
  Tip,
  WorkspacePageHeaderControl,
  compactNumber,
  fmtDateTime,
  haptic,
  host,
  pluginSettingsHref,
  relativeTime,
} from '@hermes/plugin-sdk'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'

const PLUGIN_ID = 'x-search'
const ROUTE_PATH = '/x-search'
const AGENT_SETTINGS_PATH = '/settings?tab=plugins&agent=x-search'
const DEV_PORTAL_URL = 'https://developer.x.com/en/portal/dashboard'
const STORAGE_RECENT_KEY = 'recentQueries'
const MAX_RECENT_QUERIES = 8
const MAX_ACCUMULATED_POSTS = 1000

const ALLOWED_EXTERNAL_HOSTS = new Set([
  'x.com',
  'www.x.com',
  'twitter.com',
  'www.twitter.com',
  'developer.x.com',
])

const SEARCH_SCOPE_OPTIONS = [
  { id: 'recent', label: 'Last 7 Days' },
  { id: 'full_archive', label: 'Full Archive' },
]

const SORT_OPTIONS = [
  { id: 'recency', label: 'Most Recent' },
  { id: 'relevancy', label: 'Most Relevant' },
]

const GRANULARITY_OPTIONS = [
  { id: 'day', label: 'Day' },
  { id: 'hour', label: 'Hour' },
  { id: 'minute', label: 'Minute' },
]

const DATE_PRESET_OPTIONS = [
  { id: 'any', label: 'Any time' },
  { id: '24h', label: 'Last 24h' },
  { id: '7d', label: 'Last 7d' },
  { id: '30d', label: 'Last 30d' },
  { id: 'year', label: 'This Year' },
  { id: 'custom', label: 'Custom' },
]

const MAX_RESULTS_OPTIONS = [
  { id: '10', label: '10' },
  { id: '25', label: '25' },
  { id: '50', label: '50' },
  { id: '100', label: '100' },
]

const LOG_LEVEL_OPTIONS = [
  { id: 'DEBUG', label: 'DEBUG' },
  { id: 'INFO', label: 'INFO' },
  { id: 'WARNING', label: 'WARNING' },
  { id: 'ERROR', label: 'ERROR' },
]

const LOG_FILTER_OPTIONS = [
  { id: 'ALL', label: 'All' },
  { id: 'INFO', label: 'Info+' },
  { id: 'WARNING', label: 'Warn+' },
  { id: 'ERROR', label: 'Error' },
]

const OPERATOR_CHIPS = [
  { token: '-is:retweet', label: 'No Reposts', hint: 'Exclude reposts (-is:retweet)' },
  { token: '-is:reply', label: 'No Replies', hint: 'Top-level posts only (-is:reply)' },
  { token: 'lang:en', label: 'English', hint: 'English posts only (lang:en)' },
  { token: 'has:media', label: 'Has Media', hint: 'Posts with images/video (has:media)' },
  { token: 'has:links', label: 'Has Links', hint: 'Posts containing links (has:links)' },
]

const STARTER_QUERIES = [
  'from:NousResearch -is:retweet',
  '"AI agents" lang:en -is:retweet',
  'url:github.com "mcp" -is:retweet',
]

const SEARCH_HINTS = [
  'from:OpenAI -is:retweet',
  'lang:en has:media "AI agents"',
  'Paste any x.com/user/status/... link to inspect a post',
]

const ENDPOINT_LABELS = {
  search: 'Recent Search',
  search_all: 'Full Archive',
  tweets: 'Post Lookup',
  counts: 'Post Counts',
}

const POST_URL_RE = /^https?:\/\/(?:www\.)?(?:x|twitter)\.com\/[^/]+\/status(?:es)?\/\d{1,30}/i
const NUMERIC_ID_RE = /^\d{10,30}$/

function isDirectPostLookup(value) {
  const trimmed = (value || '').trim()
  return POST_URL_RE.test(trimmed) || NUMERIC_ID_RE.test(trimmed)
}

function resolveDateRange(preset, customStart, customEnd) {
  const now = new Date()
  if (preset === '24h') {
    return {
      startTime: new Date(now.getTime() - 24 * 3600 * 1000).toISOString(),
      endTime: null,
    }
  }
  if (preset === '7d') {
    return {
      startTime: new Date(now.getTime() - 7 * 24 * 3600 * 1000).toISOString(),
      endTime: null,
    }
  }
  if (preset === '30d') {
    return {
      startTime: new Date(now.getTime() - 30 * 24 * 3600 * 1000).toISOString(),
      endTime: null,
    }
  }
  if (preset === 'year') {
    return {
      startTime: `${now.getUTCFullYear()}-01-01T00:00:00Z`,
      endTime: null,
    }
  }
  if (preset === 'custom') {
    return {
      startTime: customStart ? `${customStart}T00:00:00Z` : null,
      endTime: customEnd ? `${customEnd}T23:59:59Z` : null,
    }
  }
  return { startTime: null, endTime: null }
}

function formatCount(n, compact = false) {
  if (typeof n !== 'number' || Number.isNaN(n)) return '0'
  return compact ? compactNumber(n) : n.toLocaleString()
}

function formatPostTimestamp(iso) {
  if (!iso) return 'Unknown date'
  const ms = Date.parse(iso)
  if (!Number.isFinite(ms)) return 'Unknown date'
  return `${relativeTime(ms)} · ${fmtDateTime.format(new Date(ms))}`
}

function formatBucketTimestamp(iso) {
  if (!iso) return 'Unknown'
  const ms = Date.parse(iso)
  if (!Number.isFinite(ms)) return 'Unknown'
  return fmtDateTime.format(new Date(ms))
}

function formatPostForComposer(post, askPrompt = false) {
  const author = post.author ? `@${post.author.username} (${post.author.name})` : 'X User'
  const header = askPrompt
    ? 'Analyze this X post and summarize the key context and claims:\n\n'
    : ''
  const urlLine = post.url ? `\nSource: ${post.url}` : ''
  return `${header}> ${author}: ${post.text}${urlLine}`
}

function formatCountsForComposer(data) {
  const buckets = Array.isArray(data.buckets) ? data.buckets.slice(0, 5) : []
  const lines = buckets.map(
    (b) => `- ${formatBucketTimestamp(b.start)} → ${formatCount(b.tweet_count)} posts`,
  )
  const scopeLabel = data.scope === 'full_archive' ? 'Full Archive' : 'Last 7 Days'
  return [
    `Analyze this X post volume trend (${scopeLabel}, ${data.granularity || 'day'}):`,
    `Query: ${data.query}`,
    `Total matching posts: ${formatCount(data.total_count)}`,
    lines.length > 0 ? `Recent buckets:\n${lines.join('\n')}` : '',
  ]
    .filter(Boolean)
    .join('\n')
}

function toggleQueryToken(currentQuery, token) {
  const parts = currentQuery.trim().split(/\s+/).filter(Boolean)
  if (parts.includes(token)) {
    return parts.filter((p) => p !== token).join(' ')
  }
  return [...parts, token].join(' ')
}

function hasQueryToken(currentQuery, token) {
  return currentQuery.trim().split(/\s+/).includes(token)
}

function countActiveOperators(currentQuery) {
  return OPERATOR_CHIPS.filter((c) => hasQueryToken(currentQuery, c.token)).length
}

function DatePresetChips({ value, onChange }) {
  return jsx('div', {
    className: 'flex min-w-0 flex-wrap items-center gap-1',
    children: DATE_PRESET_OPTIONS.map((opt) =>
      jsx(
        Button,
        {
          size: 'xs',
          variant: value === opt.id ? 'secondary' : 'chip',
          onClick: () => {
            haptic('selection')
            onChange(opt.id)
          },
          children: opt.label,
        },
        opt.id,
      ),
    ),
  })
}

function PostSkeletonList() {
  return jsxs('div', {
    className: 'flex min-w-0 flex-col gap-3 pb-4',
    children: [0, 1, 2].map((idx) =>
      jsxs(
        'div',
        {
          className:
            'flex min-w-0 flex-col gap-2 rounded-md border border-(--ui-stroke-secondary) p-3',
          children: [
            jsxs('div', {
              className: 'flex min-w-0 items-center justify-between gap-2',
              children: [
                jsx(Skeleton, { className: 'h-4 w-36' }),
                jsx(Skeleton, { className: 'h-3 w-24' }),
              ],
            }),
            jsx(Skeleton, { className: 'h-4 w-full' }),
            jsx(Skeleton, { className: 'h-4 w-4/5' }),
          ],
        },
        `skeleton-${idx}`,
      ),
    ),
  })
}

function PostCard({ post, compact, onOpenExternal, onSendToComposer }) {
  const author = post.author
  const metrics = post.metrics
  const authorLabel = author ? `${author.name} (@${author.username})` : 'Anonymous'

  return jsxs('div', {
    className:
      'flex min-w-0 flex-col gap-2 overflow-hidden rounded-md border border-(--ui-stroke-secondary) p-3',
    children: [
      jsxs('div', {
        className: 'flex min-w-0 flex-wrap items-center justify-between gap-1.5',
        children: [
          jsxs('div', {
            className: 'flex min-w-0 flex-1 items-center gap-1.5',
            children: [
              jsx('span', {
                className: 'truncate text-sm font-medium',
                children: authorLabel,
              }),
              author && author.verified
                ? jsx(Badge, { variant: 'muted', children: 'Verified' })
                : null,
            ],
          }),
          jsx('span', {
            className: 'shrink-0 text-xs text-(--ui-text-tertiary)',
            children: formatPostTimestamp(post.created_at),
          }),
        ],
      }),
      jsx('div', {
        className: 'min-w-0 whitespace-pre-wrap break-words text-sm leading-relaxed',
        style: { overflowWrap: 'anywhere' },
        children: post.text,
      }),
      jsxs('div', {
        className:
          'flex min-w-0 flex-wrap items-center justify-between gap-2 pt-1 text-xs text-(--ui-text-tertiary)',
        children: [
          metrics
            ? jsxs('div', {
                className: 'flex min-w-0 flex-wrap items-center gap-2.5',
                children: [
                  jsx('span', {
                    children: `${formatCount(metrics.like_count, compact)} likes`,
                  }),
                  jsx('span', {
                    children: `${formatCount(metrics.retweet_count, compact)} reposts`,
                  }),
                  jsx('span', {
                    children: `${formatCount(metrics.reply_count, compact)} replies`,
                  }),
                  metrics.impression_count != null
                    ? jsx('span', {
                        children: `${formatCount(metrics.impression_count, compact)} views`,
                      })
                    : null,
                ],
              })
            : jsx('span', { children: 'No engagement metrics' }),
          jsxs('div', {
            className: 'flex shrink-0 flex-wrap items-center gap-1',
            children: [
              jsx(Tip, {
                label: 'Insert post into active chat composer',
                children: jsx(Button, {
                  size: compact ? 'icon-xs' : 'xs',
                  variant: 'ghost',
                  onClick: () =>
                    void onSendToComposer(formatPostForComposer(post, false)),
                  children: compact
                    ? jsx(Codicon, { name: 'comment-discussion', size: 13 })
                    : jsxs('span', {
                        className: 'flex items-center gap-1',
                        children: [
                          jsx(Codicon, { name: 'comment-discussion', size: 12 }),
                          'Insert',
                        ],
                      }),
                }),
              }),
              jsx(Tip, {
                label: 'Ask Hermes to analyze this post',
                children: jsx(Button, {
                  size: compact ? 'icon-xs' : 'xs',
                  variant: 'secondary',
                  onClick: () =>
                    void onSendToComposer(formatPostForComposer(post, true)),
                  children: compact
                    ? jsx(Codicon, { name: 'sparkle', size: 13 })
                    : jsxs('span', {
                        className: 'flex items-center gap-1',
                        children: [
                          jsx(Codicon, { name: 'sparkle', size: 12 }),
                          'Ask Hermes',
                        ],
                      }),
                }),
              }),
              post.url
                ? jsx(CopyButton, {
                    text: post.url,
                    label: 'Copy URL',
                    appearance: compact ? 'icon' : 'button',
                    buttonSize: 'xs',
                  })
                : null,
              post.url
                ? jsx(Tip, {
                    label: 'Open on X',
                    children: jsx(Button, {
                      size: compact ? 'icon-xs' : 'xs',
                      variant: 'ghost',
                      onClick: () => void onOpenExternal(post.url),
                      children: compact
                        ? jsx(Codicon, { name: 'link-external', size: 13 })
                        : 'Open',
                    }),
                  })
                : null,
            ],
          }),
        ],
      }),
    ],
  })
}

function CountsView({ data, onSendToComposer }) {
  const buckets = Array.isArray(data.buckets) ? data.buckets : []
  const maxBucket = buckets.reduce(
    (acc, b) => (typeof b.tweet_count === 'number' && b.tweet_count > acc ? b.tweet_count : acc),
    1,
  )

  return jsxs('div', {
    className: 'flex min-w-0 flex-col gap-3 pb-4',
    children: [
      jsxs('div', {
        className:
          'flex min-w-0 flex-wrap items-center justify-between gap-2 rounded-md border border-(--ui-stroke-secondary) p-3',
        children: [
          jsxs('div', {
            className: 'flex min-w-0 flex-1 flex-col gap-0.5',
            children: [
              jsx('span', {
                className: 'truncate text-xs text-(--ui-text-tertiary)',
                children: `Query: ${data.query}`,
              }),
              jsx('span', {
                className: 'text-base font-semibold',
                children: `${formatCount(data.total_count)} matching posts`,
              }),
            ],
          }),
          jsxs('div', {
            className: 'flex shrink-0 flex-wrap items-center gap-1.5',
            children: [
              jsx(Badge, { variant: 'muted', children: data.granularity || 'day' }),
              jsx(Badge, {
                variant: 'outline',
                children:
                  data.scope === 'full_archive' ? 'Full Archive' : 'Last 7 Days',
              }),
              jsx(Button, {
                size: 'xs',
                variant: 'secondary',
                onClick: () =>
                  void onSendToComposer(formatCountsForComposer(data)),
                children: jsxs('span', {
                  className: 'flex items-center gap-1',
                  children: [
                    jsx(Codicon, { name: 'sparkle', size: 12 }),
                    'Ask Hermes',
                  ],
                }),
              }),
            ],
          }),
        ],
      }),
      buckets.length === 0
        ? jsx(EmptyState, {
            title: 'No bucket counts',
            description: 'No time buckets were returned for this window.',
          })
        : jsxs('div', {
            className: 'flex min-w-0 flex-col gap-3',
            children: [
              jsx('div', {
                className:
                  'flex min-w-0 items-end gap-1 overflow-hidden rounded-md border border-(--ui-stroke-secondary) p-3',
                style: { height: '104px' },
                children: buckets.slice(-30).map((b, idx) => {
                  const pct = Math.max(8, Math.round(((b.tweet_count || 0) / maxBucket) * 100))
                  return jsx(
                    Tip,
                    {
                      label: `${formatBucketTimestamp(b.start)}: ${formatCount(b.tweet_count)} posts`,
                      children: jsx('div', {
                        className: 'flex-1 rounded-sm',
                        style: {
                          height: `${pct}%`,
                          minWidth: '4px',
                          opacity: 0.85,
                          backgroundColor: 'var(--ui-accent)',
                        },
                      }),
                    },
                    `bar-${b.start}-${idx}`,
                  )
                }),
              }),
              jsx('div', {
                className: 'flex min-w-0 flex-col gap-1',
                children: buckets.map((b, idx) =>
                  jsxs(
                    'div',
                    {
                      className:
                        'flex min-w-0 items-center justify-between gap-2 rounded border border-(--ui-stroke-secondary) px-3 py-1.5 text-xs',
                      children: [
                        jsx('span', {
                          className: 'min-w-0 truncate text-(--ui-text-secondary)',
                          children: `${formatBucketTimestamp(b.start)} → ${formatBucketTimestamp(b.end)}`,
                        }),
                        jsx('span', {
                          className: 'shrink-0 font-medium',
                          children: formatCount(b.tweet_count),
                        }),
                      ],
                    },
                    `${b.start}-${idx}`,
                  ),
                ),
              }),
            ],
          }),
    ],
  })
}

function RateLimitPopover({ rateLimits, activeEndpoint, refreshing, onRefresh }) {
  const activeEntry = rateLimits && rateLimits[activeEndpoint]
  const hasActive = Boolean(activeEntry && activeEntry.tracked)
  const badgeVariant = !hasActive
    ? 'outline'
    : activeEntry.remaining === 0
      ? 'destructive'
      : activeEntry.limit && activeEntry.remaining / activeEntry.limit <= 0.2
        ? 'warn'
        : 'outline'

  const label = hasActive
    ? `${activeEntry.remaining}/${activeEntry.limit} left`
    : 'Rate limits'

  return jsxs(Popover, {
    children: [
      jsx(PopoverTrigger, {
        asChild: true,
        children: jsx('button', {
          type: 'button',
          className: 'shrink-0 cursor-pointer',
          children: jsx(Badge, { variant: badgeVariant, children: label }),
        }),
      }),
      jsx(PopoverContent, {
        className: 'w-72 p-3',
        children: jsxs('div', {
          className: 'flex flex-col gap-2.5 text-xs',
          children: [
            jsxs('div', {
              className: 'flex items-center justify-between gap-2',
              children: [
                jsx('span', {
                  className: 'font-semibold',
                  children: 'X API Rate Limits',
                }),
                jsx(Button, {
                  size: 'xs',
                  variant: 'outline',
                  loading: refreshing,
                  onClick: onRefresh,
                  children: 'Refresh',
                }),
              ],
            }),
            jsx(Separator, {}),
            ...Object.keys(ENDPOINT_LABELS).map((ep) => {
              const info = rateLimits && rateLimits[ep]
              const resetMs = info && info.reset_at ? Date.parse(info.reset_at) : NaN
              const resetLabel = Number.isFinite(resetMs)
                ? `resets ${relativeTime(resetMs)}`
                : 'untracked'
              return jsxs(
                'div',
                {
                  className: 'flex items-center justify-between gap-2',
                  children: [
                    jsx('span', {
                      className: 'text-(--ui-text-secondary)',
                      children: ENDPOINT_LABELS[ep],
                    }),
                    jsx('span', {
                      className: 'font-medium',
                      children:
                        info && info.tracked
                          ? `${info.remaining}/${info.limit} (${resetLabel})`
                          : 'Untracked',
                    }),
                  ],
                },
                ep,
              )
            }),
          ],
        }),
      }),
    ],
  })
}

function CredentialsCard({
  ctx,
  status,
  compact = false,
  onSaved,
  onOpenExternal,
  onOpenGlobalSettings,
}) {
  const [tokenInput, setTokenInput] = useState('')
  const [showToken, setShowToken] = useState(false)
  const [saving, setSaving] = useState(false)
  const [testing, setTesting] = useState(false)
  const [feedback, setFeedback] = useState(null)

  const handleSave = useCallback(
    async (verify) => {
      const cleaned = tokenInput.trim()
      if (!cleaned) {
        setFeedback({ kind: 'error', message: 'Paste your X Bearer Token first.' })
        return
      }
      setSaving(true)
      setFeedback(null)
      try {
        const res = await ctx.rest('/credentials', {
          method: 'POST',
          body: { bearer_token: cleaned, verify },
        })
        if (!res || res.ok === false) {
          setFeedback({
            kind: 'error',
            message: (res && res.error) || 'Failed to save Bearer Token.',
          })
          return
        }
        setTokenInput('')
        const msg = verify
          ? `Connected & verified (${res.latency_ms}ms) — saved as ${res.masked_token}.`
          : `Saved ${res.masked_token} without verification.`
        setFeedback({ kind: 'success', message: msg })
        host.notify({ kind: 'success', message: msg })
        await onSaved()
      } catch (err) {
        setFeedback({
          kind: 'error',
          message: err instanceof Error ? err.message : String(err),
        })
      } finally {
        setSaving(false)
      }
    },
    [ctx, onSaved, tokenInput],
  )

  const handleTest = useCallback(async () => {
    setTesting(true)
    setFeedback(null)
    try {
      const candidate = tokenInput.trim()
      const res = await ctx.rest('/test-connection', {
        method: 'POST',
        body: candidate ? { bearer_token: candidate } : {},
      })
      if (!res || res.ok === false) {
        setFeedback({
          kind: 'error',
          message: (res && res.error) || 'Connection test failed.',
        })
        return
      }
      setFeedback({
        kind: 'success',
        message: `X API v2 reachable in ${res.latency_ms}ms (${res.masked_token || 'configured'}).`,
      })
    } catch (err) {
      setFeedback({
        kind: 'error',
        message: err instanceof Error ? err.message : String(err),
      })
    } finally {
      setTesting(false)
    }
  }, [ctx, tokenInput])

  const configured = Boolean(status && status.configured)

  return jsxs('div', {
    className:
      'flex min-w-0 flex-col gap-3 rounded-md border border-(--ui-stroke-secondary) p-3',
    children: [
      jsxs('div', {
        className: 'flex min-w-0 flex-wrap items-center justify-between gap-2',
        children: [
          jsxs('div', {
            className: 'flex min-w-0 flex-wrap items-center gap-2',
            children: [
              jsx(StatusDot, { tone: configured ? 'good' : 'warn' }),
              jsx('span', {
                className: 'text-sm font-semibold',
                children: configured
                  ? 'X API Credentials Connected'
                  : 'Connect Your X API Bearer Token',
              }),
              configured && status && status.masked_token
                ? jsx(Badge, { variant: 'muted', children: status.masked_token })
                : null,
            ],
          }),
          jsx(Button, {
            size: 'xs',
            variant: 'ghost',
            onClick: () => void onOpenExternal(DEV_PORTAL_URL),
            children: jsxs('span', {
              className: 'flex items-center gap-1',
              children: [
                jsx(Codicon, { name: 'link-external', size: 12 }),
                'Get Token',
              ],
            }),
          }),
        ],
      }),
      !configured
        ? jsx('div', {
            className: 'text-xs leading-relaxed text-(--ui-text-secondary)',
            children:
              '1. Open developer.x.com and copy your App-Only Bearer Token.  2. Paste it below and click Save & Verify — stored securely in Hermes.',
          })
        : null,
      jsxs('div', {
        className: 'flex min-w-0 items-center gap-2',
        children: [
          jsx('div', {
            className: 'min-w-0 flex-1',
            children: jsx(Input, {
              type: showToken ? 'text' : 'password',
              value: tokenInput,
              onChange: (e) => setTokenInput(e.target.value),
              placeholder: configured
                ? 'Paste a new Bearer Token to rotate...'
                : 'Paste X_BEARER_TOKEN...',
              className: 'w-full',
            }),
          }),
          jsx(Button, {
            size: 'xs',
            variant: 'ghost',
            onClick: () => setShowToken((v) => !v),
            children: showToken ? 'Hide' : 'Show',
          }),
        ],
      }),
      jsxs('div', {
        className: 'flex min-w-0 flex-wrap items-center gap-2',
        children: [
          jsx(Button, {
            size: 'sm',
            loading: saving,
            disabled: testing,
            onClick: () => void handleSave(true),
            children: 'Save & Verify',
          }),
          !compact
            ? jsx(Button, {
                size: 'sm',
                variant: 'outline',
                loading: testing,
                disabled: saving,
                onClick: () => void handleTest(),
                children: 'Test Connection',
              })
            : null,
          !compact
            ? jsx(Button, {
                size: 'sm',
                variant: 'ghost',
                disabled: saving || testing,
                onClick: () => void handleSave(false),
                children: 'Save Without Verifying',
              })
            : null,
          !compact && onOpenGlobalSettings
            ? jsx(Button, {
                size: 'sm',
                variant: 'ghost',
                onClick: onOpenGlobalSettings,
                children: 'Hermes Settings',
              })
            : null,
        ],
      }),
      feedback
        ? jsxs('div', {
            className: 'flex min-w-0 flex-wrap items-center gap-2 text-xs',
            children: [
              jsx(Badge, {
                variant: feedback.kind === 'success' ? 'success' : 'destructive',
                children: feedback.kind === 'success' ? 'OK' : 'Error',
              }),
              jsx('span', {
                className: 'min-w-0 flex-1 break-words text-(--ui-text-secondary)',
                style: { overflowWrap: 'anywhere' },
                children: feedback.message,
              }),
            ],
          })
        : null,
    ],
  })
}

function SettingsAndLogsTab({
  ctx,
  status,
  onReloadStatus,
  onOpenExternal,
  onOpenGlobalSettings,
  onRefreshLimits,
  refreshingLimits,
}) {
  const [defaultSort, setDefaultSort] = useState(
    (status && status.settings && status.settings.default_sort_order) || 'recency',
  )
  const [defaultMax, setDefaultMax] = useState(
    String((status && status.settings && status.settings.default_max_results) || 10),
  )
  const [savingDefaults, setSavingDefaults] = useState(false)

  const [logLevel, setLogLevel] = useState(
    (status && status.settings && status.settings.log_level) || 'INFO',
  )
  const [logRequests, setLogRequests] = useState(
    status && status.settings && typeof status.settings.log_requests === 'boolean'
      ? status.settings.log_requests
      : true,
  )
  const [savingLogging, setSavingLogging] = useState(false)

  const [logFilter, setLogFilter] = useState('ALL')
  const [logEntries, setLogEntries] = useState([])
  const [loadingLogs, setLoadingLogs] = useState(false)

  useEffect(() => {
    if (status && status.settings) {
      if (status.settings.default_sort_order) setDefaultSort(status.settings.default_sort_order)
      if (status.settings.default_max_results) {
        setDefaultMax(String(status.settings.default_max_results))
      }
      if (status.settings.log_level) setLogLevel(status.settings.log_level)
      if (typeof status.settings.log_requests === 'boolean') {
        setLogRequests(status.settings.log_requests)
      }
    }
  }, [status])

  const loadLogs = useCallback(
    async (filterLevel = logFilter) => {
      setLoadingLogs(true)
      try {
        const qs =
          filterLevel && filterLevel !== 'ALL'
            ? `?level=${encodeURIComponent(filterLevel)}&limit=150`
            : '?limit=150'
        const res = await ctx.rest(`/logs${qs}`)
        if (res && res.ok && Array.isArray(res.entries)) {
          setLogEntries(res.entries)
        }
      } catch (err) {
        host.notifyError(err, 'Failed to load activity logs')
      } finally {
        setLoadingLogs(false)
      }
    },
    [ctx, logFilter],
  )

  useEffect(() => {
    void loadLogs(logFilter)
  }, [loadLogs, logFilter])

  const persistPluginSettings = useCallback(async (values) => {
    await host.request('plugins.manage', {
      action: 'settings',
      key: PLUGIN_ID,
      values,
    })
  }, [])

  const handleSaveDefaults = useCallback(async () => {
    setSavingDefaults(true)
    try {
      await persistPluginSettings({
        default_sort_order: defaultSort,
        default_max_results: Number(defaultMax),
      })
      host.notify({ kind: 'success', message: 'Search defaults saved.' })
      await onReloadStatus()
    } catch (err) {
      host.notifyError(err, 'Failed to save search defaults')
    } finally {
      setSavingDefaults(false)
    }
  }, [defaultMax, defaultSort, onReloadStatus, persistPluginSettings])

  const handleUpdateLogging = useCallback(
    async (nextLevel, nextRequests) => {
      setLogLevel(nextLevel)
      setLogRequests(nextRequests)
      setSavingLogging(true)
      try {
        await ctx.rest('/logging', {
          method: 'POST',
          body: { log_level: nextLevel, log_requests: nextRequests },
        })
        try {
          await persistPluginSettings({
            log_level: nextLevel,
            log_requests: nextRequests,
          })
        } catch {
          // Runtime logging already updated even if config persistence is unavailable.
        }
        await loadLogs(logFilter)
      } catch (err) {
        host.notifyError(err, 'Failed to update logging configuration')
      } finally {
        setSavingLogging(false)
      }
    },
    [ctx, loadLogs, logFilter, persistPluginSettings],
  )

  const handleClearLogs = useCallback(async () => {
    haptic('tap')
    try {
      await ctx.rest('/logs/clear', { method: 'POST', body: {} })
      setLogEntries([])
    } catch (err) {
      host.notifyError(err, 'Failed to clear logs')
    }
  }, [ctx])

  const formattedLogs = useMemo(() => {
    if (logEntries.length === 0) {
      return 'No activity logged yet. Run a search or Test Connection to see diagnostics.'
    }
    return logEntries
      .map((e) => `[${e.timestamp}] [${e.level}] ${e.logger}: ${e.message}`)
      .join('\n')
  }, [logEntries])

  return jsxs('div', {
    className: 'flex min-w-0 flex-col gap-4 pb-6',
    children: [
      jsx(CredentialsCard, {
        ctx,
        status,
        onSaved: onReloadStatus,
        onOpenExternal,
        onOpenGlobalSettings,
      }),
      jsxs('div', {
        className:
          'flex min-w-0 flex-col gap-3 rounded-md border border-(--ui-stroke-secondary) p-3',
        children: [
          jsx('span', { className: 'text-sm font-semibold', children: 'Search Defaults' }),
          jsxs('div', {
            className: 'flex min-w-0 flex-wrap items-end justify-between gap-3',
            children: [
              jsxs('div', {
                className: 'flex min-w-0 flex-col gap-1',
                children: [
                  jsx('span', {
                    className: 'text-xs text-(--ui-text-secondary)',
                    children: 'Default sort order',
                  }),
                  jsx(SegmentedControl, {
                    value: defaultSort,
                    onChange: setDefaultSort,
                    options: SORT_OPTIONS,
                    sizing: 'content',
                  }),
                ],
              }),
              jsxs('div', {
                className: 'flex min-w-0 flex-col gap-1',
                children: [
                  jsx('span', {
                    className: 'text-xs text-(--ui-text-secondary)',
                    children: 'Posts per page',
                  }),
                  jsx(SegmentedControl, {
                    value: defaultMax,
                    onChange: setDefaultMax,
                    options: MAX_RESULTS_OPTIONS,
                    sizing: 'content',
                  }),
                ],
              }),
              jsx(Button, {
                size: 'sm',
                variant: 'outline',
                loading: savingDefaults,
                onClick: () => void handleSaveDefaults(),
                children: 'Save Defaults',
              }),
            ],
          }),
        ],
      }),
      jsxs('div', {
        className:
          'flex min-w-0 flex-col gap-3 rounded-md border border-(--ui-stroke-secondary) p-3',
        children: [
          jsxs('div', {
            className: 'flex min-w-0 flex-wrap items-center justify-between gap-2',
            children: [
              jsx('span', {
                className: 'text-sm font-semibold',
                children: 'Logging & Diagnostics',
              }),
              jsxs('div', {
                className: 'flex items-center gap-2',
                children: [
                  jsx('span', {
                    className: 'text-xs text-(--ui-text-secondary)',
                    children: 'Log API requests',
                  }),
                  jsx(Switch, {
                    checked: logRequests,
                    disabled: savingLogging,
                    onCheckedChange: (checked) =>
                      void handleUpdateLogging(logLevel, Boolean(checked)),
                  }),
                ],
              }),
            ],
          }),
          jsxs('div', {
            className: 'flex min-w-0 flex-wrap items-center justify-between gap-2',
            children: [
              jsxs('div', {
                className: 'flex min-w-0 flex-wrap items-center gap-2',
                children: [
                  jsx('span', {
                    className: 'text-xs text-(--ui-text-secondary)',
                    children: 'Log level',
                  }),
                  jsx(SegmentedControl, {
                    value: logLevel,
                    onChange: (nextLvl) => void handleUpdateLogging(nextLvl, logRequests),
                    options: LOG_LEVEL_OPTIONS,
                    sizing: 'content',
                  }),
                ],
              }),
              jsx(Button, {
                size: 'xs',
                variant: 'outline',
                loading: refreshingLimits,
                onClick: onRefreshLimits,
                children: 'Refresh Rate Limits',
              }),
            ],
          }),
          jsx(Separator, {}),
          jsxs('div', {
            className: 'flex min-w-0 flex-wrap items-center justify-between gap-2',
            children: [
              jsx(SegmentedControl, {
                value: logFilter,
                onChange: setLogFilter,
                options: LOG_FILTER_OPTIONS,
                sizing: 'content',
              }),
              jsxs('div', {
                className: 'flex flex-wrap items-center gap-1.5',
                children: [
                  jsx(Button, {
                    size: 'xs',
                    variant: 'ghost',
                    loading: loadingLogs,
                    onClick: () => void loadLogs(logFilter),
                    children: 'Refresh',
                  }),
                  jsx(CopyButton, {
                    text: formattedLogs,
                    label: 'Copy Logs',
                    buttonSize: 'xs',
                  }),
                  jsx(Button, {
                    size: 'xs',
                    variant: 'ghost',
                    onClick: () => void handleClearLogs(),
                    children: 'Clear',
                  }),
                ],
              }),
            ],
          }),
          jsx(LogView, {
            className: 'max-h-56 w-full min-w-0',
            style: { overflowWrap: 'anywhere' },
            children: formattedLogs,
          }),
        ],
      }),
    ],
  })
}

function XSearchWorkspace({ ctx, compact = false, initialTab = 'search' }) {
  const [activeTab, setActiveTab] = useState(initialTab)
  const [status, setStatus] = useState(null)
  const [statusError, setStatusError] = useState(null)
  const [refreshingLimits, setRefreshingLimits] = useState(false)
  const [restartingGateway, setRestartingGateway] = useState(false)

  const [searchScope, setSearchScope] = useState('recent')
  const [query, setQuery] = useState('')
  const [postLookupInput, setPostLookupInput] = useState('')
  const [sortOrder, setSortOrder] = useState('recency')
  const [showFilters, setShowFilters] = useState(false)
  const [datePreset, setDatePreset] = useState('any')
  const [customStart, setCustomStart] = useState('')
  const [customEnd, setCustomEnd] = useState('')

  const [countsScope, setCountsScope] = useState('recent')
  const [granularity, setGranularity] = useState('day')
  const [countsDatePreset, setCountsDatePreset] = useState('any')
  const [countsCustomStart, setCountsCustomStart] = useState('')
  const [countsCustomEnd, setCountsCustomEnd] = useState('')

  const [loading, setLoading] = useState(false)
  const [result, setResult] = useState(null)
  const [resultKind, setResultKind] = useState(null)
  const [errorMsg, setErrorMsg] = useState(null)
  const [recentQueries, setRecentQueries] = useState(() => {
    const saved = ctx.storage.get(STORAGE_RECENT_KEY, [])
    return Array.isArray(saved) ? saved : []
  })

  const inputRef = useRef(null)
  const isMountedRef = useRef(true)
  const searchSeqRef = useRef(0)
  const statusSeqRef = useRef(0)
  const userChangedSortRef = useRef(false)
  const lastSearchRef = useRef(null)

  useEffect(() => {
    isMountedRef.current = true
    return () => {
      isMountedRef.current = false
    }
  }, [])

  const loadStatus = useCallback(
    async ({ resetSortOverride = false } = {}) => {
      const seq = ++statusSeqRef.current
      try {
        const res = await ctx.rest('/status')
        if (!isMountedRef.current || seq !== statusSeqRef.current) return
        setStatus(res)
        setStatusError(null)
        if (resetSortOverride) {
          userChangedSortRef.current = false
        }
        if (
          !userChangedSortRef.current &&
          res &&
          res.settings &&
          res.settings.default_sort_order
        ) {
          setSortOrder(res.settings.default_sort_order)
        }
      } catch (err) {
        if (!isMountedRef.current || seq !== statusSeqRef.current) return
        setStatus(null)
        setStatusError(err instanceof Error ? err.message : String(err))
      }
    },
    [ctx],
  )

  useEffect(() => {
    void loadStatus()
    const off = ctx.onEvent('plugin.x-search.settings.changed', () => {
      void loadStatus({ resetSortOverride: true })
    })
    return off
  }, [ctx, loadStatus])

  const refreshRateLimits = useCallback(async () => {
    setRefreshingLimits(true)
    try {
      const res = await ctx.rest('/rate-limits')
      if (!isMountedRef.current) return
      if (res && res.ok && res.rate_limits) {
        setStatus((prev) =>
          prev ? { ...prev, rate_limits: res.rate_limits } : prev,
        )
      }
    } catch (err) {
      host.notifyError(err, 'Failed to refresh X API rate limits')
    } finally {
      if (isMountedRef.current) setRefreshingLimits(false)
    }
  }, [ctx])

  const handleRestartGateway = useCallback(async () => {
    haptic('tap')
    setRestartingGateway(true)
    try {
      await host.restartGateway()
      if (isMountedRef.current) {
        await loadStatus()
      }
    } catch (err) {
      host.notifyError(err, 'Failed to restart Hermes gateway')
    } finally {
      if (isMountedRef.current) setRestartingGateway(false)
    }
  }, [loadStatus])

  const recordRecentQuery = useCallback(
    (q) => {
      const trimmed = q.trim()
      if (!trimmed) return
      setRecentQueries((prev) => {
        const next = [trimmed, ...prev.filter((item) => item !== trimmed)].slice(
          0,
          MAX_RECENT_QUERIES,
        )
        ctx.storage.set(STORAGE_RECENT_KEY, next)
        return next
      })
    },
    [ctx],
  )

  const clearRecentQueries = useCallback(() => {
    haptic('tap')
    setRecentQueries([])
    ctx.storage.remove(STORAGE_RECENT_KEY)
  }, [ctx])

  const handleOpenExternal = useCallback(async (url) => {
    if (!url) return
    let parsed
    try {
      parsed = new URL(url)
    } catch {
      host.notifyError(new Error('Invalid URL'), 'Cannot open invalid URL')
      return
    }
    if (
      parsed.protocol !== 'https:' ||
      !ALLOWED_EXTERNAL_HOSTS.has(parsed.hostname.toLowerCase())
    ) {
      host.notifyError(
        new Error('Blocked non-X URL'),
        'Only https://x.com, twitter.com, or developer.x.com links can be opened.',
      )
      return
    }
    haptic('tap')
    const ok = await ctx.os.openExternal(parsed.toString())
    if (!ok) {
      host.notifyError(new Error('openExternal returned false'), 'Failed to open URL')
    }
  }, [ctx])

  const handleSendToComposer = useCallback(
    async (text) => {
      haptic('tap')
      try {
        const inserted = await host.composer.insertText(null, text, {
          mode: 'block',
        })
        if (inserted) {
          host.composer.focus(null)
          return
        }
      } catch {
        // Fall through to clipboard fallback when no composer is active.
      }
      await ctx.os.writeClipboard(text)
      host.notify({
        kind: 'info',
        message: 'No active chat composer visible — copied to clipboard.',
        action: {
          label: 'New Chat',
          onClick: () => host.newChat(),
        },
      })
    },
    [ctx],
  )

  const executeQuery = useCallback(
    async ({ kind = 'search', overrideQuery, nextToken = null, append = false } = {}) => {
      const snapshot = append && lastSearchRef.current ? lastSearchRef.current : null
      const activeKind = snapshot ? snapshot.kind : kind
      const rawInput = snapshot
        ? snapshot.query
        : overrideQuery != null
          ? overrideQuery
          : activeKind === 'post'
            ? postLookupInput
            : query
      const activeQuery = rawInput.trim()

      if (!activeQuery) {
        setErrorMsg(
          activeKind === 'post'
            ? 'Paste an X / Twitter status link or numeric post ID.'
            : 'Enter a search query first.',
        )
        return
      }

      const resolvedKind =
        activeKind === 'search' && isDirectPostLookup(activeQuery) ? 'post' : activeKind

      const activeScope = snapshot
        ? snapshot.scope
        : resolvedKind === 'counts'
          ? countsScope
          : searchScope
      const activeSort = snapshot ? snapshot.sortOrder : sortOrder
      const activeGranularity = snapshot ? snapshot.granularity : granularity
      const dates = snapshot
        ? { startTime: snapshot.startTime, endTime: snapshot.endTime }
        : resolvedKind === 'counts'
          ? resolveDateRange(countsDatePreset, countsCustomStart, countsCustomEnd)
          : resolveDateRange(datePreset, customStart, customEnd)

      const seq = ++searchSeqRef.current
      if (!append) {
        lastSearchRef.current = {
          kind: resolvedKind,
          query: activeQuery,
          scope: activeScope,
          sortOrder: activeSort,
          granularity: activeGranularity,
          startTime: dates.startTime,
          endTime: dates.endTime,
        }
        if (resolvedKind === 'search') {
          recordRecentQuery(activeQuery)
        }
      }

      setLoading(true)
      setErrorMsg(null)

      try {
        let data
        if (resolvedKind === 'post') {
          data = await ctx.rest('/post', {
            method: 'POST',
            body: { post_id_or_url: activeQuery },
          })
        } else if (resolvedKind === 'counts') {
          data = await ctx.rest('/counts', {
            method: 'POST',
            body: {
              query: activeQuery,
              granularity: activeGranularity,
              start_time: activeScope === 'full_archive' ? dates.startTime : null,
              end_time: activeScope === 'full_archive' ? dates.endTime : null,
              full_archive: activeScope === 'full_archive',
            },
          })
        } else {
          data = await ctx.rest('/search', {
            method: 'POST',
            body: {
              mode: activeScope,
              query: activeQuery,
              sort_order: activeSort,
              next_token: nextToken,
              start_time: activeScope === 'full_archive' ? dates.startTime : null,
              end_time: activeScope === 'full_archive' ? dates.endTime : null,
            },
          })
        }

        if (!isMountedRef.current || seq !== searchSeqRef.current) return

        if (!data || data.ok === false) {
          const hint = data && data.hint ? ` ${data.hint}` : ''
          setErrorMsg(`${(data && data.error) || 'Request failed.'}${hint}`)
          if (!append) {
            setResult(null)
            setResultKind(null)
          }
          return
        }

        setResultKind(resolvedKind)
        if (append && Array.isArray(data.posts)) {
          setResult((prev) => {
            const prevPosts = prev && Array.isArray(prev.posts) ? prev.posts : []
            const seen = new Set(prevPosts.map((p) => p.id))
            const merged = [...prevPosts]
            for (const p of data.posts) {
              if (!seen.has(p.id)) {
                seen.add(p.id)
                merged.push(p)
              }
              if (merged.length >= MAX_ACCUMULATED_POSTS) break
            }
            return {
              ...data,
              posts: merged,
              result_count: merged.length,
              next_token:
                merged.length >= MAX_ACCUMULATED_POSTS ? null : data.next_token,
            }
          })
        } else {
          setResult(data)
        }
        void loadStatus()
      } catch (err) {
        if (!isMountedRef.current || seq !== searchSeqRef.current) return
        setErrorMsg(err instanceof Error ? err.message : String(err))
      } finally {
        if (isMountedRef.current && seq === searchSeqRef.current) {
          setLoading(false)
        }
      }
    },
    [
      countsCustomEnd,
      countsCustomStart,
      countsDatePreset,
      countsScope,
      ctx,
      customEnd,
      customStart,
      datePreset,
      granularity,
      loadStatus,
      postLookupInput,
      query,
      recordRecentQuery,
      searchScope,
      sortOrder,
    ],
  )

  const handleTabChange = useCallback((nextTab) => {
    searchSeqRef.current += 1
    lastSearchRef.current = null
    setActiveTab(nextTab)
    setLoading(false)
    setResult(null)
    setResultKind(null)
    setErrorMsg(null)
  }, [])

  const openAgentSettings = useCallback(() => {
    haptic('tap')
    host.navigate(AGENT_SETTINGS_PATH || pluginSettingsHref())
  }, [])

  const openPluginsPage = useCallback(() => {
    haptic('tap')
    if (typeof ctx.runAction === 'function') {
      void ctx.runAction('nav.capabilities')
    } else {
      host.navigate('/capabilities')
    }
  }, [ctx])

  const activeEndpoint =
    activeTab === 'post'
      ? 'tweets'
      : activeTab === 'counts'
        ? 'counts'
        : searchScope === 'full_archive'
          ? 'search_all'
          : 'search'

  const activeFilterCount =
    countActiveOperators(query) +
    (searchScope === 'full_archive' ? 1 : 0) +
    (datePreset !== 'any' ? 1 : 0)

  const rateLimitButton = jsx(RateLimitPopover, {
    rateLimits: status ? status.rate_limits : null,
    activeEndpoint,
    refreshing: refreshingLimits,
    onRefresh: () => void refreshRateLimits(),
  })

  const placeholder =
    activeTab === 'search'
      ? 'Search X posts or paste a status link...'
      : 'Search X posts...'

  const renderResultsArea = (kindForEmpty) =>
    jsx(ScrollArea, {
      className: 'min-h-0 w-full flex-1',
      children: jsx('div', {
        className: 'min-w-0 w-full pr-2',
        children:
          loading && !result
            ? jsx(PostSkeletonList, {})
            : !result
              ? jsx(EmptyState, {
                  title:
                    kindForEmpty === 'post'
                      ? 'Inspect Any X Post'
                      : kindForEmpty === 'counts'
                        ? 'Analyze Post Volume Trends'
                        : 'Search X (Twitter)',
                  description:
                    kindForEmpty === 'post'
                      ? 'Paste an x.com or twitter.com status URL or numeric post ID above.'
                      : kindForEmpty === 'counts'
                        ? 'Measure topic volume over time without burning post-fetch quota.'
                        : 'Search recent discussions, historical archives, or paste any post link directly.',
                  children:
                    kindForEmpty === 'search'
                      ? jsxs('div', {
                          className: 'flex flex-col items-center gap-2 pt-1',
                          children: [
                            jsxs('div', {
                              className: 'flex flex-wrap justify-center gap-1.5',
                              children: STARTER_QUERIES.map((starter) =>
                                jsx(
                                  Button,
                                  {
                                    size: 'xs',
                                    variant: 'chip',
                                    onClick: () => {
                                      setQuery(starter)
                                      void executeQuery({
                                        kind: 'search',
                                        overrideQuery: starter,
                                      })
                                    },
                                    children: starter,
                                  },
                                  starter,
                                ),
                              ),
                            }),
                            !compact
                              ? jsxs('div', {
                                  className:
                                    'flex items-center gap-1.5 text-xs text-(--ui-text-tertiary)',
                                  children: [
                                    jsx('span', { children: 'Press' }),
                                    jsx(KbdGroup, { keys: ['Enter'], size: 'sm' }),
                                    jsx('span', { children: 'to search' }),
                                  ],
                                })
                              : null,
                          ],
                        })
                      : null,
                })
              : resultKind === 'counts'
                ? jsx(CountsView, {
                    data: result,
                    onSendToComposer: handleSendToComposer,
                  })
                : resultKind === 'post' && result.post
                  ? jsx(PostCard, {
                      post: result.post,
                      compact,
                      onOpenExternal: handleOpenExternal,
                      onSendToComposer: handleSendToComposer,
                    })
                  : Array.isArray(result.posts) && result.posts.length > 0
                    ? jsxs('div', {
                        className: 'flex min-w-0 flex-col gap-3 pb-4',
                        children: [
                          result.posts.map((post) =>
                            jsx(
                              PostCard,
                              {
                                post,
                                compact,
                                onOpenExternal: handleOpenExternal,
                                onSendToComposer: handleSendToComposer,
                              },
                              post.id,
                            ),
                          ),
                          result.next_token
                            ? jsx('div', {
                                className: 'flex justify-center pt-1',
                                children: jsx(Button, {
                                  variant: 'outline',
                                  loading,
                                  onClick: () =>
                                    void executeQuery({
                                      kind: resultKind || 'search',
                                      nextToken: result.next_token,
                                      append: true,
                                    }),
                                  children: 'Load More',
                                }),
                              })
                            : null,
                        ],
                      })
                    : jsx(EmptyState, {
                        title: 'No posts found',
                        description:
                          'Try broadening your query or removing restrictive filters.',
                      }),
      }),
    })

  const showOnboardingOnly = Boolean(status && !status.configured && activeTab !== 'settings')

  return jsxs('div', {
    className: compact
      ? 'flex h-full min-h-0 w-full min-w-0 flex-col gap-2.5 overflow-hidden p-3'
      : 'mx-auto flex h-full min-h-0 w-full min-w-0 flex-col gap-3 overflow-hidden p-4',
    style: compact ? undefined : { maxWidth: '56rem' },
    children: [
      !compact
        ? jsx(WorkspacePageHeaderControl, {
            id: 'x-search:header',
            children: rateLimitButton,
          })
        : null,
      jsxs('header', {
        className: 'flex min-w-0 shrink-0 flex-wrap items-center justify-between gap-2',
        children: [
          jsxs('div', {
            className: 'flex min-w-0 items-center gap-2',
            children: [
              jsx(StatusDot, {
                tone: status && status.configured ? 'good' : 'warn',
              }),
              jsx('span', {
                className: 'truncate text-base font-semibold',
                children: 'X Search',
              }),
            ],
          }),
          !compact
            ? jsx('div', {
                className: 'max-w-full overflow-x-auto',
                children: jsx(Tabs, {
                  value: activeTab,
                  onValueChange: handleTabChange,
                  children: jsxs(TabsList, {
                    children: [
                      jsx(TabsTrigger, { value: 'search', children: 'Search' }),
                      jsx(TabsTrigger, { value: 'post', children: 'Post Lookup' }),
                      jsx(TabsTrigger, { value: 'counts', children: 'Volume Trends' }),
                      jsx(TabsTrigger, { value: 'settings', children: 'Settings & Logs' }),
                    ],
                  }),
                }),
              })
            : jsxs('div', {
                className: 'flex shrink-0 items-center gap-1',
                children: [
                  rateLimitButton,
                  jsx(Tip, {
                    label: 'Settings & Logs',
                    children: jsx(Button, {
                      size: 'icon-xs',
                      variant: 'ghost',
                      onClick: () => {
                        haptic('tap')
                        setActiveTab('settings')
                        host.navigate(ROUTE_PATH)
                      },
                      children: jsx(Codicon, { name: 'settings-gear', size: 13 }),
                    }),
                  }),
                  jsx(Tip, {
                    label: 'Open full workspace page',
                    children: jsx(Button, {
                      size: 'icon-xs',
                      variant: 'ghost',
                      onClick: () => {
                        haptic('tap')
                        host.navigate(ROUTE_PATH)
                      },
                      children: jsx(Codicon, { name: 'screen-full', size: 13 }),
                    }),
                  }),
                ],
              }),
        ],
      }),
      statusError
        ? jsx(ScrollArea, {
            className: 'min-h-0 w-full flex-1',
            children: jsx('div', {
              className: 'min-w-0 w-full pr-2',
              children: jsx(ErrorState, {
                title: 'X Search backend not mounted (404)',
                description:
                  'Restart the local Hermes gateway so /api/plugins/x-search/ mounts, or if connected to a remote SSH host, install & enable x-search on that remote host too.',
                children: jsxs('div', {
                  className: 'flex flex-wrap items-center gap-2',
                  children: [
                    jsx(Button, {
                      size: 'sm',
                      loading: restartingGateway,
                      onClick: () => void handleRestartGateway(),
                      children: 'Restart Gateway',
                    }),
                    jsx(Button, {
                      size: 'sm',
                      variant: 'outline',
                      disabled: restartingGateway,
                      onClick: () => void loadStatus(),
                      children: 'Retry',
                    }),
                    jsx(Button, {
                      size: 'sm',
                      variant: 'ghost',
                      onClick: openPluginsPage,
                      children: 'Open Plugins',
                    }),
                  ],
                }),
              }),
            }),
          })
        : showOnboardingOnly
        ? jsx(ScrollArea, {
            className: 'min-h-0 w-full flex-1',
            children: jsx('div', {
              className: 'min-w-0 w-full pr-2',
              children: jsx(CredentialsCard, {
                ctx,
                status,
                compact,
                onSaved: () => loadStatus(),
                onOpenExternal: handleOpenExternal,
                onOpenGlobalSettings: openAgentSettings,
              }),
            }),
          })
        : activeTab === 'settings' && !compact
          ? jsx(ScrollArea, {
              className: 'min-h-0 w-full flex-1',
              children: jsx('div', {
                className: 'min-w-0 w-full pr-2',
                children: jsx(SettingsAndLogsTab, {
                  ctx,
                  status,
                  onReloadStatus: () => loadStatus({ resetSortOverride: true }),
                  onOpenExternal: handleOpenExternal,
                  onOpenGlobalSettings: openAgentSettings,
                  onRefreshLimits: () => void refreshRateLimits(),
                  refreshingLimits,
                }),
              }),
            })
          : activeTab === 'post' && !compact
            ? jsxs('div', {
                className: 'flex min-h-0 min-w-0 flex-1 flex-col gap-3 overflow-hidden',
                children: [
                  jsxs('form', {
                    className: 'flex min-w-0 shrink-0 flex-wrap items-center gap-2',
                    onSubmit: (e) => {
                      e.preventDefault()
                      haptic('tap')
                      void executeQuery({ kind: 'post' })
                    },
                    children: [
                      jsx('div', {
                        className: 'min-w-0 flex-1',
                        children: jsx(SearchField, {
                          variant: 'box',
                          value: postLookupInput,
                          onChange: setPostLookupInput,
                          onClear: () => setPostLookupInput(''),
                          placeholder:
                            'Paste post URL (https://x.com/user/status/...) or numeric ID',
                          loading,
                        }),
                      }),
                      jsx(Button, {
                        type: 'submit',
                        loading,
                        children: 'Lookup',
                      }),
                    ],
                  }),
                  errorMsg
                    ? jsx('div', {
                        className: 'shrink-0',
                        children: jsx(ErrorState, {
                          title: 'Lookup error',
                          description: errorMsg,
                          children: jsx(Button, {
                            size: 'xs',
                            variant: 'ghost',
                            onClick: () => setErrorMsg(null),
                            children: 'Dismiss',
                          }),
                        }),
                      })
                    : null,
                  jsx(Separator, { className: 'shrink-0' }),
                  renderResultsArea('post'),
                ],
              })
            : activeTab === 'counts' && !compact
              ? jsxs('div', {
                  className: 'flex min-h-0 min-w-0 flex-1 flex-col gap-3 overflow-hidden',
                  children: [
                    jsxs('form', {
                      className: 'flex min-w-0 shrink-0 flex-col gap-2',
                      onSubmit: (e) => {
                        e.preventDefault()
                        haptic('tap')
                        void executeQuery({ kind: 'counts' })
                      },
                      children: [
                        jsxs('div', {
                          className: 'flex min-w-0 flex-wrap items-center gap-2',
                          children: [
                            jsx('div', {
                              className: 'min-w-0 flex-1',
                              children: jsx(SearchField, {
                                variant: 'box',
                                value: query,
                                onChange: setQuery,
                                onClear: () => setQuery(''),
                                placeholder: 'Topic or query to count matching posts...',
                                loading,
                              }),
                            }),
                            jsx(Button, {
                              type: 'submit',
                              loading,
                              children: 'Analyze',
                            }),
                          ],
                        }),
                        jsxs('div', {
                          className: 'flex min-w-0 flex-wrap items-center gap-2',
                          children: [
                            jsx(SegmentedControl, {
                              value: countsScope,
                              onChange: setCountsScope,
                              options: SEARCH_SCOPE_OPTIONS,
                              sizing: 'content',
                            }),
                            jsx(SegmentedControl, {
                              value: granularity,
                              onChange: setGranularity,
                              options: GRANULARITY_OPTIONS,
                              sizing: 'content',
                            }),
                          ],
                        }),
                        countsScope === 'full_archive'
                          ? jsx(DatePresetChips, {
                              value: countsDatePreset,
                              onChange: setCountsDatePreset,
                            })
                          : null,
                        countsScope === 'full_archive' && countsDatePreset === 'custom'
                          ? jsxs('div', {
                              className: 'flex min-w-0 flex-wrap items-center gap-2',
                              children: [
                                jsx('div', {
                                  className: 'min-w-0 flex-1',
                                  style: { minWidth: '140px' },
                                  children: jsx(Input, {
                                    type: 'date',
                                    value: countsCustomStart,
                                    onChange: (e) => setCountsCustomStart(e.target.value),
                                    className: 'w-full',
                                  }),
                                }),
                                jsx('div', {
                                  className: 'min-w-0 flex-1',
                                  style: { minWidth: '140px' },
                                  children: jsx(Input, {
                                    type: 'date',
                                    value: countsCustomEnd,
                                    onChange: (e) => setCountsCustomEnd(e.target.value),
                                    className: 'w-full',
                                  }),
                                }),
                              ],
                            })
                          : null,
                      ],
                    }),
                    errorMsg
                      ? jsx('div', {
                          className: 'shrink-0',
                          children: jsx(ErrorState, {
                            title: 'Volume query error',
                            description: errorMsg,
                            children: jsx(Button, {
                              size: 'xs',
                              variant: 'ghost',
                              onClick: () => setErrorMsg(null),
                              children: 'Dismiss',
                            }),
                          }),
                        })
                      : null,
                    jsx(Separator, { className: 'shrink-0' }),
                    renderResultsArea('counts'),
                  ],
                })
              : jsxs('div', {
                  className: 'flex min-h-0 min-w-0 flex-1 flex-col gap-2.5 overflow-hidden',
                  children: [
                    jsxs('form', {
                      className: 'flex min-w-0 shrink-0 flex-col gap-2',
                      onSubmit: (e) => {
                        e.preventDefault()
                        haptic('tap')
                        void executeQuery({ kind: 'search' })
                      },
                      children: [
                        jsxs('div', {
                          className: 'flex min-w-0 flex-wrap items-center gap-2',
                          children: [
                            jsx('div', {
                              className: 'min-w-0 flex-1',
                              children: jsx(SearchField, {
                                variant: compact ? 'underline' : 'box',
                                value: query,
                                onChange: setQuery,
                                onClear: () => setQuery(''),
                                placeholder,
                                hints: SEARCH_HINTS,
                                loading,
                                inputRef,
                              }),
                            }),
                            jsx(Button, {
                              type: 'submit',
                              size: compact ? 'sm' : 'default',
                              loading,
                              children: 'Search',
                            }),
                            !compact
                              ? jsx(Button, {
                                  size: 'sm',
                                  variant: showFilters ? 'secondary' : 'outline',
                                  onClick: () => setShowFilters((v) => !v),
                                  children: jsxs('span', {
                                    className: 'flex items-center gap-1.5',
                                    children: [
                                      jsx(Codicon, { name: 'filter', size: 12 }),
                                      'Filters',
                                      activeFilterCount > 0
                                        ? jsx(Badge, {
                                            variant: 'muted',
                                            children: String(activeFilterCount),
                                          })
                                        : null,
                                    ],
                                  }),
                                })
                              : null,
                          ],
                        }),
                        compact
                          ? jsxs('div', {
                              className: 'flex min-w-0 flex-wrap items-center gap-1',
                              children: OPERATOR_CHIPS.slice(0, 3).map((chip) => {
                                const active = hasQueryToken(query, chip.token)
                                return jsx(
                                  Tip,
                                  {
                                    label: chip.hint,
                                    children: jsx(Button, {
                                      size: 'xs',
                                      variant: active ? 'secondary' : 'chip',
                                      onClick: () => {
                                        haptic('selection')
                                        setQuery((prev) =>
                                          toggleQueryToken(prev, chip.token),
                                        )
                                      },
                                      children: chip.label,
                                    }),
                                  },
                                  chip.token,
                                )
                              }),
                            })
                          : showFilters
                            ? jsxs('div', {
                                className:
                                  'flex min-w-0 flex-col gap-2 rounded-md border border-(--ui-stroke-secondary) p-2.5',
                                children: [
                                  jsxs('div', {
                                    className: 'flex min-w-0 flex-wrap items-center gap-2',
                                    children: [
                                      jsx(SegmentedControl, {
                                        value: searchScope,
                                        onChange: setSearchScope,
                                        options: SEARCH_SCOPE_OPTIONS,
                                        sizing: 'content',
                                      }),
                                      jsx(SegmentedControl, {
                                        value: sortOrder,
                                        onChange: (nextSort) => {
                                          userChangedSortRef.current = true
                                          setSortOrder(nextSort)
                                        },
                                        options: SORT_OPTIONS,
                                        sizing: 'content',
                                      }),
                                    ],
                                  }),
                                  jsxs('div', {
                                    className: 'flex min-w-0 flex-wrap items-center gap-1.5',
                                    children: [
                                      ...OPERATOR_CHIPS.map((chip) => {
                                        const active = hasQueryToken(query, chip.token)
                                        return jsx(
                                          Tip,
                                          {
                                            label: chip.hint,
                                            children: jsx(Button, {
                                              size: 'xs',
                                              variant: active ? 'secondary' : 'chip',
                                              onClick: () => {
                                                haptic('selection')
                                                setQuery((prev) =>
                                                  toggleQueryToken(prev, chip.token),
                                                )
                                              },
                                              children: chip.label,
                                            }),
                                          },
                                          chip.token,
                                        )
                                      }),
                                      jsx(Tip, {
                                        label: 'Filter by author (from:username)',
                                        children: jsx(Button, {
                                          size: 'xs',
                                          variant: 'chip',
                                          onClick: () => {
                                            haptic('selection')
                                            setQuery((prev) => {
                                              const trimmed = prev.trimEnd()
                                              return trimmed ? `${trimmed} from:` : 'from:'
                                            })
                                            if (inputRef.current) inputRef.current.focus()
                                          },
                                          children: 'From @user',
                                        }),
                                      }),
                                    ],
                                  }),
                                  searchScope === 'full_archive'
                                    ? jsxs('div', {
                                        className: 'flex min-w-0 flex-col gap-2',
                                        children: [
                                          jsx(DatePresetChips, {
                                            value: datePreset,
                                            onChange: setDatePreset,
                                          }),
                                          datePreset === 'custom'
                                            ? jsxs('div', {
                                                className:
                                                  'flex min-w-0 flex-wrap items-center gap-2',
                                                children: [
                                                  jsx('div', {
                                                    className: 'min-w-0 flex-1',
                                                    style: { minWidth: '140px' },
                                                    children: jsx(Input, {
                                                      type: 'date',
                                                      value: customStart,
                                                      onChange: (e) =>
                                                        setCustomStart(e.target.value),
                                                      className: 'w-full',
                                                    }),
                                                  }),
                                                  jsx('div', {
                                                    className: 'min-w-0 flex-1',
                                                    style: { minWidth: '140px' },
                                                    children: jsx(Input, {
                                                      type: 'date',
                                                      value: customEnd,
                                                      onChange: (e) =>
                                                        setCustomEnd(e.target.value),
                                                      className: 'w-full',
                                                    }),
                                                  }),
                                                ],
                                              })
                                            : null,
                                        ],
                                      })
                                    : null,
                                ],
                              })
                            : null,
                      ],
                    }),
                    !compact && recentQueries.length > 0
                      ? jsxs('div', {
                          className: 'flex min-w-0 shrink-0 flex-wrap items-center gap-1.5',
                          children: [
                            ...recentQueries.map((item) =>
                              jsx(
                                Tip,
                                {
                                  label: item,
                                  children: jsx(Button, {
                                    size: 'xs',
                                    variant: 'chip',
                                    className: 'truncate',
                                    style: { maxWidth: '180px' },
                                    onClick: () => {
                                      setQuery(item)
                                      void executeQuery({
                                        kind: 'search',
                                        overrideQuery: item,
                                      })
                                    },
                                    children: item,
                                  }),
                                },
                                item,
                              ),
                            ),
                            jsx(Button, {
                              size: 'micro',
                              variant: 'text',
                              onClick: clearRecentQueries,
                              children: 'Clear',
                            }),
                          ],
                        })
                      : null,
                    errorMsg
                      ? jsx('div', {
                          className: 'shrink-0',
                          children: jsx(ErrorState, {
                            title: 'Search error',
                            description: errorMsg,
                            children: jsxs('div', {
                              className: 'flex flex-wrap items-center gap-2',
                              children: [
                                jsx(Button, {
                                  size: 'xs',
                                  variant: 'outline',
                                  onClick: () => void executeQuery({ kind: 'search' }),
                                  children: 'Retry',
                                }),
                                jsx(Button, {
                                  size: 'xs',
                                  variant: 'ghost',
                                  onClick: () => setErrorMsg(null),
                                  children: 'Dismiss',
                                }),
                              ],
                            }),
                          }),
                        })
                      : null,
                    jsx(Separator, { className: 'shrink-0' }),
                    renderResultsArea('search'),
                  ],
                }),
    ],
  })
}

function StatusBarChip({ ctx }) {
  const [statusInfo, setStatusInfo] = useState({ configured: null, summary: null })

  useEffect(() => {
    let active = true
    const check = async () => {
      try {
        const res = await ctx.rest('/status')
        if (!active) return
        const configured = Boolean(res && res.configured)
        const recent = res && res.rate_limits && res.rate_limits.search
        const summary =
          recent && recent.tracked ? `${recent.remaining}/${recent.limit} recent` : null
        setStatusInfo({ configured, summary })
      } catch {
        if (active) setStatusInfo({ configured: false, summary: null })
      }
    }
    void check()
    const off = ctx.onEvent('plugin.x-search.settings.changed', () => {
      void check()
    })
    return () => {
      active = false
      off()
    }
  }, [ctx])

  const tipLabel =
    statusInfo.configured === true
      ? `X Search ready${statusInfo.summary ? ` · ${statusInfo.summary}` : ''}`
      : statusInfo.configured === false
        ? 'X Search · Click to add X_BEARER_TOKEN'
        : 'X Search'

  return jsx(Tip, {
    label: tipLabel,
    children: jsxs('button', {
      type: 'button',
      className:
        'flex items-center gap-1.5 px-1.5 text-xs text-(--ui-text-tertiary) hover:text-(--ui-text-secondary)',
      onClick: () => {
        haptic('tap')
        host.navigate(ROUTE_PATH)
      },
      children: [
        jsx(StatusDot, {
          tone:
            statusInfo.configured === true
              ? 'good'
              : statusInfo.configured === false
                ? 'warn'
                : 'muted',
        }),
        jsx('span', { children: 'X' }),
      ],
    }),
  })
}

export default {
  id: PLUGIN_ID,
  name: 'X Search',
  defaultEnabled: false,
  register(ctx) {
    ctx.registerMany([
      {
        id: 'page',
        area: ROUTES_AREA,
        data: { path: ROUTE_PATH },
        render: () => jsx(XSearchWorkspace, { ctx, compact: false }),
      },
      {
        id: 'nav',
        area: SIDEBAR_NAV_AREA,
        data: { path: ROUTE_PATH, label: 'X Search', codicon: 'search' },
      },
      {
        id: 'open',
        area: PALETTE_AREA,
        data: {
          id: 'x-search.open',
          label: 'Open X Search',
          keywords: ['x', 'twitter', 'search', 'posts', 'archive'],
          run: () => host.navigate(ROUTE_PATH),
        },
      },
      {
        id: 'open.settings',
        area: PALETTE_AREA,
        data: {
          id: 'x-search.settings',
          label: 'X Search: Credentials & Logs',
          keywords: ['x', 'twitter', 'token', 'credentials', 'logs', 'settings'],
          run: () => host.navigate(AGENT_SETTINGS_PATH),
        },
      },
      {
        id: 'keybind.open',
        area: KEYBINDS_AREA,
        data: {
          id: 'x-search.open',
          label: 'Open X Search',
          category: 'X Search',
          defaults: ['mod+shift+x'],
          run: () => host.navigate(ROUTE_PATH),
        },
      },
      {
        id: 'pane',
        area: PANES_AREA,
        title: 'X Search',
        data: { placement: 'right', width: '340px' },
        render: () => jsx(XSearchWorkspace, { ctx, compact: true }),
      },
      {
        id: 'chip',
        area: STATUSBAR_AREAS.right,
        order: 125,
        render: () => jsx(StatusBarChip, { ctx }),
      },
    ])
  },
}
