import {
  Button,
  CopyButton,
  LogView,
  SegmentedControl,
  Separator,
  Switch,
  haptic,
  host,
} from '@hermes/plugin-sdk'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'
import {
  LOG_FILTER_OPTIONS,
  LOG_LEVEL_OPTIONS,
  MAX_RESULTS_OPTIONS,
  PLUGIN_ID,
  SORT_OPTIONS,
} from '../config.js'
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
