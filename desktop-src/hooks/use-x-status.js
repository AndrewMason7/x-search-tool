import {
  gatewayActivationEpoch,
  haptic,
  host,
  pluginSettingsHref,
  useQuery,
  useQueryClient,
  useValue,
} from '@hermes/plugin-sdk'
import { useCallback, useEffect, useRef, useState } from 'react'
import { ALLOWED_EXTERNAL_HOSTS, PLUGIN_ID } from '../config.js'

export function useXStatus(ctx, { onDefaultSort } = {}) {
  const queryClient = useQueryClient()
  const profile = useValue(host.state.profile)
  const connectionId = useValue(host.state.connectionId)
  const statusQueryKey = [PLUGIN_ID, 'status', connectionId ?? null, profile ?? null]

  const [refreshingLimits, setRefreshingLimits] = useState(false)
  const [restartingGateway, setRestartingGateway] = useState(false)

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

  const restartGateway = useCallback(async () => {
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
    restartingGateway,
    loadStatus,
    refreshRateLimits,
    restartGateway,
    openExternal,
    sendToComposer,
    openAgentSettings,
    openPluginsPage,
  }
}
