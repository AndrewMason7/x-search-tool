import { gatewayActivationEpoch, haptic, host, useValue } from '@hermes/plugin-sdk'
import { useCallback, useEffect, useRef, useState } from 'react'
import {
  MAX_ACCUMULATED_POSTS,
  MAX_RECENT_QUERIES,
} from '../config.js'
import { isDirectPostLookup, resolveDateRange } from '../formatters.js'
import {
  buildScopeKey,
  discardLegacyRecentQueries,
  readScopedRecentQueries,
  recentQueriesStorageKey,
} from '../pane-state.js'

export function useXSearch(ctx, { onQueryComplete } = {}) {
  const connectionId = useValue(host.state.connectionId)
  const profile = useValue(host.state.profile)
  const scopeKey = buildScopeKey(connectionId, profile)
  const recentStorageKey = recentQueriesStorageKey(connectionId, profile)

  const [searchScope, setSearchScope] = useState('recent')
  const [query, setQuery] = useState('')
  const [sortOrder, setSortOrder] = useState('recency')
  const [showFilters, setShowFilters] = useState(false)
  const [datePreset, setDatePreset] = useState('any')
  const [customStart, setCustomStart] = useState('')
  const [customEnd, setCustomEnd] = useState('')

  const [countsScope, setCountsScope] = useState('recent')
  const [granularity, setGranularity] = useState('day')
  const [countsDatePreset, setCountsDatePreset] = useState('any')
  const [countsCustomStart, setCountsCustomStart] = useState('')
  const [countsCustomEnd, setCountsCustomEnd] = useState('')

  const [loading, setLoading] = useState(false)
  const [result, setResult] = useState(null)
  const [resultKind, setResultKind] = useState(null)
  const [errorMsg, setErrorMsg] = useState(null)
  const [renderedScopeKey, setRenderedScopeKey] = useState(scopeKey)
  const [recentQueries, setRecentQueries] = useState(() =>
    readScopedRecentQueries(ctx, recentStorageKey),
  )

  const isMountedRef = useRef(true)
  const searchSeqRef = useRef(0)
  const userChangedSortRef = useRef(false)
  const lastSearchRef = useRef(null)
  const activeScopeRef = useRef(scopeKey)
  const recentStorageKeyRef = useRef(recentStorageKey)
  const lastAppliedScopeRef = useRef(scopeKey)
  activeScopeRef.current = scopeKey
  recentStorageKeyRef.current = recentStorageKey

  useEffect(() => {
    isMountedRef.current = true
    return () => {
      isMountedRef.current = false
    }
  }, [])

  useEffect(() => {
    discardLegacyRecentQueries(ctx)
    if (lastAppliedScopeRef.current === scopeKey) return
    lastAppliedScopeRef.current = scopeKey
    searchSeqRef.current += 1
    lastSearchRef.current = null
    userChangedSortRef.current = false
    setRenderedScopeKey(scopeKey)
    setSearchScope('recent')
    setQuery('')
    setSortOrder('recency')
    setShowFilters(false)
    setDatePreset('any')
    setCustomStart('')
    setCustomEnd('')
    setCountsScope('recent')
    setGranularity('day')
    setCountsDatePreset('any')
    setCountsCustomStart('')
    setCountsCustomEnd('')
    setLoading(false)
    setResult(null)
    setResultKind(null)
    setErrorMsg(null)
    setRecentQueries(readScopedRecentQueries(ctx, recentStorageKey))
  }, [ctx, scopeKey, recentStorageKey])

  const syncDefaultSort = useCallback((defaultSort, { resetSortOverride = false } = {}) => {
    if (resetSortOverride) {
      userChangedSortRef.current = false
    }
    if (!userChangedSortRef.current && defaultSort) {
      setSortOrder(defaultSort)
    }
  }, [])

  const updateSortOrder = useCallback((nextSort) => {
    userChangedSortRef.current = true
    setSortOrder(nextSort)
  }, [])

  const recordRecentQuery = useCallback(
    (q, targetStorageKey = recentStorageKeyRef.current) => {
      const trimmed = q.trim()
      if (!trimmed) return
      if (recentStorageKeyRef.current !== targetStorageKey) return
      const base = readScopedRecentQueries(ctx, targetStorageKey)
      const next = [trimmed, ...base.filter((item) => item !== trimmed)].slice(
        0,
        MAX_RECENT_QUERIES,
      )
      if (ctx && ctx.storage && typeof ctx.storage.set === 'function') {
        ctx.storage.set(targetStorageKey, next)
      }
      setRecentQueries(next)
    },
    [ctx],
  )

  const clearRecentQueries = useCallback(() => {
    haptic('tap')
    setRecentQueries([])
    if (ctx && ctx.storage && typeof ctx.storage.remove === 'function') {
      ctx.storage.remove(recentStorageKeyRef.current)
    }
  }, [ctx])

  const resetResults = useCallback(() => {
    searchSeqRef.current += 1
    lastSearchRef.current = null
    setLoading(false)
    setResult(null)
    setResultKind(null)
    setErrorMsg(null)
  }, [])

  const executeQuery = useCallback(
    async ({ kind = 'search', overrideQuery, nextToken = null, append = false } = {}) => {
      const snapshot = append && lastSearchRef.current ? lastSearchRef.current : null
      const activeKind = snapshot ? snapshot.kind : kind
      const rawInput = snapshot
        ? snapshot.query
        : overrideQuery != null
          ? overrideQuery
          : query
      const activeQuery = rawInput.trim()

      if (!activeQuery) {
        setErrorMsg('Enter a search query or paste an X status URL / ID first.')
        return
      }

      const resolvedKind =
        activeKind === 'search' && isDirectPostLookup(activeQuery) ? 'post' : activeKind
      const activeScope = snapshot
        ? snapshot.scope
        : resolvedKind === 'counts'
          ? countsScope
          : searchScope
      const activeSort = snapshot ? snapshot.sortOrder : sortOrder
      const activeGranularity = snapshot ? snapshot.granularity : granularity
      const dates = snapshot
        ? { startTime: snapshot.startTime, endTime: snapshot.endTime }
        : resolvedKind === 'counts'
          ? resolveDateRange(countsDatePreset, countsCustomStart, countsCustomEnd)
          : resolveDateRange(datePreset, customStart, customEnd)

      const startEpoch = gatewayActivationEpoch()
      const startScope = activeScopeRef.current
      const startStorageKey = recentStorageKeyRef.current
      const seq = ++searchSeqRef.current
      const isStale = () =>
        !isMountedRef.current ||
        seq !== searchSeqRef.current ||
        activeScopeRef.current !== startScope ||
        gatewayActivationEpoch() !== startEpoch

      if (!append) {
        lastSearchRef.current = {
          kind: resolvedKind,
          query: activeQuery,
          scope: activeScope,
          sortOrder: activeSort,
          granularity: activeGranularity,
          startTime: dates.startTime,
          endTime: dates.endTime,
        }
        if (resolvedKind === 'search') {
          recordRecentQuery(activeQuery, startStorageKey)
        }
      }

      setLoading(true)
      setErrorMsg(null)

      try {
        let data
        if (resolvedKind === 'post') {
          data = await ctx.rest('/post', {
            method: 'POST',
            body: { post_id_or_url: activeQuery },
          })
        } else if (resolvedKind === 'counts') {
          data = await ctx.rest('/counts', {
            method: 'POST',
            body: {
              query: activeQuery,
              granularity: activeGranularity,
              start_time: activeScope === 'full_archive' ? dates.startTime : null,
              end_time: activeScope === 'full_archive' ? dates.endTime : null,
              full_archive: activeScope === 'full_archive',
            },
          })
        } else {
          data = await ctx.rest('/search', {
            method: 'POST',
            body: {
              mode: activeScope,
              query: activeQuery,
              sort_order: activeSort,
              next_token: nextToken,
              start_time: activeScope === 'full_archive' ? dates.startTime : null,
              end_time: activeScope === 'full_archive' ? dates.endTime : null,
            },
          })
        }

        if (isStale()) return

        if (!data || data.ok === false) {
          const hint = data && data.hint ? ` ${data.hint}` : ''
          setErrorMsg(`${(data && data.error) || 'Request failed.'}${hint}`)
          if (!append) {
            setResult(null)
            setResultKind(null)
          }
          return
        }

        setResultKind(resolvedKind)
        if (append && Array.isArray(data.posts)) {
          setResult((prev) => {
            const prevPosts = prev && Array.isArray(prev.posts) ? prev.posts : []
            const seen = new Set(prevPosts.map((p) => p.id))
            const merged = [...prevPosts]
            for (const p of data.posts) {
              if (!seen.has(p.id)) {
                seen.add(p.id)
                merged.push(p)
              }
              if (merged.length >= MAX_ACCUMULATED_POSTS) break
            }
            return {
              ...data,
              posts: merged,
              result_count: merged.length,
              next_token:
                merged.length >= MAX_ACCUMULATED_POSTS ? null : data.next_token,
            }
          })
        } else {
          setResult(data)
        }
        if (onQueryComplete) void onQueryComplete()
      } catch (err) {
        if (isStale()) return
        setErrorMsg(err instanceof Error ? err.message : String(err))
      } finally {
        if (!isStale()) {
          setLoading(false)
        }
      }
    },
    [
      countsCustomEnd,
      countsCustomStart,
      countsDatePreset,
      countsScope,
      ctx,
      customEnd,
      customStart,
      datePreset,
      granularity,
      onQueryComplete,
      query,
      recordRecentQuery,
      searchScope,
      sortOrder,
    ],
  )

  const scopeTransitioning = renderedScopeKey !== scopeKey

  return {
    scopeKey,
    searchScope: scopeTransitioning ? 'recent' : searchScope,
    setSearchScope,
    query: scopeTransitioning ? '' : query,
    setQuery,
    sortOrder: scopeTransitioning ? 'recency' : sortOrder,
    updateSortOrder,
    syncDefaultSort,
    showFilters: scopeTransitioning ? false : showFilters,
    setShowFilters,
    datePreset: scopeTransitioning ? 'any' : datePreset,
    setDatePreset,
    customStart: scopeTransitioning ? '' : customStart,
    setCustomStart,
    customEnd: scopeTransitioning ? '' : customEnd,
    setCustomEnd,
    countsScope: scopeTransitioning ? 'recent' : countsScope,
    setCountsScope,
    granularity: scopeTransitioning ? 'day' : granularity,
    setGranularity,
    countsDatePreset: scopeTransitioning ? 'any' : countsDatePreset,
    setCountsDatePreset,
    countsCustomStart: scopeTransitioning ? '' : countsCustomStart,
    setCountsCustomStart,
    countsCustomEnd: scopeTransitioning ? '' : countsCustomEnd,
    setCountsCustomEnd,
    loading: scopeTransitioning ? false : loading,
    result: scopeTransitioning ? null : result,
    resultKind: scopeTransitioning ? null : resultKind,
    errorMsg: scopeTransitioning ? null : errorMsg,
    setErrorMsg,
    recentQueries: scopeTransitioning
      ? readScopedRecentQueries(ctx, recentStorageKey)
      : recentQueries,
    clearRecentQueries,
    resetResults,
    executeQuery,
  }
}
