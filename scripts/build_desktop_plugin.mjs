#!/usr/bin/env node
/**
 * Zero-dependency deterministic ESM assembler for Hermes Desktop plugin.
 *
 * Hermes Desktop evaluates `desktop/plugin.js` via Blob URL and strictly allows
 * only 3 import specifiers (`@hermes/plugin-sdk`, `react`, `react/jsx-runtime`).
 * Source modules live under `desktop-src/` with clean Separation of Concerns;
 * this script verifies imports, merges external SDK/React imports, and emits a
 * readable, self-contained `desktop/plugin.js`.
 *
 * Usage:
 *   node scripts/build_desktop_plugin.mjs          # regenerate desktop/plugin.js
 *   node scripts/build_desktop_plugin.mjs --check  # verify bundle is up to date
 */

import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const REPO_ROOT = path.resolve(__dirname, '..')
const SRC_ROOT = path.join(REPO_ROOT, 'desktop-src')
const OUT_FILE = path.join(REPO_ROOT, 'desktop', 'plugin.js')

const ALLOWED_EXTERNAL_IMPORTS = new Set([
  '@hermes/plugin-sdk',
  'react',
  'react/jsx-runtime',
])

const MODULE_ORDER = [
  'config.js',
  'formatters.js',
  'pane-state.js',
  'hooks/use-x-status.js',
  'hooks/use-x-search.js',
  'components/date-preset-chips.js',
  'components/post-card.js',
  'components/counts-view.js',
  'components/rate-limit-popover.js',
  'components/credentials-card.js',
  'components/results-area.js',
  'components/status-bar-chip.js',
  'views/search-tab.js',
  'views/trends-tab.js',
  'views/settings-logs-tab.js',
  'views/sidebar-workspace.js',
  'plugin.js',
]

const NAMED_IMPORT_RE = /^import\s*\{([\s\S]*?)\}\s*from\s*['"]([^'"]+)['"]\s*;?\s*$/gm

const DISALLOWED_PATTERNS = [
  {
    label: 'default import',
    re: /^\s*import\s+(?!\{)[\w$]+\s*(?:,|\bfrom\b)/m,
  },
  {
    label: 'namespace import (`import * as`)',
    re: /^\s*import\s*\*\s*as\s+/m,
  },
  {
    label: 'side-effect import (`import "..."`)',
    re: /^\s*import\s*['"][^'"]+['"]/m,
  },
  {
    label: 'dynamic `import(...)`',
    re: /\bimport\s*\(/,
  },
  {
    label: 'forbidden global `eval(`',
    re: /\beval\s*\(/,
  },
  {
    label: 'forbidden global `new Function`',
    re: /\bnew\s+Function\b/,
  },
  {
    label: 'forbidden global `window.hermesDesktop`',
    re: /\bwindow\.hermesDesktop\b/,
  },
]

function validateSourceModule(relPath, raw) {
  for (const { label, re } of DISALLOWED_PATTERNS) {
    if (re.test(raw)) {
      throw new Error(`Disallowed ${label} in desktop-src/${relPath}`)
    }
  }
}

function listAllSourceFiles(dir, prefix = '') {
  const found = []
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const rel = prefix ? `${prefix}/${entry.name}` : entry.name
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) {
      found.push(...listAllSourceFiles(full, rel))
    } else if (entry.name.endsWith('.js')) {
      found.push(rel)
    }
  }
  return found.sort()
}

function buildBundle() {
  const actualFiles = listAllSourceFiles(SRC_ROOT)
  const expectedFiles = [...MODULE_ORDER].sort()
  if (JSON.stringify(actualFiles) !== JSON.stringify(expectedFiles)) {
    throw new Error(
      `MODULE_ORDER mismatch with desktop-src/.\n  In tree: ${actualFiles.join(', ')}\n  In script: ${expectedFiles.join(', ')}`,
    )
  }

  const externalImports = new Map(
    [...ALLOWED_EXTERNAL_IMPORTS].map((spec) => [spec, new Set()]),
  )
  const sections = []

  for (const relPath of MODULE_ORDER) {
    const fullPath = path.join(SRC_ROOT, relPath)
    const raw = fs.readFileSync(fullPath, 'utf8')
    validateSourceModule(relPath, raw)

    const body = raw
      .replace(NAMED_IMPORT_RE, (_match, specifiers, source) => {
        if (source.startsWith('./') || source.startsWith('../')) {
          return ''
        }
        if (!ALLOWED_EXTERNAL_IMPORTS.has(source)) {
          throw new Error(`Disallowed import "${source}" in desktop-src/${relPath}`)
        }
        const bucket = externalImports.get(source)
        for (const item of specifiers.split(',')) {
          const cleaned = item.trim()
          if (cleaned) bucket.add(cleaned)
        }
        return ''
      })
      .replace(/^export\s+(?=(?:const|let|var|function|class)\b)/gm, '')
      .trim()

    if (/^\s*import\b/m.test(body)) {
      throw new Error(`Unrecognized import syntax in desktop-src/${relPath}`)
    }

    sections.push(`// ── ${relPath} ───────────────────────────────────────────\n${body}`)
  }

  const importLines = []
  for (const spec of ['@hermes/plugin-sdk', 'react', 'react/jsx-runtime']) {
    const names = [...externalImports.get(spec)].sort()
    if (names.length === 0) continue
    if (names.length <= 3) {
      importLines.push(`import { ${names.join(', ')} } from '${spec}'`)
    } else {
      importLines.push(
        `import {\n${names.map((n) => `  ${n},`).join('\n')}\n} from '${spec}'`,
      )
    }
  }

  return [
    '// Generated from desktop-src/ via `node scripts/build_desktop_plugin.mjs`.',
    '// Edit modules in desktop-src/ and re-run the build script; do not edit by hand.',
    '',
    ...importLines,
    '',
    sections.join('\n\n'),
    '',
  ].join('\n')
}

const checkOnly = process.argv.includes('--check')
const generated = buildBundle()

if (checkOnly) {
  const current = fs.existsSync(OUT_FILE) ? fs.readFileSync(OUT_FILE, 'utf8') : ''
  if (current !== generated) {
    console.error(
      'desktop/plugin.js is out of sync with desktop-src/. Run: node scripts/build_desktop_plugin.mjs',
    )
    process.exit(1)
  }
  console.log('desktop/plugin.js is up to date with desktop-src/')
} else {
  fs.mkdirSync(path.dirname(OUT_FILE), { recursive: true })
  fs.writeFileSync(OUT_FILE, generated, 'utf8')
  const lines = generated.split('\n').length
  console.log(`Built desktop/plugin.js (${lines} lines) from ${MODULE_ORDER.length} modules`)
}
