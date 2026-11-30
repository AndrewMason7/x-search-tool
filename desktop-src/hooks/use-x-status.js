import { haptic, host, pluginSettingsHref } from '@hermes/plugin-sdk'
import { useCallback, useEffect, useRef, useState } from 'react'
import { AGENT_SETTINGS_PATH, ALLOWED_EXTERNAL_HOSTS } from '../config.js'

export function useXStatus(ctx, { onDefaultSort } = {}) {
  const [status, setStatus] = useState(null)
  const [statusError, setStatusError] = useState(null)
  const [refreshingLimits, setRefreshingLimits] = useState(false)
  const [restartingGateway, setRestartingGateway] = useState(false)

  const isMountedRef = useRef(true)
  const statusSeqRef = useRef(0)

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
        if (onDefaultSort && res && res.settings && res.settings.default_sort_order) {
          onDefaultSort(res.settings.default_sort_order, { resetSortOverride })
        }
      } catch (err) {
        if (!isMountedRef.current || seq !== statusSeqRef.current) return
        setStatus(null)
        setStatusError(err instanceof Error ? err.message : String(err))
      }
    },
    [ctx, onDefaultSort],
  )

  useEffect(() => {
    void loadStatus()
    return ctx.onEvent('plugin.x-search.settings.changed', () => {
      void loadStatus({ resetSortOverride: true })
    })
  }, [ctx, loadStatus])

  const refreshRateLimits = useCallback(async () => {
    setRefreshingLimits(true)
    try {
      const res = await ctx.rest('/rate-limits')
      if (!isMountedRef.current) return
      if (res && res.ok && res.rate_limits) {
        setStatus((prev) => (prev ? { ...prev, rate_limits: res.rate_limits } : prev))
      }
    } catch (err) {
      host.notifyError(err, 'Failed to refresh X API rate limits')
    } finally {
      if (isMountedRef.current) setRefreshingLimits(false)
    }
  }, [ctx])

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
