import { Badge, Button, Codicon, CopyButton, Skeleton, Tip } from '@hermes/plugin-sdk'
import { jsx, jsxs } from 'react/jsx-runtime'
import {
  formatCount,
  formatPostForComposer,
  formatPostTimestamp,
} from '../formatters.js'

export function PostSkeletonList() {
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

export function PostCard({ post, onOpenExternal, onSendToComposer }) {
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
