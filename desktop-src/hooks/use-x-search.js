import { haptic } from '@hermes/plugin-sdk'
import { useCallback, useEffect, useRef, useState } from 'react'
import {
  MAX_ACCUMULATED_POSTS,
  MAX_RECENT_QUERIES,
  STORAGE_RECENT_KEY,
} from '../config.js'
import { isDirectPostLookup, resolveDateRange } from '../formatters.js'

export function useXSearch(ctx, { onQueryComplete } = {}) {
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
  const [recentQueries, setRecentQueries] = useState(() => {
    const saved = ctx.storage.get(STORAGE_RECENT_KEY, [])
    return Array.isArray(saved) ? saved : []
  })

  const isMountedRef = useRef(true)
  const searchSeqRef = useRef(0)
  const userChangedSortRef = useRef(false)
  const lastSearchRef = useRef(null)

  useEffect(() => {
    isMountedRef.current = true
    return () => {
      isMountedRef.current = false
    }
  }, [])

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
    (q) => {
      const trimmed = q.trim()
      if (!trimmed) return
      setRecentQueries((prev) => {
        const next = [trimmed, ...prev.filter((item) => item !== trimmed)].slice(
          0,
          MAX_RECENT_QUERIES,
        )
        ctx.storage.set(STORAGE_RECENT_KEY, next)
        return next
      })
    },
    [ctx],
  )

  const clearRecentQueries = useCallback(() => {
    haptic('tap')
    setRecentQueries([])
    ctx.storage.remove(STORAGE_RECENT_KEY)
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

      const seq = ++searchSeqRef.current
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
          recordRecentQuery(activeQuery)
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

        if (!isMountedRef.current || seq !== searchSeqRef.current) return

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
        if (!isMountedRef.current || seq !== searchSeqRef.current) return
        setErrorMsg(err instanceof Error ? err.message : String(err))
      } finally {
        if (isMountedRef.current && seq === searchSeqRef.current) {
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

  return {
    searchScope,
    setSearchScope,
    query,
    setQuery,
    sortOrder,
    updateSortOrder,
    syncDefaultSort,
    showFilters,
    setShowFilters,
    datePreset,
    setDatePreset,
    customStart,
    setCustomStart,
    customEnd,
    setCustomEnd,
    countsScope,
    setCountsScope,
    granularity,
    setGranularity,
    countsDatePreset,
    setCountsDatePreset,
    countsCustomStart,
    setCountsCustomStart,
    countsCustomEnd,
    setCountsCustomEnd,
    loading,
    result,
    resultKind,
    errorMsg,
    setErrorMsg,
    recentQueries,
    clearRecentQueries,
    resetResults,
    executeQuery,
  }
}
