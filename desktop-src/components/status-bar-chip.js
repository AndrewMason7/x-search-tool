import { StatusDot, Tip, haptic, useValue } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'
import { $paneOpen } from '../pane-state.js'

export function StatusBarChip({ ctx, onToggle }) {
  const [statusInfo, setStatusInfo] = useState({ configured: null, summary: null })
  const isOpen = useValue($paneOpen)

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

  const actionHint = isOpen ? 'Click to hide sidebar' : 'Click to open sidebar'
  const tipLabel =
    statusInfo.configured === true
      ? `X Search ready${statusInfo.summary ? ` · ${statusInfo.summary}` : ''} · ${actionHint}`
      : statusInfo.configured === false
        ? `X Search · Add X_BEARER_TOKEN · ${actionHint}`
        : `X Search · ${actionHint}`

  return jsx(Tip, {
    label: tipLabel,
    children: jsxs('button', {
      type: 'button',
      className: isOpen
        ? 'flex items-center gap-1.5 rounded px-1.5 text-xs font-medium text-(--ui-text-primary) bg-(--ui-control-hover-background)'
        : 'flex items-center gap-1.5 rounded px-1.5 text-xs text-(--ui-text-tertiary) hover:text-(--ui-text-secondary)',
      onClick: () => {
        haptic('tap')
        onToggle(statusInfo.configured === false ? 'settings' : 'search')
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
