import { Button, EmptyState, ScrollArea } from '@hermes/plugin-sdk'
import { jsx, jsxs } from 'react/jsx-runtime'
import { STARTER_QUERIES } from '../config.js'
import { CountsView } from './counts-view.js'
import { PostCard, PostSkeletonList } from './post-card.js'

export function ResultsArea({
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
