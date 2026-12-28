// Generated from desktop-src/ via `node scripts/build_desktop_plugin.mjs`.
// Edit modules in desktop-src/ and re-run the build script; do not edit by hand.

import {
  Badge,
  Button,
  Codicon,
  CopyButton,
  EmptyState,
  ErrorState,
  Input,
  KEYBINDS_AREA,
  ListRow,
  LogView,
  PALETTE_AREA,
  PANES_AREA,
  Popover,
  PopoverContent,
  PopoverTrigger,
  STATUSBAR_AREAS,
  ScrollArea,
  SearchField,
  SegmentedControl,
  Separator,
  Skeleton,
  StatusDot,
  TITLEBAR_AREAS,
  Tip,
  ToggleRow,
  atom,
  compactNumber,
  errorPageText,
  fmtDateTime,
  gatewayActivationEpoch,
  haptic,
  host,
  isSubmitEnter,
  pluginSettingsHref,
  relativeTime,
  useQuery,
  useQueryClient,
  useValue,
} from '@hermes/plugin-sdk'
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'

// ── config.js ───────────────────────────────────────────
const PLUGIN_ID = 'x-search'
const PANE_ID = `${PLUGIN_ID}:pane`
const WORKSPACE_PANE_ID = `plugin-workspace:${PLUGIN_ID}`
const DEV_PORTAL_URL = 'https://developer.x.com/en/portal/dashboard'

const STORAGE_RECENT_KEY = 'recentQueries'
const STORAGE_PANE_OPEN_KEY = 'paneOpen'
const MAX_RECENT_QUERIES = 8
const MAX_ACCUMULATED_POSTS = 1000

const ALLOWED_EXTERNAL_HOSTS = new Set([
  'x.com',
  'www.x.com',
  'twitter.com',
  'www.twitter.com',
  'developer.x.com',
])

const SIDEBAR_TAB_OPTIONS = [
  { id: 'search', label: 'Search' },
  { id: 'counts', label: 'Trends' },
  { id: 'settings', label: 'Settings' },
]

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

// ── formatters.js ───────────────────────────────────────────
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

// ── pane-state.js ───────────────────────────────────────────
const $activeTab = atom('search')
const $paneOpen = atom(false)

function buildScopeKey(connectionId, profile) {
  const conn =
    typeof connectionId === 'string' && connectionId.trim()
      ? connectionId.trim()
      : 'local'
  const prof =
    typeof profile === 'string' && profile.trim() ? profile.trim() : 'default'
  return `${encodeURIComponent(conn)}::${encodeURIComponent(prof)}`
}

function recentQueriesStorageKey(connectionId, profile) {
  return `${STORAGE_RECENT_KEY}:${buildScopeKey(connectionId, profile)}`
}

function discardLegacyRecentQueries(ctx) {
  if (ctx && ctx.storage && typeof ctx.storage.remove === 'function') {
    ctx.storage.remove(STORAGE_RECENT_KEY)
  }
}

function readScopedRecentQueries(ctx, storageKey) {
  if (!ctx || !ctx.storage || typeof ctx.storage.get !== 'function') {
    return []
  }
  const saved = ctx.storage.get(storageKey, [])
  if (!Array.isArray(saved)) return []
  const cleaned = []
  for (const item of saved) {
    if (typeof item !== 'string') continue
    const trimmed = item.trim()
    if (trimmed && !cleaned.includes(trimmed)) {
      cleaned.push(trimmed)
      if (cleaned.length >= MAX_RECENT_QUERIES) break
    }
  }
  return cleaned
}

let activePaneCloser = null
let disposingPlugin = false

function resetDisposingState() {
  disposingPlugin = false
}

function closeSidebarPane(ctx, { persist = true } = {}) {
  const closer = activePaneCloser
  activePaneCloser = null
  $paneOpen.set(false)
  if (persist && ctx && ctx.storage) {
    ctx.storage.set(STORAGE_PANE_OPEN_KEY, false)
  }
  if (typeof closer === 'function') {
    closer()
  }
}

function disposeSidebarPane(ctx) {
  disposingPlugin = true
  try {
    closeSidebarPane(ctx, { persist: false })
  } finally {
    disposingPlugin = false
  }
}

function openSidebarPane(ctx, renderPane, tab = 'search') {
  $activeTab.set(tab)
  if (typeof host.openWorkspace === 'function') {
    if (activePaneCloser) {
      $paneOpen.set(true)
      if (typeof host.revealPane === 'function') {
        host.revealPane(WORKSPACE_PANE_ID)
      }
      return
    }
    const close = host.openWorkspace(PLUGIN_ID, {
      title: 'X Search',
      surface: 'tool-panel',
      tabLead: () => jsx(Codicon, { name: 'search', size: '0.8125rem' }),
      minWidth: '22rem',
      render: renderPane,
      onClose: () => {
        activePaneCloser = null
        $paneOpen.set(false)
        if (!disposingPlugin && ctx && ctx.storage) {
          ctx.storage.set(STORAGE_PANE_OPEN_KEY, false)
        }
      },
    })
    activePaneCloser = close
    $paneOpen.set(true)
    if (ctx && ctx.storage) {
      ctx.storage.set(STORAGE_PANE_OPEN_KEY, true)
    }
    return
  }
  if (typeof host.undismissPane === 'function') {
    host.undismissPane(PANE_ID)
  }
  if (typeof host.revealPane === 'function') {
    host.revealPane(PANE_ID)
  } else if (ctx && typeof ctx.runAction === 'function') {
    void ctx.runAction('view.toggleRightSidebar')
  }
}

function syncLegacyPaneVisibility() {
  if (
    typeof host.openWorkspace === 'function' ||
    typeof host.paneVisibility !== 'function'
  ) {
    return () => {}
  }
  const $visible = host.paneVisibility(PANE_ID)
  $paneOpen.set(Boolean($visible.get()))
  return $visible.listen((visible) => {
    $paneOpen.set(Boolean(visible))
  })
}

function toggleSidebarPane(ctx, renderPane, tab = 'search') {
  if (typeof host.openWorkspace === 'function') {
    if ($paneOpen.get() && typeof activePaneCloser === 'function') {
      closeSidebarPane(ctx, { persist: true })
      return
    }
    openSidebarPane(ctx, renderPane, tab)
    return
  }
  if ($paneOpen.get()) {
    if (typeof host.dismissPane === 'function') {
      host.dismissPane(PANE_ID)
    } else if (ctx && typeof ctx.runAction === 'function') {
      void ctx.runAction('view.toggleRightSidebar')
    }
    return
  }
  openSidebarPane(ctx, renderPane, tab)
}

// ── hooks/use-x-status.js ───────────────────────────────────────────
function useXStatus(ctx, { onDefaultSort } = {}) {
  const queryClient = useQueryClient()
  const profile = useValue(host.state.profile)
  const connectionId = useValue(host.state.connectionId)
  const statusQueryKey = [PLUGIN_ID, 'status', connectionId ?? null, profile ?? null]

  const [refreshingLimits, setRefreshingLimits] = useState(false)

  const isMountedRef = useRef(true)
  const resetSortOnNextRef = useRef(false)
  const onDefaultSortRef = useRef(onDefaultSort)
  onDefaultSortRef.current = onDefaultSort

  useEffect(() => {
    isMountedRef.current = true
    return () => {
      isMountedRef.current = false
    }
  }, [])

  const statusQuery = useQuery({
    queryKey: statusQueryKey,
    queryFn: async () => {
      const epoch = gatewayActivationEpoch()
      const res = await ctx.rest('/status')
      if (epoch !== gatewayActivationEpoch()) {
        throw new Error('Gateway profile changed during status request')
      }
      return res
    },
    retry: false,
    staleTime: 10_000,
  })

  const status = statusQuery.data ?? null
  const statusError = statusQuery.error
    ? statusQuery.error instanceof Error
      ? statusQuery.error.message
      : String(statusQuery.error)
    : null

  useEffect(() => {
    const defaultSort =
      status && status.settings && status.settings.default_sort_order
    if (defaultSort && onDefaultSortRef.current) {
      const resetSortOverride = resetSortOnNextRef.current
      resetSortOnNextRef.current = false
      onDefaultSortRef.current(defaultSort, { resetSortOverride })
    }
  }, [status])

  const loadStatus = useCallback(
    async ({ resetSortOverride = false } = {}) => {
      if (resetSortOverride) {
        resetSortOnNextRef.current = true
      }
      await queryClient.invalidateQueries({ queryKey: [PLUGIN_ID, 'status'] })
    },
    [queryClient],
  )

  useEffect(() => {
    return ctx.onEvent('plugin.x-search.settings.changed', () => {
      resetSortOnNextRef.current = true
      void queryClient.invalidateQueries({ queryKey: [PLUGIN_ID, 'status'] })
    })
  }, [ctx, queryClient])

  const refreshRateLimits = useCallback(async () => {
    const epoch = gatewayActivationEpoch()
    setRefreshingLimits(true)
    try {
      const res = await ctx.rest('/rate-limits')
      if (!isMountedRef.current || epoch !== gatewayActivationEpoch()) return
      if (res && res.ok && res.rate_limits) {
        queryClient.setQueryData(statusQueryKey, (prev) =>
          prev ? { ...prev, rate_limits: res.rate_limits } : prev,
        )
      }
    } catch (err) {
      host.notifyError(err, 'Failed to refresh X API rate limits')
    } finally {
      if (isMountedRef.current) setRefreshingLimits(false)
    }
  }, [ctx, queryClient, statusQueryKey])

  const openExternal = useCallback(
    async (url) => {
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
    },
    [ctx],
  )

  const sendToComposer = useCallback(
    async (text) => {
      haptic('tap')
      try {
        const inserted = await host.composer.insertText(null, text, { mode: 'block' })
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

  const openAgentSettings = useCallback(() => {
    haptic('tap')
    host.navigate(pluginSettingsHref(PLUGIN_ID))
  }, [])

  const openPluginsPage = useCallback(() => {
    haptic('tap')
    if (typeof ctx.runAction === 'function') {
      void ctx.runAction('nav.capabilities')
    } else {
      host.navigate('/capabilities')
    }
  }, [ctx])

  return {
    status,
    statusError,
    refreshingLimits,
    loadStatus,
    refreshRateLimits,
    openExternal,
    sendToComposer,
    openAgentSettings,
    openPluginsPage,
  }
}

// ── hooks/use-x-search.js ───────────────────────────────────────────
function useXSearch(ctx, { onQueryComplete } = {}) {
  const connectionId = useValue(host.state.connectionId)
  const profile = useValue(host.state.profile)
  const scopeKey = buildScopeKey(connectionId, profile)
  const recentStorageKey = recentQueriesStorageKey(connectionId, profile)

  const [searchScope, setSearchScope] = useState('recent')
  const [query, setQuery] = useState('')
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
  const [renderedScopeKey, setRenderedScopeKey] = useState(scopeKey)
  const [recentQueries, setRecentQueries] = useState(() =>
    readScopedRecentQueries(ctx, recentStorageKey),
  )

  const isMountedRef = useRef(true)
  const searchSeqRef = useRef(0)
  const userChangedSortRef = useRef(false)
  const lastSearchRef = useRef(null)
  const activeScopeRef = useRef(scopeKey)
  const recentStorageKeyRef = useRef(recentStorageKey)
  const lastAppliedScopeRef = useRef(scopeKey)
  activeScopeRef.current = scopeKey
  recentStorageKeyRef.current = recentStorageKey

  useEffect(() => {
    isMountedRef.current = true
    return () => {
      isMountedRef.current = false
    }
  }, [])

  useEffect(() => {
    discardLegacyRecentQueries(ctx)
    if (lastAppliedScopeRef.current === scopeKey) return
    lastAppliedScopeRef.current = scopeKey
    searchSeqRef.current += 1
    lastSearchRef.current = null
    userChangedSortRef.current = false
    setRenderedScopeKey(scopeKey)
    setSearchScope('recent')
    setQuery('')
    setSortOrder('recency')
    setShowFilters(false)
    setDatePreset('any')
    setCustomStart('')
    setCustomEnd('')
    setCountsScope('recent')
    setGranularity('day')
    setCountsDatePreset('any')
    setCountsCustomStart('')
    setCountsCustomEnd('')
    setLoading(false)
    setResult(null)
    setResultKind(null)
    setErrorMsg(null)
    setRecentQueries(readScopedRecentQueries(ctx, recentStorageKey))
  }, [ctx, scopeKey, recentStorageKey])

  const syncDefaultSort = useCallback((defaultSort, { resetSortOverride = false } = {}) => {
    if (resetSortOverride) {
      userChangedSortRef.current = false
    }
    if (!userChangedSortRef.current && defaultSort) {
      setSortOrder(defaultSort)
    }
  }, [])

  const updateSortOrder = useCallback((nextSort) => {
    userChangedSortRef.current = true
    setSortOrder(nextSort)
  }, [])

  const recordRecentQuery = useCallback(
    (q, targetStorageKey = recentStorageKeyRef.current) => {
      const trimmed = q.trim()
      if (!trimmed) return
      if (recentStorageKeyRef.current !== targetStorageKey) return
      const base = readScopedRecentQueries(ctx, targetStorageKey)
      const next = [trimmed, ...base.filter((item) => item !== trimmed)].slice(
        0,
        MAX_RECENT_QUERIES,
      )
      if (ctx && ctx.storage && typeof ctx.storage.set === 'function') {
        ctx.storage.set(targetStorageKey, next)
      }
      setRecentQueries(next)
    },
    [ctx],
  )

  const clearRecentQueries = useCallback(() => {
    haptic('tap')
    setRecentQueries([])
    if (ctx && ctx.storage && typeof ctx.storage.remove === 'function') {
      ctx.storage.remove(recentStorageKeyRef.current)
    }
  }, [ctx])

  const resetResults = useCallback(() => {
    searchSeqRef.current += 1
    lastSearchRef.current = null
    setLoading(false)
    setResult(null)
    setResultKind(null)
    setErrorMsg(null)
  }, [])

  const executeQuery = useCallback(
    async ({ kind = 'search', overrideQuery, nextToken = null, append = false } = {}) => {
      const snapshot = append && lastSearchRef.current ? lastSearchRef.current : null
      const activeKind = snapshot ? snapshot.kind : kind
      const rawInput = snapshot
        ? snapshot.query
        : overrideQuery != null
          ? overrideQuery
          : query
      const activeQuery = rawInput.trim()

      if (!activeQuery) {
        setErrorMsg('Enter a search query or paste an X status URL / ID first.')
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

      const startEpoch = gatewayActivationEpoch()
      const startScope = activeScopeRef.current
      const startStorageKey = recentStorageKeyRef.current
      const seq = ++searchSeqRef.current
      const isStale = () =>
        !isMountedRef.current ||
        seq !== searchSeqRef.current ||
        activeScopeRef.current !== startScope ||
        gatewayActivationEpoch() !== startEpoch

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
          recordRecentQuery(activeQuery, startStorageKey)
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

        if (isStale()) return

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
        if (onQueryComplete) void onQueryComplete()
      } catch (err) {
        if (isStale()) return
        setErrorMsg(err instanceof Error ? err.message : String(err))
      } finally {
        if (!isStale()) {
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
      onQueryComplete,
      query,
      recordRecentQuery,
      searchScope,
      sortOrder,
    ],
  )

  const scopeTransitioning = renderedScopeKey !== scopeKey

  return {
    scopeKey,
    searchScope: scopeTransitioning ? 'recent' : searchScope,
    setSearchScope,
    query: scopeTransitioning ? '' : query,
    setQuery,
    sortOrder: scopeTransitioning ? 'recency' : sortOrder,
    updateSortOrder,
    syncDefaultSort,
    showFilters: scopeTransitioning ? false : showFilters,
    setShowFilters,
    datePreset: scopeTransitioning ? 'any' : datePreset,
    setDatePreset,
    customStart: scopeTransitioning ? '' : customStart,
    setCustomStart,
    customEnd: scopeTransitioning ? '' : customEnd,
    setCustomEnd,
    countsScope: scopeTransitioning ? 'recent' : countsScope,
    setCountsScope,
    granularity: scopeTransitioning ? 'day' : granularity,
    setGranularity,
    countsDatePreset: scopeTransitioning ? 'any' : countsDatePreset,
    setCountsDatePreset,
    countsCustomStart: scopeTransitioning ? '' : countsCustomStart,
    setCountsCustomStart,
    countsCustomEnd: scopeTransitioning ? '' : countsCustomEnd,
    setCountsCustomEnd,
    loading: scopeTransitioning ? false : loading,
    result: scopeTransitioning ? null : result,
    resultKind: scopeTransitioning ? null : resultKind,
    errorMsg: scopeTransitioning ? null : errorMsg,
    setErrorMsg,
    recentQueries: scopeTransitioning
      ? readScopedRecentQueries(ctx, recentStorageKey)
      : recentQueries,
    clearRecentQueries,
    resetResults,
    executeQuery,
  }
}

// ── components/date-preset-chips.js ───────────────────────────────────────────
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

function CustomDateRangeInputs({
  startValue,
  onStartChange,
  endValue,
  onEndChange,
}) {
  return jsxs('div', {
    className: 'flex min-w-0 flex-wrap items-center gap-2',
    children: [
      jsx('div', {
        className: 'min-w-0 flex-1',
        style: { minWidth: '140px' },
        children: jsx(Input, {
          type: 'date',
          value: startValue,
          onChange: (e) => onStartChange(e.target.value),
          className: 'w-full',
        }),
      }),
      jsx('div', {
        className: 'min-w-0 flex-1',
        style: { minWidth: '140px' },
        children: jsx(Input, {
          type: 'date',
          value: endValue,
          onChange: (e) => onEndChange(e.target.value),
          className: 'w-full',
        }),
      }),
    ],
  })
}

// ── components/post-card.js ───────────────────────────────────────────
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

function PostCard({ post, onOpenExternal, onSendToComposer }) {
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
                  jsx('span', { children: `${formatCount(metrics.like_count, true)} likes` }),
                  jsx('span', {
                    children: `${formatCount(metrics.retweet_count, true)} reposts`,
                  }),
                  jsx('span', {
                    children: `${formatCount(metrics.reply_count, true)} replies`,
                  }),
                  metrics.impression_count != null
                    ? jsx('span', {
                        children: `${formatCount(metrics.impression_count, true)} views`,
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
                  size: 'icon-xs',
                  variant: 'ghost',
                  'aria-label': 'Insert post into active chat composer',
                  onClick: () => void onSendToComposer(formatPostForComposer(post, false)),
                  children: jsx(Codicon, { name: 'comment-discussion', size: 13 }),
                }),
              }),
              jsx(Tip, {
                label: 'Ask Hermes to analyze this post',
                children: jsx(Button, {
                  size: 'icon-xs',
                  variant: 'secondary',
                  'aria-label': 'Ask Hermes to analyze this post',
                  onClick: () => void onSendToComposer(formatPostForComposer(post, true)),
                  children: jsx(Codicon, { name: 'sparkle', size: 13 }),
                }),
              }),
              post.url
                ? jsx(CopyButton, {
                    text: post.url,
                    label: 'Copy URL',
                    appearance: 'icon',
                    buttonSize: 'icon-xs',
                  })
                : null,
              post.url
                ? jsx(Tip, {
                    label: 'Open on X',
                    children: jsx(Button, {
                      size: 'icon-xs',
                      variant: 'ghost',
                      'aria-label': 'Open post on X',
                      onClick: () => void onOpenExternal(post.url),
                      children: jsx(Codicon, { name: 'link-external', size: 13 }),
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

// ── components/counts-view.js ───────────────────────────────────────────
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
                children: data.scope === 'full_archive' ? 'Full Archive' : 'Last 7 Days',
              }),
              jsx(Button, {
                size: 'xs',
                variant: 'secondary',
                onClick: () => void onSendToComposer(formatCountsForComposer(data)),
                children: jsxs('span', {
                  className: 'flex items-center gap-1',
                  children: [jsx(Codicon, { name: 'sparkle', size: 12 }), 'Ask Hermes'],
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
                  const pct = Math.max(
                    8,
                    Math.round(((b.tweet_count || 0) / maxBucket) * 100),
                  )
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

// ── components/rate-limit-popover.js ───────────────────────────────────────────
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
                jsx('span', { className: 'font-semibold', children: 'X API Rate Limits' }),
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

// ── components/credentials-card.js ───────────────────────────────────────────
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
              children: [jsx(Codicon, { name: 'link-external', size: 12 }), 'Get Token'],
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

// ── components/results-area.js ───────────────────────────────────────────
function ResultsArea({
  kindForEmpty,
  loading,
  result,
  resultKind,
  onSelectStarter,
  onLoadMore,
  onOpenExternal,
  onSendToComposer,
}) {
  return jsx(ScrollArea, {
    className: 'min-h-0 w-full flex-1',
    children: jsx('div', {
      className: 'min-w-0 w-full pr-2',
      children:
        loading && !result
          ? jsx(PostSkeletonList, {})
          : !result
            ? jsx(EmptyState, {
                title:
                  kindForEmpty === 'counts'
                    ? 'Analyze Post Volume Trends'
                    : 'Search X (Twitter)',
                description:
                  kindForEmpty === 'counts'
                    ? 'Measure topic volume over time without burning post-fetch quota.'
                    : 'Search recent discussions, historical archives, or paste any post link directly.',
                children:
                  kindForEmpty === 'search'
                    ? jsx('div', {
                        className: 'flex flex-col items-center gap-2 pt-1',
                        children: jsxs('div', {
                          className: 'flex flex-wrap justify-center gap-1.5',
                          children: STARTER_QUERIES.map((starter) =>
                            jsx(
                              Button,
                              {
                                size: 'xs',
                                variant: 'chip',
                                onClick: () => onSelectStarter(starter),
                                children: starter,
                              },
                              starter,
                            ),
                          ),
                        }),
                      })
                    : null,
              })
            : resultKind === 'counts'
              ? jsx(CountsView, { data: result, onSendToComposer })
              : resultKind === 'post' && result.post
                ? jsx(PostCard, {
                    post: result.post,
                    onOpenExternal,
                    onSendToComposer,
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
                              onOpenExternal,
                              onSendToComposer,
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
                                onClick: () => onLoadMore(result.next_token),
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
}

// ── components/status-bar-chip.js ───────────────────────────────────────────
function StatusBarChip({ ctx, onToggle, variant = 'statusbar' }) {
  const { status, statusError } = useXStatus(ctx)
  const isOpen = useValue($paneOpen)

  const configured = statusError
    ? false
    : status
      ? Boolean(status.configured)
      : null
  const recent = status && status.rate_limits && status.rate_limits.search
  const summary =
    recent && recent.tracked ? `${recent.remaining}/${recent.limit} recent` : null

  const actionHint = isOpen ? 'Click to hide X Search' : 'Click to open X Search'
  const tipLabel =
    configured === true
      ? `X Search ready${summary ? ` · ${summary}` : ''} · ${actionHint}`
      : configured === false
        ? `X Search · Add X_BEARER_TOKEN · ${actionHint}`
        : `X Search · ${actionHint}`

  const isTitlebar = variant === 'titlebar'
  const buttonClass = isTitlebar
    ? isOpen
      ? 'flex h-7 items-center gap-1.5 rounded-md px-2 text-xs font-medium text-(--ui-text-primary) bg-(--ui-control-hover-background)'
      : 'flex h-7 items-center gap-1.5 rounded-md px-2 text-xs text-(--ui-text-secondary) hover:bg-(--ui-control-hover-background) hover:text-(--ui-text-primary)'
    : isOpen
      ? 'flex items-center gap-1.5 rounded px-1.5 text-xs font-medium text-(--ui-text-primary) bg-(--ui-control-hover-background)'
      : 'flex items-center gap-1.5 rounded px-1.5 text-xs text-(--ui-text-tertiary) hover:text-(--ui-text-secondary)'

  return jsx(Tip, {
    label: tipLabel,
    children: jsxs('button', {
      type: 'button',
      'aria-label': isOpen ? 'Hide X Search' : 'Open X Search',
      'aria-pressed': isOpen,
      className: buttonClass,
      onClick: () => {
        haptic('tap')
        onToggle(configured === false ? 'settings' : 'search')
      },
      children: [
        jsx(StatusDot, {
          tone:
            configured === true
              ? 'good'
              : configured === false
                ? 'warn'
                : 'muted',
        }),
        isTitlebar ? jsx(Codicon, { name: 'search', size: 13 }) : null,
        jsx('span', { children: isTitlebar ? 'X Search' : 'X' }),
      ],
    }),
  })
}

// ── views/search-tab.js ───────────────────────────────────────────
function SearchTab({ search, onOpenExternal, onSendToComposer }) {
  const inputRef = useRef(null)
  const activeFilterCount =
    countActiveOperators(search.query) +
    (search.searchScope === 'full_archive' ? 1 : 0) +
    (search.datePreset !== 'any' ? 1 : 0)

  return jsxs('div', {
    className: 'flex min-h-0 min-w-0 flex-1 flex-col gap-2.5 overflow-hidden',
    children: [
      jsxs('form', {
        className: 'flex min-w-0 shrink-0 flex-col gap-2',
        onSubmit: (e) => {
          e.preventDefault()
          haptic('tap')
          void search.executeQuery({ kind: 'search' })
        },
        children: [
          jsxs('div', {
            className: 'flex min-w-0 items-center gap-1.5',
            children: [
              jsx('div', {
                className: 'min-w-0 flex-1',
                children: jsx(SearchField, {
                  variant: 'box',
                  value: search.query,
                  onChange: search.setQuery,
                  onClear: () => search.setQuery(''),
                  placeholder: 'Search X posts or paste a status link...',
                  hints: SEARCH_HINTS,
                  loading: search.loading,
                  escapeClears: true,
                  onKeyDown: (e) => {
                    if (e.key === 'Enter' && !isSubmitEnter(e)) {
                      e.preventDefault()
                    }
                  },
                  inputRef,
                }),
              }),
              jsx(Button, {
                type: 'submit',
                size: 'sm',
                loading: search.loading,
                children: 'Go',
              }),
              jsx(Button, {
                size: 'sm',
                variant: search.showFilters ? 'secondary' : 'outline',
                'aria-label':
                  activeFilterCount > 0
                    ? `Toggle search filters (${activeFilterCount} active)`
                    : 'Toggle search filters',
                'aria-expanded': search.showFilters,
                onClick: () => search.setShowFilters((v) => !v),
                children: jsxs('span', {
                  className: 'flex items-center gap-1',
                  children: [
                    jsx(Codicon, { name: 'filter', size: 12 }),
                    activeFilterCount > 0
                      ? jsx(Badge, {
                          variant: 'muted',
                          children: String(activeFilterCount),
                        })
                      : null,
                  ],
                }),
              }),
            ],
          }),
          search.showFilters
            ? jsxs('div', {
                className:
                  'flex min-w-0 flex-col gap-2 rounded-md border border-(--ui-stroke-secondary) p-2.5',
                children: [
                  jsxs('div', {
                    className: 'flex min-w-0 flex-wrap items-center gap-2',
                    children: [
                      jsx(SegmentedControl, {
                        value: search.searchScope,
                        onChange: search.setSearchScope,
                        options: SEARCH_SCOPE_OPTIONS,
                        sizing: 'content',
                      }),
                      jsx(SegmentedControl, {
                        value: search.sortOrder,
                        onChange: search.updateSortOrder,
                        options: SORT_OPTIONS,
                        sizing: 'content',
                      }),
                    ],
                  }),
                  jsxs('div', {
                    className: 'flex min-w-0 flex-wrap items-center gap-1.5',
                    children: [
                      ...OPERATOR_CHIPS.map((chip) => {
                        const active = hasQueryToken(search.query, chip.token)
                        return jsx(
                          Tip,
                          {
                            label: chip.hint,
                            children: jsx(Button, {
                              size: 'xs',
                              variant: active ? 'secondary' : 'chip',
                              onClick: () => {
                                haptic('selection')
                                search.setQuery((prev) =>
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
                            search.setQuery((prev) => {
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
                  search.searchScope === 'full_archive'
                    ? jsxs('div', {
                        className: 'flex min-w-0 flex-col gap-2',
                        children: [
                          jsx(DatePresetChips, {
                            value: search.datePreset,
                            onChange: search.setDatePreset,
                          }),
                          search.datePreset === 'custom'
                            ? jsx(CustomDateRangeInputs, {
                                startValue: search.customStart,
                                onStartChange: search.setCustomStart,
                                endValue: search.customEnd,
                                onEndChange: search.setCustomEnd,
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
      search.recentQueries.length > 0
        ? jsxs('div', {
            className: 'flex min-w-0 shrink-0 flex-wrap items-center gap-1',
            children: [
              ...search.recentQueries.slice(0, 4).map((item) =>
                jsx(
                  Tip,
                  {
                    label: item,
                    children: jsx(Button, {
                      size: 'xs',
                      variant: 'chip',
                      className: 'truncate',
                      style: { maxWidth: '140px' },
                      onClick: () => {
                        search.setQuery(item)
                        void search.executeQuery({ kind: 'search', overrideQuery: item })
                      },
                      children: item,
                    }),
                  },
                  item,
                ),
              ),
              jsx(Button, {
                size: 'xs',
                variant: 'ghost',
                onClick: search.clearRecentQueries,
                children: 'Clear',
              }),
            ],
          })
        : null,
      search.errorMsg
        ? jsx('div', {
            className: 'shrink-0',
            children: jsx(ErrorState, {
              title: 'Search error',
              description: search.errorMsg,
              children: jsx(Button, {
                size: 'xs',
                variant: 'ghost',
                onClick: () => search.setErrorMsg(null),
                children: 'Dismiss',
              }),
            }),
          })
        : null,
      jsx(Separator, { className: 'shrink-0' }),
      jsx(ResultsArea, {
        kindForEmpty: 'search',
        loading: search.loading,
        result: search.result,
        resultKind: search.resultKind,
        onSelectStarter: (starter) => {
          search.setQuery(starter)
          void search.executeQuery({ kind: 'search', overrideQuery: starter })
        },
        onLoadMore: (nextToken) =>
          void search.executeQuery({
            kind: search.resultKind || 'search',
            nextToken,
            append: true,
          }),
        onOpenExternal,
        onSendToComposer,
      }),
    ],
  })
}

// ── views/trends-tab.js ───────────────────────────────────────────
function TrendsTab({ search, onOpenExternal, onSendToComposer }) {
  return jsxs('div', {
    className: 'flex min-h-0 min-w-0 flex-1 flex-col gap-2.5 overflow-hidden',
    children: [
      jsxs('form', {
        className: 'flex min-w-0 shrink-0 flex-col gap-2',
        onSubmit: (e) => {
          e.preventDefault()
          haptic('tap')
          void search.executeQuery({ kind: 'counts' })
        },
        children: [
          jsxs('div', {
            className: 'flex min-w-0 flex-wrap items-center gap-2',
            children: [
              jsx('div', {
                className: 'min-w-0 flex-1',
                children: jsx(SearchField, {
                  variant: 'box',
                  value: search.query,
                  onChange: search.setQuery,
                  onClear: () => search.setQuery(''),
                  placeholder: 'Topic or query to count matching posts...',
                  loading: search.loading,
                  escapeClears: true,
                  onKeyDown: (e) => {
                    if (e.key === 'Enter' && !isSubmitEnter(e)) {
                      e.preventDefault()
                    }
                  },
                }),
              }),
              jsx(Button, {
                type: 'submit',
                size: 'sm',
                loading: search.loading,
                children: 'Analyze',
              }),
            ],
          }),
          jsxs('div', {
            className: 'flex min-w-0 flex-wrap items-center gap-2',
            children: [
              jsx(SegmentedControl, {
                value: search.countsScope,
                onChange: search.setCountsScope,
                options: SEARCH_SCOPE_OPTIONS,
                sizing: 'content',
              }),
              jsx(SegmentedControl, {
                value: search.granularity,
                onChange: search.setGranularity,
                options: GRANULARITY_OPTIONS,
                sizing: 'content',
              }),
            ],
          }),
          search.countsScope === 'full_archive'
            ? jsx(DatePresetChips, {
                value: search.countsDatePreset,
                onChange: search.setCountsDatePreset,
              })
            : null,
          search.countsScope === 'full_archive' && search.countsDatePreset === 'custom'
            ? jsx(CustomDateRangeInputs, {
                startValue: search.countsCustomStart,
                onStartChange: search.setCountsCustomStart,
                endValue: search.countsCustomEnd,
                onEndChange: search.setCountsCustomEnd,
              })
            : null,
        ],
      }),
      search.errorMsg
        ? jsx('div', {
            className: 'shrink-0',
            children: jsx(ErrorState, {
              title: 'Counts error',
              description: search.errorMsg,
              children: jsx(Button, {
                size: 'xs',
                variant: 'ghost',
                onClick: () => search.setErrorMsg(null),
                children: 'Dismiss',
              }),
            }),
          })
        : null,
      jsx(Separator, { className: 'shrink-0' }),
      jsx(ResultsArea, {
        kindForEmpty: 'counts',
        loading: search.loading,
        result: search.result,
        resultKind: search.resultKind,
        onSelectStarter: () => {},
        onLoadMore: () => {},
        onOpenExternal,
        onSendToComposer,
      }),
    ],
  })
}

// ── views/settings-logs-tab.js ───────────────────────────────────────────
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
  const isMountedRef = useRef(true)
  const logsSeqRef = useRef(0)

  useEffect(() => {
    isMountedRef.current = true
    return () => { isMountedRef.current = false }
  }, [])

  useEffect(() => {
    const s = status && status.settings
    if (!s) return
    if (s.default_sort_order) setDefaultSort(s.default_sort_order)
    if (s.default_max_results) setDefaultMax(String(s.default_max_results))
    if (s.log_level) setLogLevel(s.log_level)
    if (typeof s.log_requests === 'boolean') setLogRequests(s.log_requests)
  }, [status])

  const loadLogs = useCallback(
    async (filterLevel = logFilter) => {
      const epoch = gatewayActivationEpoch()
      const seq = ++logsSeqRef.current
      const isStale = () =>
        !isMountedRef.current || seq !== logsSeqRef.current || epoch !== gatewayActivationEpoch()
      setLoadingLogs(true)
      try {
        const qs =
          filterLevel && filterLevel !== 'ALL'
            ? `?level=${encodeURIComponent(filterLevel)}&limit=150`
            : '?limit=150'
        const res = await ctx.rest(`/logs${qs}`)
        if (isStale()) return
        if (res && res.ok && Array.isArray(res.entries)) setLogEntries(res.entries)
      } catch (err) {
        if (!isStale()) host.notifyError(err, 'Failed to load activity logs')
      } finally {
        if (!isStale()) setLoadingLogs(false)
      }
    },
    [ctx, logFilter],
  )

  useEffect(() => {
    void loadLogs(logFilter)
  }, [loadLogs, logFilter])

  const persistPluginSettings = useCallback(async (values) => {
    const targetProfile = host.state?.profile?.get?.() ?? null
    const gatewayProfile = host.state?.gatewayProfile?.get?.() ?? null
    const params = { action: 'settings', key: PLUGIN_ID, values }
    if (targetProfile && targetProfile !== gatewayProfile && typeof host.requestProfile === 'function') {
      await host.requestProfile(targetProfile, 'plugins.manage', params)
      return
    }
    await host.request('plugins.manage', params)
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
      const prevLevel = logLevel
      const prevRequests = logRequests
      setLogLevel(nextLevel)
      setLogRequests(nextRequests)
      setSavingLogging(true)
      try {
        await persistPluginSettings({
          log_level: nextLevel,
          log_requests: nextRequests,
        })
        await ctx.rest('/logging', {
          method: 'POST',
          body: { log_level: nextLevel, log_requests: nextRequests },
        })
        await loadLogs(logFilter)
      } catch (err) {
        setLogLevel(prevLevel)
        setLogRequests(prevRequests)
        host.notifyError(err, 'Failed to persist logging configuration')
      } finally {
        setSavingLogging(false)
      }
    },
    [ctx, loadLogs, logFilter, logLevel, logRequests, persistPluginSettings],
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
          'flex min-w-0 flex-col gap-2 rounded-md border border-(--ui-stroke-secondary) p-3',
        children: [
          jsx('span', { className: 'text-sm font-semibold', children: 'Search Defaults' }),
          jsx(ListRow, {
            title: 'Default sort order',
            description: 'Ordering used for new X post searches.',
            action: jsx(SegmentedControl, {
              value: defaultSort,
              onChange: setDefaultSort,
              options: SORT_OPTIONS,
              sizing: 'content',
            }),
          }),
          jsx(ListRow, {
            title: 'Posts per page',
            description: 'Maximum posts fetched per query page.',
            action: jsx(SegmentedControl, {
              value: defaultMax,
              onChange: setDefaultMax,
              options: MAX_RESULTS_OPTIONS,
              sizing: 'content',
            }),
          }),
          jsx('div', {
            className: 'flex justify-end pt-1',
            children: jsx(Button, {
              size: 'sm',
              variant: 'outline',
              loading: savingDefaults,
              onClick: () => void handleSaveDefaults(),
              children: 'Save Defaults',
            }),
          }),
        ],
      }),
      jsxs('div', {
        className:
          'flex min-w-0 flex-col gap-3 rounded-md border border-(--ui-stroke-secondary) p-3',
        children: [
          jsx('span', {
            className: 'text-sm font-semibold',
            children: 'Logging & Diagnostics',
          }),
          jsx(ToggleRow, {
            label: 'Log API requests',
            description: 'Record X API v2 requests and rate-limit headers in diagnostics.',
            checked: logRequests,
            disabled: savingLogging,
            onChange: (checked) =>
              void handleUpdateLogging(logLevel, Boolean(checked)),
          }),
          jsx(ListRow, {
            title: 'Log level',
            action: jsx(SegmentedControl, {
              value: logLevel,
              onChange: (nextLvl) => void handleUpdateLogging(nextLvl, logRequests),
              options: LOG_LEVEL_OPTIONS,
              sizing: 'content',
            }),
          }),
          jsx('div', {
            className: 'flex justify-end',
            children: jsx(Button, {
              size: 'xs',
              variant: 'outline',
              loading: refreshingLimits,
              onClick: onRefreshLimits,
              children: 'Refresh Rate Limits',
            }),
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

function XSearchSettingsPage({ ctx }) {
  const connectionId = useValue(host.state.connectionId)
  const profile = useValue(host.state.profile)
  const scopeKey = buildScopeKey(connectionId, profile)
  const xStatus = useXStatus(ctx)

  if (xStatus.statusError) {
    const friendly = errorPageText(xStatus.statusError)
    return jsx(ErrorState, {
      title: 'Unable to load X Search settings',
      description: friendly || xStatus.statusError,
      children: jsx(Button, {
        size: 'sm',
        variant: 'outline',
        onClick: () => void xStatus.loadStatus(),
        children: 'Retry',
      }),
    })
  }

  return jsx(
    SettingsAndLogsTab,
    {
      ctx,
      status: xStatus.status,
      onReloadStatus: () => xStatus.loadStatus({ resetSortOverride: true }),
      onOpenExternal: xStatus.openExternal,
      onOpenGlobalSettings: null,
      onRefreshLimits: () => void xStatus.refreshRateLimits(),
      refreshingLimits: xStatus.refreshingLimits,
    },
    scopeKey,
  )
}

// ── views/sidebar-workspace.js ───────────────────────────────────────────
function XSearchWorkspace({ ctx }) {
  const activeTab = useValue($activeTab)
  const searchRef = useRef(null)

  const handleDefaultSort = useCallback((defaultSort, opts) => {
    if (searchRef.current) searchRef.current.syncDefaultSort(defaultSort, opts)
  }, [])

  const xStatus = useXStatus(ctx, { onDefaultSort: handleDefaultSort })
  const search = useXSearch(ctx, { onQueryComplete: xStatus.loadStatus })
  searchRef.current = search

  const handleTabChange = useCallback(
    (nextTab) => {
      $activeTab.set(nextTab)
      search.resetResults()
    },
    [search.resetResults],
  )

  const activeEndpoint =
    activeTab === 'counts'
      ? 'counts'
      : search.searchScope === 'full_archive'
        ? 'search_all'
        : 'search'

  const showOnboardingOnly = Boolean(
    xStatus.status && !xStatus.status.configured && activeTab !== 'settings',
  )

  return jsxs('div', {
    className: 'flex h-full min-h-0 w-full min-w-0 flex-col gap-2.5 overflow-hidden p-3',
    children: [
      jsxs('header', {
        className: 'flex min-w-0 shrink-0 flex-col gap-2',
        children: [
          jsxs('div', {
            className: 'flex min-w-0 items-center justify-between gap-2',
            children: [
              jsxs('div', {
                className: 'flex min-w-0 items-center gap-2',
                children: [
                  jsx(StatusDot, {
                    tone: xStatus.status && xStatus.status.configured ? 'good' : 'warn',
                  }),
                  jsx('span', {
                    className: 'truncate text-sm font-semibold',
                    children: 'X Search',
                  }),
                ],
              }),
              jsx('div', {
                className: 'flex shrink-0 items-center gap-1',
                children: jsx(RateLimitPopover, {
                  rateLimits: xStatus.status ? xStatus.status.rate_limits : null,
                  activeEndpoint,
                  refreshing: xStatus.refreshingLimits,
                  onRefresh: () => void xStatus.refreshRateLimits(),
                }),
              }),
            ],
          }),
          jsx(SegmentedControl, {
            value: activeTab,
            onChange: handleTabChange,
            options: SIDEBAR_TAB_OPTIONS,
            sizing: 'equal',
          }),
        ],
      }),
      xStatus.statusError
        ? (() => {
            const rawError = String(xStatus.statusError)
            const friendly = errorPageText(rawError)
            const isNotMounted =
              /\b404\b|not mounted|not found|plugin.*disabled/i.test(rawError) &&
              !friendly
            const errorTitle = isNotMounted
              ? 'X Search backend not mounted (404)'
              : 'X Search backend error'
            const errorDescription = isNotMounted
              ? `${rawError}. To mount /api/plugins/x-search/, restart the Hermes gateway from your terminal when it is safe for other active sessions on a shared gateway. If connected to a remote SSH host, install and enable x-search on that host first.`
              : friendly || rawError

            return jsx(ScrollArea, {
              className: 'min-h-0 w-full flex-1',
              children: jsx('div', {
                className: 'min-w-0 w-full pr-2',
                children: jsx(ErrorState, {
                  title: errorTitle,
                  description: errorDescription,
                  children: jsxs('div', {
                    className: 'flex w-full min-w-0 flex-col gap-2',
                    children: [
                      isNotMounted
                        ? jsxs('div', {
                            className:
                              'flex min-w-0 flex-wrap items-center justify-between gap-2 rounded-md border border-(--ui-stroke-secondary) p-3',
                            children: [
                              jsx('code', {
                                className: 'min-w-0 text-xs font-mono',
                                style: { overflowWrap: 'anywhere' },
                                children: 'hermes gateway restart',
                              }),
                              jsx(CopyButton, {
                                text: 'hermes gateway restart',
                                label: 'Copy Command',
                                buttonSize: 'xs',
                              }),
                            ],
                          })
                        : null,
                      jsxs('div', {
                        className: 'flex flex-wrap items-center gap-2',
                        children: [
                          jsx(Button, {
                            size: 'sm',
                            variant: 'outline',
                            onClick: () => void xStatus.loadStatus(),
                            children: 'Retry',
                          }),
                          jsx(Button, {
                            size: 'sm',
                            variant: 'ghost',
                            onClick: xStatus.openPluginsPage,
                            children: 'Open Plugins',
                          }),
                        ],
                      }),
                    ],
                  }),
                }),
              }),
            })
          })()
        : showOnboardingOnly
          ? jsx(ScrollArea, {
              className: 'min-h-0 w-full flex-1',
              children: jsx('div', {
                className: 'min-w-0 w-full pr-2',
                children: jsx(
                  CredentialsCard,
                  {
                    ctx,
                    status: xStatus.status,
                    compact: true,
                    onSaved: () => xStatus.loadStatus(),
                    onOpenExternal: xStatus.openExternal,
                    onOpenGlobalSettings: xStatus.openAgentSettings,
                  },
                  search.scopeKey,
                ),
              }),
            })
          : activeTab === 'settings'
            ? jsx(ScrollArea, {
                className: 'min-h-0 w-full flex-1',
                children: jsx('div', {
                  className: 'min-w-0 w-full pr-2',
                  children: jsx(
                    SettingsAndLogsTab,
                    {
                      ctx,
                      status: xStatus.status,
                      onReloadStatus: () =>
                        xStatus.loadStatus({ resetSortOverride: true }),
                      onOpenExternal: xStatus.openExternal,
                      onOpenGlobalSettings: xStatus.openAgentSettings,
                      onRefreshLimits: () => void xStatus.refreshRateLimits(),
                      refreshingLimits: xStatus.refreshingLimits,
                    },
                    search.scopeKey,
                  ),
                }),
              })
            : activeTab === 'counts'
              ? jsx(TrendsTab, {
                  search,
                  onOpenExternal: xStatus.openExternal,
                  onSendToComposer: xStatus.sendToComposer,
                })
              : jsx(SearchTab, {
                  search,
                  onOpenExternal: xStatus.openExternal,
                  onSendToComposer: xStatus.sendToComposer,
                }),
    ],
  })
}

// ── plugin.js ───────────────────────────────────────────
export default {
  id: PLUGIN_ID,
  name: 'X Search',
  defaultEnabled: false,
  register(ctx) {
    resetDisposingState()
    discardLegacyRecentQueries(ctx)
    const renderPane = () => jsx(XSearchWorkspace, { ctx })

    const contributions = [
      {
        id: 'open',
        area: PALETTE_AREA,
        data: {
          id: 'x-search.open',
          label: 'Open X Search',
          keywords: ['x', 'twitter', 'search', 'posts', 'archive'],
          run: () => openSidebarPane(ctx, renderPane, 'search'),
        },
      },
      {
        id: 'open.settings',
        area: PALETTE_AREA,
        data: {
          id: 'x-search.settings',
          label: 'X Search: Credentials & Logs',
          keywords: ['x', 'twitter', 'token', 'credentials', 'logs', 'settings'],
          run: () => openSidebarPane(ctx, renderPane, 'settings'),
        },
      },
      {
        id: 'keybind.open',
        area: KEYBINDS_AREA,
        data: {
          id: 'x-search.open',
          label: 'Toggle X Search Sidebar',
          category: 'X Search',
          defaults: ['mod+shift+x'],
          run: () => toggleSidebarPane(ctx, renderPane, 'search'),
        },
      },
      {
        id: 'chip',
        area: STATUSBAR_AREAS.right,
        order: 125,
        render: () =>
          jsx(StatusBarChip, {
            ctx,
            onToggle: (tab) => toggleSidebarPane(ctx, renderPane, tab),
          }),
      },
      {
        id: 'titlebar-chip',
        area: TITLEBAR_AREAS.right,
        order: 125,
        render: () =>
          jsx(StatusBarChip, {
            ctx,
            variant: 'titlebar',
            onToggle: (tab) => toggleSidebarPane(ctx, renderPane, tab),
          }),
      },
    ]

    if (typeof host.openWorkspace !== 'function') {
      contributions.unshift({
        id: 'pane',
        area: PANES_AREA,
        title: 'X Search',
        data: { placement: 'right', width: '360px' },
        render: renderPane,
      })
    }

    ctx.registerMany(contributions)
    ctx.registerSettingsPage?.({
      id: 'settings',
      title: 'X Search',
      icon: 'search',
      render: () => jsx(XSearchSettingsPage, { ctx }),
    })

    const stopPaneSync = syncLegacyPaneVisibility()

    if (typeof ctx.onDispose === 'function') {
      ctx.onDispose(() => {
        stopPaneSync()
        disposeSidebarPane(ctx)
      })
    }

    if (
      typeof host.openWorkspace === 'function' &&
      ctx.storage &&
      ctx.storage.get(STORAGE_PANE_OPEN_KEY, true)
    ) {
      openSidebarPane(ctx, renderPane, 'search')
    }
  },
}
