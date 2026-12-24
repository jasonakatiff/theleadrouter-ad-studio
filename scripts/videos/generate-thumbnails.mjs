#!/usr/bin/env node
/**
 * Generate high-contrast 1280x720 branded thumbnails from canonical storyboards.
 *
 * Usage:
 *   node scripts/videos/generate-thumbnails.mjs --out-dir <dir> [--id <video-slug>] [--preview-map <json>]
 */
import { existsSync, mkdirSync, readdirSync, readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { renderYouTubeThumbnailJpg } from './lib/branded-motion.mjs'

function parseArgs(argv) {
  const get = (flag) => {
    const idx = argv.indexOf(flag)
    return idx !== -1 ? argv[idx + 1] : null
  }
  return {
    outDir: get('--out-dir'),
    onlyId: get('--id'),
    previewMapPath: get('--preview-map'),
    storyboardsDir: get('--storyboards-dir') ?? 'scripts/videos/storyboards',
  }
}

function main() {
  const args = parseArgs(process.argv.slice(2))
  if (!args.outDir) {
    throw new Error('--out-dir <dir> is required')
  }
  const root = process.cwd()
  const storyboardsDir = resolve(root, args.storyboardsDir)
  const outDir = resolve(root, args.outDir)
  mkdirSync(outDir, { recursive: true })

  const previewMap =
    args.previewMapPath && existsSync(resolve(root, args.previewMapPath))
      ? JSON.parse(readFileSync(resolve(root, args.previewMapPath), 'utf8'))
      : {}

  const files = readdirSync(storyboardsDir)
    .filter((f) => f.endsWith('.json'))
    .sort()

  const rendered = []
  for (const file of files) {
    const sb = JSON.parse(readFileSync(join(storyboardsDir, file), 'utf8'))
    if (args.onlyId && sb.id !== args.onlyId) continue
    if (sb.format === 'short') continue
    const hook = sb.thumbnailHook ?? {}
    const badge =
      hook.badge ??
      (typeof sb.episode === 'number'
        ? `EPISODE ${String(sb.episode).padStart(2, '0')}`
        : String(sb.topic ?? 'WALKTHROUGH').toUpperCase())
    const outJpgPath = join(outDir, `${sb.id}-thumb-1280x720.jpg`)
    renderYouTubeThumbnailJpg({
      badge,
      headline: hook.headline ?? sb.title,
      highlight: hook.highlight ?? '',
      subheadline: hook.subheadline ?? '',
      previewImagePath: previewMap[sb.id] ?? null,
      chips: (sb.chapters ?? []).slice(0, 3).map((c) => c.label),
      outJpgPath,
    })
    rendered.push({ id: sb.id, outJpgPath })
    console.log(`Thumbnail generated -> ${outJpgPath}`)
  }
  console.log(`Done: ${rendered.length} thumbnail(s).`)
}

main()
