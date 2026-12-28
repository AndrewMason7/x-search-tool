import {
  KEYBINDS_AREA,
  PALETTE_AREA,
  PANES_AREA,
  STATUSBAR_AREAS,
  TITLEBAR_AREAS,
  host,
} from '@hermes/plugin-sdk'
import { jsx } from 'react/jsx-runtime'
import { PLUGIN_ID, STORAGE_PANE_OPEN_KEY } from './config.js'
import { StatusBarChip } from './components/status-bar-chip.js'
import {
  discardLegacyRecentQueries,
  disposeSidebarPane,
  openSidebarPane,
  resetDisposingState,
  syncLegacyPaneVisibility,
  toggleSidebarPane,
} from './pane-state.js'
import { XSearchSettingsPage } from './views/settings-logs-tab.js'
import { XSearchWorkspace } from './views/sidebar-workspace.js'

export default {
  id: PLUGIN_ID,
  name: 'X Search',
  defaultEnabled: false,
  register(ctx) {
    resetDisposingState()
    discardLegacyRecentQueries(ctx)
    const renderPane = () => jsx(XSearchWorkspace, { ctx })

    const contributions = [
      {
        id: 'open',
        area: PALETTE_AREA,
        data: {
          id: 'x-search.open',
          label: 'Open X Search',
          keywords: ['x', 'twitter', 'search', 'posts', 'archive'],
          run: () => openSidebarPane(ctx, renderPane, 'search'),
        },
      },
      {
        id: 'open.settings',
        area: PALETTE_AREA,
        data: {
          id: 'x-search.settings',
          label: 'X Search: Credentials & Logs',
          keywords: ['x', 'twitter', 'token', 'credentials', 'logs', 'settings'],
          run: () => openSidebarPane(ctx, renderPane, 'settings'),
        },
      },
      {
        id: 'keybind.open',
        area: KEYBINDS_AREA,
        data: {
          id: 'x-search.open',
          label: 'Toggle X Search Sidebar',
          category: 'X Search',
          defaults: ['mod+shift+x'],
          run: () => toggleSidebarPane(ctx, renderPane, 'search'),
        },
      },
      {
        id: 'chip',
        area: STATUSBAR_AREAS.right,
        order: 125,
        render: () =>
          jsx(StatusBarChip, {
            ctx,
            onToggle: (tab) => toggleSidebarPane(ctx, renderPane, tab),
          }),
      },
      {
        id: 'titlebar-chip',
        area: TITLEBAR_AREAS.right,
        order: 125,
        render: () =>
          jsx(StatusBarChip, {
            ctx,
            variant: 'titlebar',
            onToggle: (tab) => toggleSidebarPane(ctx, renderPane, tab),
          }),
      },
    ]

    if (typeof host.openWorkspace !== 'function') {
      contributions.unshift({
        id: 'pane',
        area: PANES_AREA,
        title: 'X Search',
        data: { placement: 'right', width: '360px' },
        render: renderPane,
      })
    }

    ctx.registerMany(contributions)
    ctx.registerSettingsPage?.({
      id: 'settings',
      title: 'X Search',
      icon: 'search',
      render: () => jsx(XSearchSettingsPage, { ctx }),
    })

    const stopPaneSync = syncLegacyPaneVisibility()

    if (typeof ctx.onDispose === 'function') {
      ctx.onDispose(() => {
        stopPaneSync()
        disposeSidebarPane(ctx)
      })
    }

    if (
      typeof host.openWorkspace === 'function' &&
      ctx.storage &&
      ctx.storage.get(STORAGE_PANE_OPEN_KEY, true)
    ) {
      openSidebarPane(ctx, renderPane, 'search')
    }
  },
}
