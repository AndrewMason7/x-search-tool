import { Codicon, StatusDot, Tip, haptic, useValue } from '@hermes/plugin-sdk'
import { jsx, jsxs } from 'react/jsx-runtime'
import { useXStatus } from '../hooks/use-x-status.js'
import { $paneOpen } from '../pane-state.js'

export function StatusBarChip({ ctx, onToggle, variant = 'statusbar' }) {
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
