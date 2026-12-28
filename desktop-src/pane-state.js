import { Codicon, atom, host } from '@hermes/plugin-sdk'
import { jsx } from 'react/jsx-runtime'
import {
  MAX_RECENT_QUERIES,
  PANE_ID,
  PLUGIN_ID,
  STORAGE_PANE_OPEN_KEY,
  STORAGE_RECENT_KEY,
  WORKSPACE_PANE_ID,
} from './config.js'

export const $activeTab = atom('search')
export const $paneOpen = atom(false)

export function buildScopeKey(connectionId, profile) {
  const conn =
    typeof connectionId === 'string' && connectionId.trim()
      ? connectionId.trim()
      : 'local'
  const prof =
    typeof profile === 'string' && profile.trim() ? profile.trim() : 'default'
  return `${encodeURIComponent(conn)}::${encodeURIComponent(prof)}`
}

export function recentQueriesStorageKey(connectionId, profile) {
  return `${STORAGE_RECENT_KEY}:${buildScopeKey(connectionId, profile)}`
}

export function discardLegacyRecentQueries(ctx) {
  if (ctx && ctx.storage && typeof ctx.storage.remove === 'function') {
    ctx.storage.remove(STORAGE_RECENT_KEY)
  }
}

export function readScopedRecentQueries(ctx, storageKey) {
  if (!ctx || !ctx.storage || typeof ctx.storage.get !== 'function') {
    return []
  }
  const saved = ctx.storage.get(storageKey, [])
  if (!Array.isArray(saved)) return []
  const cleaned = []
  for (const item of saved) {
    if (typeof item !== 'string') continue
    const trimmed = item.trim()
    if (trimmed && !cleaned.includes(trimmed)) {
      cleaned.push(trimmed)
      if (cleaned.length >= MAX_RECENT_QUERIES) break
    }
  }
  return cleaned
}

let activePaneCloser = null
let disposingPlugin = false

export function resetDisposingState() {
  disposingPlugin = false
}

export function closeSidebarPane(ctx, { persist = true } = {}) {
  const closer = activePaneCloser
  activePaneCloser = null
  $paneOpen.set(false)
  if (persist && ctx && ctx.storage) {
    ctx.storage.set(STORAGE_PANE_OPEN_KEY, false)
  }
  if (typeof closer === 'function') {
    closer()
  }
}

export function disposeSidebarPane(ctx) {
  disposingPlugin = true
  try {
    closeSidebarPane(ctx, { persist: false })
  } finally {
    disposingPlugin = false
  }
}

export function openSidebarPane(ctx, renderPane, tab = 'search') {
  $activeTab.set(tab)
  if (typeof host.openWorkspace === 'function') {
    if (activePaneCloser) {
      $paneOpen.set(true)
      if (typeof host.revealPane === 'function') {
        host.revealPane(WORKSPACE_PANE_ID)
      }
      return
    }
    const close = host.openWorkspace(PLUGIN_ID, {
      title: 'X Search',
      surface: 'tool-panel',
      tabLead: () => jsx(Codicon, { name: 'search', size: '0.8125rem' }),
      minWidth: '22rem',
      render: renderPane,
      onClose: () => {
        activePaneCloser = null
        $paneOpen.set(false)
        if (!disposingPlugin && ctx && ctx.storage) {
          ctx.storage.set(STORAGE_PANE_OPEN_KEY, false)
        }
      },
    })
    activePaneCloser = close
    $paneOpen.set(true)
    if (ctx && ctx.storage) {
      ctx.storage.set(STORAGE_PANE_OPEN_KEY, true)
    }
    return
  }
  if (typeof host.undismissPane === 'function') {
    host.undismissPane(PANE_ID)
  }
  if (typeof host.revealPane === 'function') {
    host.revealPane(PANE_ID)
  } else if (ctx && typeof ctx.runAction === 'function') {
    void ctx.runAction('view.toggleRightSidebar')
  }
}

export function syncLegacyPaneVisibility() {
  if (
    typeof host.openWorkspace === 'function' ||
    typeof host.paneVisibility !== 'function'
  ) {
    return () => {}
  }
  const $visible = host.paneVisibility(PANE_ID)
  $paneOpen.set(Boolean($visible.get()))
  return $visible.listen((visible) => {
    $paneOpen.set(Boolean(visible))
  })
}

export function toggleSidebarPane(ctx, renderPane, tab = 'search') {
  if (typeof host.openWorkspace === 'function') {
    if ($paneOpen.get() && typeof activePaneCloser === 'function') {
      closeSidebarPane(ctx, { persist: true })
      return
    }
    openSidebarPane(ctx, renderPane, tab)
    return
  }
  if ($paneOpen.get()) {
    if (typeof host.dismissPane === 'function') {
      host.dismissPane(PANE_ID)
    } else if (ctx && typeof ctx.runAction === 'function') {
      void ctx.runAction('view.toggleRightSidebar')
    }
    return
  }
  openSidebarPane(ctx, renderPane, tab)
}
