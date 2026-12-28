import {
  Button,
  CopyButton,
  ErrorState,
  ListRow,
  LogView,
  SegmentedControl,
  Separator,
  ToggleRow,
  errorPageText,
  gatewayActivationEpoch,
  haptic,
  host,
  useValue,
} from '@hermes/plugin-sdk'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'
import {
  LOG_FILTER_OPTIONS,
  LOG_LEVEL_OPTIONS,
  MAX_RESULTS_OPTIONS,
  PLUGIN_ID,
  SORT_OPTIONS,
} from '../config.js'
import { useXStatus } from '../hooks/use-x-status.js'
import { buildScopeKey } from '../pane-state.js'
import { CredentialsCard } from '../components/credentials-card.js'

export function SettingsAndLogsTab({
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

export function XSearchSettingsPage({ ctx }) {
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
