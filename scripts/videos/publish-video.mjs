#!/usr/bin/env node
/**
 * Upload versioned Ad Studio walkthrough video assets to Cloudflare R2 (and
 * automatically to the dedicated Ad Studio YouTube channel when YouTube OAuth
 * env vars are present), then write catalog metadata (`frontend/src/content/videos/<id>.json`)
 * plus same-origin WebVTT captions (`frontend/public/videos/<id>.vtt`).
 *
 * Usage:
 *   node scripts/videos/publish-video.mjs \
 *     --storyboard scripts/videos/storyboards/<id>.json \
 *     --manifest <recording-dir>/recording-manifest.json \
 *     [--version 1] [--dry-run] [--skip-youtube] [--privacy public|unlisted]
 */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { putR2Object } from './lib/r2-s3.mjs'
import { hasYouTubeCredentials, publishToYouTube } from './lib/youtube-api.mjs'
import {
  VIDEO_CAPTIONS_PUBLIC_DIR,
  VIDEO_CATALOG_DIR,
  buildCatalogEntryFromAllowlist,
  buildR2VideoAssetKeys,
  buildR2VideoAssetUrls,
  extractTranscriptExcerptFromVtt,
  validateVideoEntry,
} from './lib/video-schema.mjs'

function parseArgs(argv) {
  const get = (flag) => {
    const idx = argv.indexOf(flag)
    return idx !== -1 ? argv[idx + 1] : null
  }
  return {
    storyboardPath: get('--storyboard'),
    manifestPath: get('--manifest'),
    versionArg: get('--version'),
    publicBaseUrl: get('--public-base-url') ?? process.env.R2_PUBLIC_BASE_URL ?? 'https://videos.theleadrouter.com',
    dryRun: argv.includes('--dry-run'),
    skipYouTube: argv.includes('--skip-youtube'),
    privacy: get('--privacy') ?? 'public',
  }
}

function readExistingCatalogJson(filePath) {
  try {
    return JSON.parse(readFileSync(filePath, 'utf8'))
  } catch (err) {
    if (err && typeof err === 'object' && err.code === 'ENOENT') return null
    throw err
  }
}

export async function uploadVideoAssetsToR2({ videoId, version, artifacts, publicBaseUrl, env = process.env }) {
  const accountId = env.R2_ACCOUNT_ID
  const accessKeyId = env.R2_ACCESS_KEY_ID
  const secretAccessKey = env.R2_SECRET_ACCESS_KEY
  const bucket = env.R2_BUCKET

  if (!accountId || !accessKeyId || !secretAccessKey || !bucket) {
    throw new Error('Missing R2 env vars (R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET)')
  }

  const urls = buildR2VideoAssetUrls(publicBaseUrl, videoId, version)
  const keys = buildR2VideoAssetKeys(videoId, version)
  const uploads = [
    { key: keys.videoKey, file: artifacts.videoPath, contentType: 'video/mp4' },
    { key: keys.posterKey, file: artifacts.posterPath, contentType: 'image/jpeg' },
    { key: keys.captionsKey, file: artifacts.captionsPath, contentType: 'text/vtt; charset=utf-8' },
    ...(artifacts.thumbPath && existsSync(artifacts.thumbPath)
      ? [{ key: keys.thumbnailKey, file: artifacts.thumbPath, contentType: 'image/jpeg' }]
      : []),
  ]

  for (const item of uploads) {
    await putR2Object({
      accountId,
      accessKeyId,
      secretAccessKey,
      bucket,
      key: item.key,
      body: readFileSync(item.file),
      contentType: item.contentType,
    })
  }

  return urls
}

async function main() {
  const args = parseArgs(process.argv.slice(2))
  if (!args.storyboardPath) throw new Error('--storyboard <path.json> is required')
  if (!args.manifestPath) throw new Error('--manifest <recording-manifest.json> is required')

  const root = process.cwd()
  const storyboard = JSON.parse(readFileSync(resolve(root, args.storyboardPath), 'utf8'))
  const manifest = JSON.parse(readFileSync(resolve(root, args.manifestPath), 'utf8'))

  if (!manifest.publishable && !args.dryRun) {
    throw new Error(`Recording "${manifest.id}" used dry-run TTS and is marked publishable: false`)
  }

  const catalogDir = resolve(root, VIDEO_CATALOG_DIR)
  const captionsDir = resolve(root, VIDEO_CAPTIONS_PUBLIC_DIR)
  mkdirSync(catalogDir, { recursive: true })
  mkdirSync(captionsDir, { recursive: true })

  const existingPath = join(catalogDir, `${storyboard.id}.json`)
  const existing = readExistingCatalogJson(existingPath)
  const nextVersion = args.versionArg
    ? Number(args.versionArg)
    : existing?.r2Version
      ? existing.r2Version + 1
      : 1

  const urls = args.dryRun
    ? buildR2VideoAssetUrls(args.publicBaseUrl, storyboard.id, nextVersion)
    : await uploadVideoAssetsToR2({
        videoId: storyboard.id,
        version: nextVersion,
        artifacts: manifest.artifacts,
        publicBaseUrl: args.publicBaseUrl,
      })

  const vttText = readFileSync(manifest.artifacts.captionsPath, 'utf8')
  const localCaptionsFile = join(captionsDir, `${storyboard.id}.vtt`)
  writeFileSync(localCaptionsFile, vttText, 'utf8')

  let youtubeVideoId = existing?.youtubeVideoId ?? null
  let youtubeUrl = existing?.youtubeUrl ?? null

  const draftEntry = buildCatalogEntryFromAllowlist({
    ...storyboard,
    durationSec: manifest.durationSec,
    chapters: manifest.chapters,
    transcriptExcerpt: extractTranscriptExcerptFromVtt(vttText),
    videoUrl: urls.videoUrl,
    posterUrl: urls.posterUrl,
    captionsUrl: urls.captionsUrl,
    localCaptionsPath: `/videos/${storyboard.id}.vtt`,
    thumbnailUrl: urls.thumbnailUrl,
    r2Version: nextVersion,
    youtubeVideoId,
    youtubeUrl,
    recordedAt: manifest.recordedAt,
    narrationHash: manifest.narrationHash,
    storyboardHash: manifest.storyboardHash,
    visitedRoutes: manifest.visitedRoutes,
    scriptPath: manifest.scriptPath,
  })

  if (!args.dryRun && !args.skipYouTube && hasYouTubeCredentials(process.env)) {
    const yt = await publishToYouTube({
      entry: draftEntry,
      artifacts: manifest.artifacts,
      oldVideoId: existing?.youtubeVideoId ?? null,
      privacyStatus: args.privacy,
      env: process.env,
    })
    youtubeVideoId = yt.youtubeVideoId
    youtubeUrl = yt.youtubeUrl
    draftEntry.youtubeVideoId = youtubeVideoId
    draftEntry.youtubeUrl = youtubeUrl
    console.log(`Published ${storyboard.id} -> YouTube ${youtubeUrl} (${yt.playlistsAdded.length} playlists)`)
  } else if (!args.dryRun && !args.skipYouTube) {
    console.log('Skipping YouTube upload (YOUTUBE_CLIENT_ID / YOUTUBE_CLIENT_SECRET / YOUTUBE_REFRESH_TOKEN not set).')
  }

  const errors = validateVideoEntry(draftEntry, `${storyboard.id}.json`)
  if (errors.length > 0) {
    throw new Error(`Catalog entry validation failed:\n${errors.join('\n')}`)
  }

  writeFileSync(existingPath, `${JSON.stringify(draftEntry, null, 2)}\n`, 'utf8')
  console.log(`Published ${storyboard.id} v${nextVersion} -> ${urls.videoUrl}`)
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch((err) => {
    console.error(`publish-video: ${err instanceof Error ? err.message : err}`)
    process.exit(1)
  })
}
