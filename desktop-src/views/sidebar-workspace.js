import {
  Button,
  CopyButton,
  ErrorState,
  ScrollArea,
  SegmentedControl,
  StatusDot,
  errorPageText,
  useValue,
} from '@hermes/plugin-sdk'
import { useCallback, useRef } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'
import { SIDEBAR_TAB_OPTIONS } from '../config.js'
import { useXSearch } from '../hooks/use-x-search.js'
import { useXStatus } from '../hooks/use-x-status.js'
import { $activeTab } from '../pane-state.js'
import { CredentialsCard } from '../components/credentials-card.js'
import { RateLimitPopover } from '../components/rate-limit-popover.js'
import { SearchTab } from './search-tab.js'
import { SettingsAndLogsTab } from './settings-logs-tab.js'
import { TrendsTab } from './trends-tab.js'

export function XSearchWorkspace({ ctx }) {
  const activeTab = useValue($activeTab)
  const searchRef = useRef(null)

  const handleDefaultSort = useCallback((defaultSort, opts) => {
    if (searchRef.current) searchRef.current.syncDefaultSort(defaultSort, opts)
  }, [])

  const xStatus = useXStatus(ctx, { onDefaultSort: handleDefaultSort })
  const search = useXSearch(ctx, { onQueryComplete: xStatus.loadStatus })
  searchRef.current = search

  const handleTabChange = useCallback(
    (nextTab) => {
      $activeTab.set(nextTab)
      search.resetResults()
    },
    [search.resetResults],
  )

  const activeEndpoint =
    activeTab === 'counts'
      ? 'counts'
      : search.searchScope === 'full_archive'
        ? 'search_all'
        : 'search'

  const showOnboardingOnly = Boolean(
    xStatus.status && !xStatus.status.configured && activeTab !== 'settings',
  )

  return jsxs('div', {
    className: 'flex h-full min-h-0 w-full min-w-0 flex-col gap-2.5 overflow-hidden p-3',
    children: [
      jsxs('header', {
        className: 'flex min-w-0 shrink-0 flex-col gap-2',
        children: [
          jsxs('div', {
            className: 'flex min-w-0 items-center justify-between gap-2',
            children: [
              jsxs('div', {
                className: 'flex min-w-0 items-center gap-2',
                children: [
                  jsx(StatusDot, {
                    tone: xStatus.status && xStatus.status.configured ? 'good' : 'warn',
                  }),
                  jsx('span', {
                    className: 'truncate text-sm font-semibold',
                    children: 'X Search',
                  }),
                ],
              }),
              jsx('div', {
                className: 'flex shrink-0 items-center gap-1',
                children: jsx(RateLimitPopover, {
                  rateLimits: xStatus.status ? xStatus.status.rate_limits : null,
                  activeEndpoint,
                  refreshing: xStatus.refreshingLimits,
                  onRefresh: () => void xStatus.refreshRateLimits(),
                }),
              }),
            ],
          }),
          jsx(SegmentedControl, {
            value: activeTab,
            onChange: handleTabChange,
            options: SIDEBAR_TAB_OPTIONS,
            sizing: 'equal',
          }),
        ],
      }),
      xStatus.statusError
        ? (() => {
            const rawError = String(xStatus.statusError)
            const friendly = errorPageText(rawError)
            const isNotMounted =
              /\b404\b|not mounted|not found|plugin.*disabled/i.test(rawError) &&
              !friendly
            const errorTitle = isNotMounted
              ? 'X Search backend not mounted (404)'
              : 'X Search backend error'
            const errorDescription = isNotMounted
              ? `${rawError}. To mount /api/plugins/x-search/, restart the Hermes gateway from your terminal when it is safe for other active sessions on a shared gateway. If connected to a remote SSH host, install and enable x-search on that host first.`
              : friendly || rawError

            return jsx(ScrollArea, {
              className: 'min-h-0 w-full flex-1',
              children: jsx('div', {
                className: 'min-w-0 w-full pr-2',
                children: jsx(ErrorState, {
                  title: errorTitle,
                  description: errorDescription,
                  children: jsxs('div', {
                    className: 'flex w-full min-w-0 flex-col gap-2',
                    children: [
                      isNotMounted
                        ? jsxs('div', {
                            className:
                              'flex min-w-0 flex-wrap items-center justify-between gap-2 rounded-md border border-(--ui-stroke-secondary) p-3',
                            children: [
                              jsx('code', {
                                className: 'min-w-0 text-xs font-mono',
                                style: { overflowWrap: 'anywhere' },
                                children: 'hermes gateway restart',
                              }),
                              jsx(CopyButton, {
                                text: 'hermes gateway restart',
                                label: 'Copy Command',
                                buttonSize: 'xs',
                              }),
                            ],
                          })
                        : null,
                      jsxs('div', {
                        className: 'flex flex-wrap items-center gap-2',
                        children: [
                          jsx(Button, {
                            size: 'sm',
                            variant: 'outline',
                            onClick: () => void xStatus.loadStatus(),
                            children: 'Retry',
                          }),
                          jsx(Button, {
                            size: 'sm',
                            variant: 'ghost',
                            onClick: xStatus.openPluginsPage,
                            children: 'Open Plugins',
                          }),
                        ],
                      }),
                    ],
                  }),
                }),
              }),
            })
          })()
        : showOnboardingOnly
          ? jsx(ScrollArea, {
              className: 'min-h-0 w-full flex-1',
              children: jsx('div', {
                className: 'min-w-0 w-full pr-2',
                children: jsx(
                  CredentialsCard,
                  {
                    ctx,
                    status: xStatus.status,
                    compact: true,
                    onSaved: () => xStatus.loadStatus(),
                    onOpenExternal: xStatus.openExternal,
                    onOpenGlobalSettings: xStatus.openAgentSettings,
                  },
                  search.scopeKey,
                ),
              }),
            })
          : activeTab === 'settings'
            ? jsx(ScrollArea, {
                className: 'min-h-0 w-full flex-1',
                children: jsx('div', {
                  className: 'min-w-0 w-full pr-2',
                  children: jsx(
                    SettingsAndLogsTab,
                    {
                      ctx,
                      status: xStatus.status,
                      onReloadStatus: () =>
                        xStatus.loadStatus({ resetSortOverride: true }),
                      onOpenExternal: xStatus.openExternal,
                      onOpenGlobalSettings: xStatus.openAgentSettings,
                      onRefreshLimits: () => void xStatus.refreshRateLimits(),
                      refreshingLimits: xStatus.refreshingLimits,
                    },
                    search.scopeKey,
                  ),
                }),
              })
            : activeTab === 'counts'
              ? jsx(TrendsTab, {
                  search,
                  onOpenExternal: xStatus.openExternal,
                  onSendToComposer: xStatus.sendToComposer,
                })
              : jsx(SearchTab, {
                  search,
                  onOpenExternal: xStatus.openExternal,
                  onSendToComposer: xStatus.sendToComposer,
                }),
    ],
  })
}
