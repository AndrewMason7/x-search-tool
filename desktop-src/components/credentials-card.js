import { Badge, Button, Codicon, Input, StatusDot, host } from '@hermes/plugin-sdk'
import { useCallback, useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'
import { DEV_PORTAL_URL } from '../config.js'

export function CredentialsCard({
  ctx,
  status,
  compact = false,
  onSaved,
  onOpenExternal,
  onOpenGlobalSettings,
}) {
  const [tokenInput, setTokenInput] = useState('')
  const [showToken, setShowToken] = useState(false)
  const [saving, setSaving] = useState(false)
  const [testing, setTesting] = useState(false)
  const [feedback, setFeedback] = useState(null)

  const handleSave = useCallback(
    async (verify) => {
      const cleaned = tokenInput.trim()
      if (!cleaned) {
        setFeedback({ kind: 'error', message: 'Paste your X Bearer Token first.' })
        return
      }
      setSaving(true)
      setFeedback(null)
      try {
        const res = await ctx.rest('/credentials', {
          method: 'POST',
          body: { bearer_token: cleaned, verify },
        })
        if (!res || res.ok === false) {
          setFeedback({
            kind: 'error',
            message: (res && res.error) || 'Failed to save Bearer Token.',
          })
          return
        }
        setTokenInput('')
        const msg = verify
          ? `Connected & verified (${res.latency_ms}ms) — saved as ${res.masked_token}.`
          : `Saved ${res.masked_token} without verification.`
        setFeedback({ kind: 'success', message: msg })
        host.notify({ kind: 'success', message: msg })
        await onSaved()
      } catch (err) {
        setFeedback({
          kind: 'error',
          message: err instanceof Error ? err.message : String(err),
        })
      } finally {
        setSaving(false)
      }
    },
    [ctx, onSaved, tokenInput],
  )

  const handleTest = useCallback(async () => {
    setTesting(true)
    setFeedback(null)
    try {
      const candidate = tokenInput.trim()
      const res = await ctx.rest('/test-connection', {
        method: 'POST',
        body: candidate ? { bearer_token: candidate } : {},
      })
      if (!res || res.ok === false) {
        setFeedback({
          kind: 'error',
          message: (res && res.error) || 'Connection test failed.',
        })
        return
      }
      setFeedback({
        kind: 'success',
        message: `X API v2 reachable in ${res.latency_ms}ms (${res.masked_token || 'configured'}).`,
      })
    } catch (err) {
      setFeedback({
        kind: 'error',
        message: err instanceof Error ? err.message : String(err),
      })
    } finally {
      setTesting(false)
    }
  }, [ctx, tokenInput])

  const configured = Boolean(status && status.configured)

  return jsxs('div', {
    className:
      'flex min-w-0 flex-col gap-3 rounded-md border border-(--ui-stroke-secondary) p-3',
    children: [
      jsxs('div', {
        className: 'flex min-w-0 flex-wrap items-center justify-between gap-2',
        children: [
          jsxs('div', {
            className: 'flex min-w-0 flex-wrap items-center gap-2',
            children: [
              jsx(StatusDot, { tone: configured ? 'good' : 'warn' }),
              jsx('span', {
                className: 'text-sm font-semibold',
                children: configured
                  ? 'X API Credentials Connected'
                  : 'Connect Your X API Bearer Token',
              }),
              configured && status && status.masked_token
                ? jsx(Badge, { variant: 'muted', children: status.masked_token })
                : null,
            ],
          }),
          jsx(Button, {
            size: 'xs',
            variant: 'ghost',
            onClick: () => void onOpenExternal(DEV_PORTAL_URL),
            children: jsxs('span', {
              className: 'flex items-center gap-1',
              children: [jsx(Codicon, { name: 'link-external', size: 12 }), 'Get Token'],
            }),
          }),
        ],
      }),
      !configured
        ? jsx('div', {
            className: 'text-xs leading-relaxed text-(--ui-text-secondary)',
            children:
              '1. Open developer.x.com and copy your App-Only Bearer Token.  2. Paste it below and click Save & Verify — stored securely in Hermes.',
          })
        : null,
      jsxs('div', {
        className: 'flex min-w-0 items-center gap-2',
        children: [
          jsx('div', {
            className: 'min-w-0 flex-1',
            children: jsx(Input, {
              type: showToken ? 'text' : 'password',
              value: tokenInput,
              onChange: (e) => setTokenInput(e.target.value),
              placeholder: configured
                ? 'Paste a new Bearer Token to rotate...'
                : 'Paste X_BEARER_TOKEN...',
              className: 'w-full',
            }),
          }),
          jsx(Button, {
            size: 'xs',
            variant: 'ghost',
            onClick: () => setShowToken((v) => !v),
            children: showToken ? 'Hide' : 'Show',
          }),
        ],
      }),
      jsxs('div', {
        className: 'flex min-w-0 flex-wrap items-center gap-2',
        children: [
          jsx(Button, {
            size: 'sm',
            loading: saving,
            disabled: testing,
            onClick: () => void handleSave(true),
            children: 'Save & Verify',
          }),
          !compact
            ? jsx(Button, {
                size: 'sm',
                variant: 'outline',
                loading: testing,
                disabled: saving,
                onClick: () => void handleTest(),
                children: 'Test Connection',
              })
            : null,
          !compact
            ? jsx(Button, {
                size: 'sm',
                variant: 'ghost',
                disabled: saving || testing,
                onClick: () => void handleSave(false),
                children: 'Save Without Verifying',
              })
            : null,
          !compact && onOpenGlobalSettings
            ? jsx(Button, {
                size: 'sm',
                variant: 'ghost',
                onClick: onOpenGlobalSettings,
                children: 'Hermes Settings',
              })
            : null,
        ],
      }),
      feedback
        ? jsxs('div', {
            className: 'flex min-w-0 flex-wrap items-center gap-2 text-xs',
            children: [
              jsx(Badge, {
                variant: feedback.kind === 'success' ? 'success' : 'destructive',
                children: feedback.kind === 'success' ? 'OK' : 'Error',
              }),
              jsx('span', {
                className: 'min-w-0 flex-1 break-words text-(--ui-text-secondary)',
                style: { overflowWrap: 'anywhere' },
                children: feedback.message,
              }),
            ],
          })
        : null,
    ],
  })
}
