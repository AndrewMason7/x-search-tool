import { Badge, Button, Codicon, EmptyState, Tip } from '@hermes/plugin-sdk'
import { jsx, jsxs } from 'react/jsx-runtime'
import {
  formatBucketTimestamp,
  formatCount,
  formatCountsForComposer,
} from '../formatters.js'

export function CountsView({ data, onSendToComposer }) {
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
