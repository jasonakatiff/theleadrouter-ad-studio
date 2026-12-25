#!/usr/bin/env node
/**
 * Create or validate in-app feature release entries (`frontend/src/content/releases/*.json`)
 * that drive both the floating bottom-right What's New popup and `/whats-new`.
 *
 * Usage:
 *   Validate all release entries and their linked videos:
 *     node scripts/videos/create-release.mjs --validate-all
 *
 *   Create a new release entry linked to a published video:
 *     node scripts/videos/create-release.mjs \
 *       --id 2026-12-24-my-feature \
 *       --date 2026-12-24 \
 *       --category new \
 *       --title "My new feature" \
 *       --description "Plain-English summary shown in the corner popup." \
 *       --detail "First highlight bullet" \
 *       --detail "Second highlight bullet" \
 *       --video-id release-my-feature \
 *       --primary-label "Open feature" \
 *       --primary-href "/my-feature"
 */
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { RELEASE_CONTENT_DIR, validateReleaseEntry } from './lib/release-schema.mjs'
import { VIDEO_CATALOG_DIR, validateVideoEntry } from './lib/video-schema.mjs'

function parseArgs(argv) {
  const get = (flag) => {
    const idx = argv.indexOf(flag)
    return idx !== -1 ? argv[idx + 1] : null
  }
  const getAll = (flag) => {
    const values = []
    for (let i = 0; i < argv.length; i++) {
      if (argv[i] === flag && argv[i + 1] !== undefined) values.push(argv[i + 1])
    }
    return values
  }
  return {
    validateAll: argv.includes('--validate-all'),
    overwrite: argv.includes('--overwrite'),
    noHighlight: argv.includes('--no-highlight'),
    id: get('--id'),
    date: get('--date') ?? new Date().toISOString().slice(0, 10),
    category: get('--category') ?? 'new',
    title: get('--title'),
    description: get('--description'),
    videoId: get('--video-id'),
    primaryLabel: get('--primary-label'),
    primaryHref: get('--primary-href'),
    audiences: getAll('--audience'),
    details: getAll('--detail'),
  }
}

export function loadKnownVideoIds(root) {
  const dir = resolve(root, VIDEO_CATALOG_DIR)
  const ids = new Set()
  const errors = []
  if (!existsSync(dir)) return { ids, errors }
  for (const name of readdirSync(dir).filter((f) => f.endsWith('.json') && f !== 'channel.json').sort()) {
    const entry = JSON.parse(readFileSync(join(dir, name), 'utf8'))
    errors.push(...validateVideoEntry(entry, name))
    if (entry?.id) ids.add(entry.id)
  }
  return { ids, errors }
}

export function validateAllReleases(root) {
  const { ids: knownVideoIds, errors: videoErrors } = loadKnownVideoIds(root)
  const releaseDir = resolve(root, RELEASE_CONTENT_DIR)
  const errors = [...videoErrors]
  const releaseFiles = existsSync(releaseDir)
    ? readdirSync(releaseDir).filter((f) => f.endsWith('.json')).sort()
    : []

  for (const name of releaseFiles) {
    const entry = JSON.parse(readFileSync(join(releaseDir, name), 'utf8'))
    errors.push(...validateReleaseEntry(entry, name, { knownVideoIds }))
  }

  return {
    releaseCount: releaseFiles.length,
    videoCount: knownVideoIds.size,
    errors,
  }
}

function main() {
  const args = parseArgs(process.argv.slice(2))
  const root = process.cwd()

  if (args.validateAll) {
    const result = validateAllReleases(root)
    if (result.errors.length > 0) {
      throw new Error(`Release/video validation failed:\n${result.errors.join('\n')}`)
    }
    console.log(`Validated ${result.releaseCount} releases and ${result.videoCount} videos cleanly.`)
    return
  }

  if (!args.id) throw new Error('--id <YYYY-MM-DD-slug> is required')
  if (!args.title) throw new Error('--title "<headline>" is required')
  if (!args.description) throw new Error('--description "<summary>" is required')

  const { ids: knownVideoIds } = loadKnownVideoIds(root)
  const entry = {
    id: args.id,
    date: args.date,
    category: args.category,
    title: args.title.trim(),
    description: args.description.trim(),
    details: args.details.map((d) => d.trim()).filter(Boolean),
    highlight: !args.noHighlight,
    audiences: args.audiences.length > 0 ? args.audiences : ['admin', 'editor', 'viewer'],
    ...(args.videoId ? { videoId: args.videoId.trim() } : {}),
    ...(args.primaryLabel && args.primaryHref
      ? {
          primaryLink: { label: args.primaryLabel.trim(), href: args.primaryHref.trim() },
          links: [{ label: args.primaryLabel.trim(), href: args.primaryHref.trim() }],
        }
      : {}),
  }

  const filename = `${entry.id}.json`
  const errors = validateReleaseEntry(entry, filename, { knownVideoIds })
  if (errors.length > 0) {
    throw new Error(`Invalid release entry:\n${errors.join('\n')}`)
  }

  const releaseDir = resolve(root, RELEASE_CONTENT_DIR)
  mkdirSync(releaseDir, { recursive: true })
  const outPath = join(releaseDir, filename)
  try {
    writeFileSync(outPath, `${JSON.stringify(entry, null, 2)}\n`, {
      encoding: 'utf8',
      flag: args.overwrite ? 'w' : 'wx',
    })
  } catch (err) {
    if (err && typeof err === 'object' && err.code === 'EEXIST') {
      throw new Error(`Release entry already exists at ${outPath} (pass --overwrite to replace)`)
    }
    throw err
  }
  console.log(`Wrote release entry: ${outPath}`)
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    main()
  } catch (err) {
    console.error(`create-release: ${err instanceof Error ? err.message : err}`)
    process.exit(1)
  }
}
