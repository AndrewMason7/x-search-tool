import {
  Button,
  ErrorState,
  SearchField,
  SegmentedControl,
  Separator,
  haptic,
  isSubmitEnter,
} from '@hermes/plugin-sdk'
import { jsx, jsxs } from 'react/jsx-runtime'
import { GRANULARITY_OPTIONS, SEARCH_SCOPE_OPTIONS } from '../config.js'
import {
  CustomDateRangeInputs,
  DatePresetChips,
} from '../components/date-preset-chips.js'
import { ResultsArea } from '../components/results-area.js'

export function TrendsTab({ search, onOpenExternal, onSendToComposer }) {
  return jsxs('div', {
    className: 'flex min-h-0 min-w-0 flex-1 flex-col gap-2.5 overflow-hidden',
    children: [
      jsxs('form', {
        className: 'flex min-w-0 shrink-0 flex-col gap-2',
        onSubmit: (e) => {
          e.preventDefault()
          haptic('tap')
          void search.executeQuery({ kind: 'counts' })
        },
        children: [
          jsxs('div', {
            className: 'flex min-w-0 flex-wrap items-center gap-2',
            children: [
              jsx('div', {
                className: 'min-w-0 flex-1',
                children: jsx(SearchField, {
                  variant: 'box',
                  value: search.query,
                  onChange: search.setQuery,
                  onClear: () => search.setQuery(''),
                  placeholder: 'Topic or query to count matching posts...',
                  loading: search.loading,
                  escapeClears: true,
                  onKeyDown: (e) => {
                    if (e.key === 'Enter' && !isSubmitEnter(e)) {
                      e.preventDefault()
                    }
                  },
                }),
              }),
              jsx(Button, {
                type: 'submit',
                size: 'sm',
                loading: search.loading,
                children: 'Analyze',
              }),
            ],
          }),
          jsxs('div', {
            className: 'flex min-w-0 flex-wrap items-center gap-2',
            children: [
              jsx(SegmentedControl, {
                value: search.countsScope,
                onChange: search.setCountsScope,
                options: SEARCH_SCOPE_OPTIONS,
                sizing: 'content',
              }),
              jsx(SegmentedControl, {
                value: search.granularity,
                onChange: search.setGranularity,
                options: GRANULARITY_OPTIONS,
                sizing: 'content',
              }),
            ],
          }),
          search.countsScope === 'full_archive'
            ? jsx(DatePresetChips, {
                value: search.countsDatePreset,
                onChange: search.setCountsDatePreset,
              })
            : null,
          search.countsScope === 'full_archive' && search.countsDatePreset === 'custom'
            ? jsx(CustomDateRangeInputs, {
                startValue: search.countsCustomStart,
                onStartChange: search.setCountsCustomStart,
                endValue: search.countsCustomEnd,
                onEndChange: search.setCountsCustomEnd,
              })
            : null,
        ],
      }),
      search.errorMsg
        ? jsx('div', {
            className: 'shrink-0',
            children: jsx(ErrorState, {
              title: 'Counts error',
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
        kindForEmpty: 'counts',
        loading: search.loading,
        result: search.result,
        resultKind: search.resultKind,
        onSelectStarter: () => {},
        onLoadMore: () => {},
        onOpenExternal,
        onSendToComposer,
      }),
    ],
  })
}
