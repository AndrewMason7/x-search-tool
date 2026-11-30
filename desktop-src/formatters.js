import { compactNumber, fmtDateTime, relativeTime } from '@hermes/plugin-sdk'
import { NUMERIC_ID_RE, OPERATOR_CHIPS, POST_URL_RE } from './config.js'

export function isDirectPostLookup(value) {
  const trimmed = (value || '').trim()
  return POST_URL_RE.test(trimmed) || NUMERIC_ID_RE.test(trimmed)
}

export function resolveDateRange(preset, customStart, customEnd) {
  const now = new Date()
  if (preset === '24h') {
    return {
      startTime: new Date(now.getTime() - 24 * 3600 * 1000).toISOString(),
      endTime: null,
    }
  }
  if (preset === '7d') {
    return {
      startTime: new Date(now.getTime() - 7 * 24 * 3600 * 1000).toISOString(),
      endTime: null,
    }
  }
  if (preset === '30d') {
    return {
      startTime: new Date(now.getTime() - 30 * 24 * 3600 * 1000).toISOString(),
      endTime: null,
    }
  }
  if (preset === 'year') {
    return {
      startTime: `${now.getUTCFullYear()}-01-01T00:00:00Z`,
      endTime: null,
    }
  }
  if (preset === 'custom') {
    return {
      startTime: customStart ? `${customStart}T00:00:00Z` : null,
      endTime: customEnd ? `${customEnd}T23:59:59Z` : null,
    }
  }
  return { startTime: null, endTime: null }
}

export function formatCount(n, compact = false) {
  if (typeof n !== 'number' || Number.isNaN(n)) return '0'
  return compact ? compactNumber(n) : n.toLocaleString()
}

export function formatPostTimestamp(iso) {
  if (!iso) return 'Unknown date'
  const ms = Date.parse(iso)
  if (!Number.isFinite(ms)) return 'Unknown date'
  return `${relativeTime(ms)} · ${fmtDateTime.format(new Date(ms))}`
}

export function formatBucketTimestamp(iso) {
  if (!iso) return 'Unknown'
  const ms = Date.parse(iso)
  if (!Number.isFinite(ms)) return 'Unknown'
  return fmtDateTime.format(new Date(ms))
}

export function formatPostForComposer(post, askPrompt = false) {
  const author = post.author ? `@${post.author.username} (${post.author.name})` : 'X User'
  const header = askPrompt
    ? 'Analyze this X post and summarize the key context and claims:\n\n'
    : ''
  const urlLine = post.url ? `\nSource: ${post.url}` : ''
  return `${header}> ${author}: ${post.text}${urlLine}`
}

export function formatCountsForComposer(data) {
  const buckets = Array.isArray(data.buckets) ? data.buckets.slice(0, 5) : []
  const lines = buckets.map(
    (b) => `- ${formatBucketTimestamp(b.start)} → ${formatCount(b.tweet_count)} posts`,
  )
  const scopeLabel = data.scope === 'full_archive' ? 'Full Archive' : 'Last 7 Days'
  return [
    `Analyze this X post volume trend (${scopeLabel}, ${data.granularity || 'day'}):`,
    `Query: ${data.query}`,
    `Total matching posts: ${formatCount(data.total_count)}`,
    lines.length > 0 ? `Recent buckets:\n${lines.join('\n')}` : '',
  ]
    .filter(Boolean)
    .join('\n')
}

export function toggleQueryToken(currentQuery, token) {
  const parts = currentQuery.trim().split(/\s+/).filter(Boolean)
  if (parts.includes(token)) {
    return parts.filter((p) => p !== token).join(' ')
  }
  return [...parts, token].join(' ')
}

export function hasQueryToken(currentQuery, token) {
  return currentQuery.trim().split(/\s+/).includes(token)
}

export function countActiveOperators(currentQuery) {
  return OPERATOR_CHIPS.filter((c) => hasQueryToken(currentQuery, c.token)).length
}
