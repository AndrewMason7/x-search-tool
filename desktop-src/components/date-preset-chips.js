import { Button, Input, haptic } from '@hermes/plugin-sdk'
import { jsx, jsxs } from 'react/jsx-runtime'
import { DATE_PRESET_OPTIONS } from '../config.js'

export function DatePresetChips({ value, onChange }) {
  return jsx('div', {
    className: 'flex min-w-0 flex-wrap items-center gap-1',
    children: DATE_PRESET_OPTIONS.map((opt) =>
      jsx(
        Button,
        {
          size: 'xs',
          variant: value === opt.id ? 'secondary' : 'chip',
          onClick: () => {
            haptic('selection')
            onChange(opt.id)
          },
          children: opt.label,
        },
        opt.id,
      ),
    ),
  })
}

export function CustomDateRangeInputs({
  startValue,
  onStartChange,
  endValue,
  onEndChange,
}) {
  return jsxs('div', {
    className: 'flex min-w-0 flex-wrap items-center gap-2',
    children: [
      jsx('div', {
        className: 'min-w-0 flex-1',
        style: { minWidth: '140px' },
        children: jsx(Input, {
          type: 'date',
          value: startValue,
          onChange: (e) => onStartChange(e.target.value),
          className: 'w-full',
        }),
      }),
      jsx('div', {
        className: 'min-w-0 flex-1',
        style: { minWidth: '140px' },
        children: jsx(Input, {
          type: 'date',
          value: endValue,
          onChange: (e) => onEndChange(e.target.value),
          className: 'w-full',
        }),
      }),
    ],
  })
}
