import {
  Badge,
  Button,
  Popover,
  PopoverContent,
  PopoverTrigger,
  Separator,
  relativeTime,
} from '@hermes/plugin-sdk'
import { jsx, jsxs } from 'react/jsx-runtime'
import { ENDPOINT_LABELS } from '../config.js'

export function RateLimitPopover({ rateLimits, activeEndpoint, refreshing, onRefresh }) {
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
