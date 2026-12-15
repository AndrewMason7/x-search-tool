import {
  Badge,
  Button,
  Codicon,
  ErrorState,
  SearchField,
  SegmentedControl,
  Separator,
  Tip,
  haptic,
  isSubmitEnter,
} from '@hermes/plugin-sdk'
import { useRef } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'
import {
  OPERATOR_CHIPS,
  SEARCH_HINTS,
  SEARCH_SCOPE_OPTIONS,
  SORT_OPTIONS,
} from '../config.js'
import {
  countActiveOperators,
  hasQueryToken,
  toggleQueryToken,
} from '../formatters.js'
import {
  CustomDateRangeInputs,
  DatePresetChips,
} from '../components/date-preset-chips.js'
import { ResultsArea } from '../components/results-area.js'

export function SearchTab({ search, onOpenExternal, onSendToComposer }) {
  const inputRef = useRef(null)
  const activeFilterCount =
    countActiveOperators(search.query) +
    (search.searchScope === 'full_archive' ? 1 : 0) +
    (search.datePreset !== 'any' ? 1 : 0)

  return jsxs('div', {
    className: 'flex min-h-0 min-w-0 flex-1 flex-col gap-2.5 overflow-hidden',
    children: [
      jsxs('form', {
        className: 'flex min-w-0 shrink-0 flex-col gap-2',
        onSubmit: (e) => {
          e.preventDefault()
          haptic('tap')
          void search.executeQuery({ kind: 'search' })
        },
        children: [
          jsxs('div', {
            className: 'flex min-w-0 items-center gap-1.5',
            children: [
              jsx('div', {
                className: 'min-w-0 flex-1',
                children: jsx(SearchField, {
                  variant: 'box',
                  value: search.query,
                  onChange: search.setQuery,
                  onClear: () => search.setQuery(''),
                  placeholder: 'Search X posts or paste a status link...',
                  hints: SEARCH_HINTS,
                  loading: search.loading,
                  escapeClears: true,
                  onKeyDown: (e) => {
                    if (e.key === 'Enter' && !isSubmitEnter(e)) {
                      e.preventDefault()
                    }
                  },
                  inputRef,
                }),
              }),
              jsx(Button, {
                type: 'submit',
                size: 'sm',
                loading: search.loading,
                children: 'Go',
              }),
              jsx(Button, {
                size: 'sm',
                variant: search.showFilters ? 'secondary' : 'outline',
                'aria-label':
                  activeFilterCount > 0
                    ? `Toggle search filters (${activeFilterCount} active)`
                    : 'Toggle search filters',
                'aria-expanded': search.showFilters,
                onClick: () => search.setShowFilters((v) => !v),
                children: jsxs('span', {
                  className: 'flex items-center gap-1',
                  children: [
                    jsx(Codicon, { name: 'filter', size: 12 }),
                    activeFilterCount > 0
                      ? jsx(Badge, {
                          variant: 'muted',
                          children: String(activeFilterCount),
                        })
                      : null,
                  ],
                }),
              }),
            ],
          }),
          search.showFilters
            ? jsxs('div', {
                className:
                  'flex min-w-0 flex-col gap-2 rounded-md border border-(--ui-stroke-secondary) p-2.5',
                children: [
                  jsxs('div', {
                    className: 'flex min-w-0 flex-wrap items-center gap-2',
                    children: [
                      jsx(SegmentedControl, {
                        value: search.searchScope,
                        onChange: search.setSearchScope,
                        options: SEARCH_SCOPE_OPTIONS,
                        sizing: 'content',
                      }),
                      jsx(SegmentedControl, {
                        value: search.sortOrder,
                        onChange: search.updateSortOrder,
                        options: SORT_OPTIONS,
                        sizing: 'content',
                      }),
                    ],
                  }),
                  jsxs('div', {
                    className: 'flex min-w-0 flex-wrap items-center gap-1.5',
                    children: [
                      ...OPERATOR_CHIPS.map((chip) => {
                        const active = hasQueryToken(search.query, chip.token)
                        return jsx(
                          Tip,
                          {
                            label: chip.hint,
                            children: jsx(Button, {
                              size: 'xs',
                              variant: active ? 'secondary' : 'chip',
                              onClick: () => {
                                haptic('selection')
                                search.setQuery((prev) =>
                                  toggleQueryToken(prev, chip.token),
                                )
                              },
                              children: chip.label,
                            }),
                          },
                          chip.token,
                        )
                      }),
                      jsx(Tip, {
                        label: 'Filter by author (from:username)',
                        children: jsx(Button, {
                          size: 'xs',
                          variant: 'chip',
                          onClick: () => {
                            haptic('selection')
                            search.setQuery((prev) => {
                              const trimmed = prev.trimEnd()
                              return trimmed ? `${trimmed} from:` : 'from:'
                            })
                            if (inputRef.current) inputRef.current.focus()
                          },
                          children: 'From @user',
                        }),
                      }),
                    ],
                  }),
                  search.searchScope === 'full_archive'
                    ? jsxs('div', {
                        className: 'flex min-w-0 flex-col gap-2',
                        children: [
                          jsx(DatePresetChips, {
                            value: search.datePreset,
                            onChange: search.setDatePreset,
                          }),
                          search.datePreset === 'custom'
                            ? jsx(CustomDateRangeInputs, {
                                startValue: search.customStart,
                                onStartChange: search.setCustomStart,
                                endValue: search.customEnd,
                                onEndChange: search.setCustomEnd,
                              })
                            : null,
                        ],
                      })
                    : null,
                ],
              })
            : null,
        ],
      }),
      search.recentQueries.length > 0
        ? jsxs('div', {
            className: 'flex min-w-0 shrink-0 flex-wrap items-center gap-1',
            children: [
              ...search.recentQueries.slice(0, 4).map((item) =>
                jsx(
                  Tip,
                  {
                    label: item,
                    children: jsx(Button, {
                      size: 'xs',
                      variant: 'chip',
                      className: 'truncate',
                      style: { maxWidth: '140px' },
                      onClick: () => {
                        search.setQuery(item)
                        void search.executeQuery({ kind: 'search', overrideQuery: item })
                      },
                      children: item,
                    }),
                  },
                  item,
                ),
              ),
              jsx(Button, {
                size: 'xs',
                variant: 'ghost',
                onClick: search.clearRecentQueries,
                children: 'Clear',
              }),
            ],
          })
        : null,
      search.errorMsg
        ? jsx('div', {
            className: 'shrink-0',
            children: jsx(ErrorState, {
              title: 'Search error',
              description: search.errorMsg,
              children: jsx(Button, {
                size: 'xs',
                variant: 'ghost',
                onClick: () => search.setErrorMsg(null),
                children: 'Dismiss',
              }),
            }),
          })
        : null,
      jsx(Separator, { className: 'shrink-0' }),
      jsx(ResultsArea, {
        kindForEmpty: 'search',
        loading: search.loading,
        result: search.result,
        resultKind: search.resultKind,
        onSelectStarter: (starter) => {
          search.setQuery(starter)
          void search.executeQuery({ kind: 'search', overrideQuery: starter })
        },
        onLoadMore: (nextToken) =>
          void search.executeQuery({
            kind: search.resultKind || 'search',
            nextToken,
            append: true,
          }),
        onOpenExternal,
        onSendToComposer,
      }),
    ],
  })
}
