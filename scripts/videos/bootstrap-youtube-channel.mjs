#!/usr/bin/env node
/**
 * Verify the linked Ad Studio YouTube channel, create its standard playlists,
 * and publish all unlinked Ad Studio catalog videos (`youtubeVideoId: null`)
 * from their live R2 v2 assets directly to YouTube.
 *
 * Usage:
 *   Verify which channel the OAuth token belongs to:
 *     node scripts/videos/bootstrap-youtube-channel.mjs --verify-only
 *
 *   Create standard Ad Studio playlists and print YOUTUBE_PLAYLIST_MAP:
 *     node scripts/videos/bootstrap-youtube-channel.mjs --create-playlists
 *
 *   Create playlists AND publish all catalog videos missing a youtubeVideoId:
 *     node scripts/videos/bootstrap-youtube-channel.mjs --create-playlists --publish-all [--privacy public|unlisted]
 */
import { readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  AD_STUDIO_DEFAULT_PLAYLISTS,
  ensureChannelPlaylists,
  fetchYouTubeAccessToken,
  getAuthenticatedChannel,
  publishToYouTube,
} from './lib/youtube-api.mjs'
import { VIDEO_CATALOG_DIR, validateVideoEntry } from './lib/video-schema.mjs'

function parseArgs(argv) {
  const get = (flag) => {
    const idx = argv.indexOf(flag)
    return idx !== -1 ? argv[idx + 1] : null
  }
  return {
    verifyOnly: argv.includes('--verify-only'),
    createPlaylists: argv.includes('--create-playlists'),
    publishAll: argv.includes('--publish-all'),
    privacy: get('--privacy') ?? 'public',
    onlyId: get('--id'),
  }
}

async function fetchBuffer(url) {
  const res = await fetch(url)
  if (!res.ok) throw new Error(`Failed to fetch ${url} (${res.status})`)
  return new Uint8Array(await res.arrayBuffer())
}

async function fetchText(url) {
  const res = await fetch(url)
  if (!res.ok) throw new Error(`Failed to fetch ${url} (${res.status})`)
  return await res.text()
}

async function main() {
  const args = parseArgs(process.argv.slice(2))
  const accessToken = await fetchYouTubeAccessToken(process.env)
  const channel = await getAuthenticatedChannel(accessToken)
  console.log(
    JSON.stringify(
      {
        channel: {
          id: channel.id,
          title: channel.title,
          handle: channel.customUrl,
          videoCount: channel.videoCount,
          subscriberCount: channel.subscriberCount,
        },
      },
      null,
      2,
    ),
  )

  if (args.verifyOnly) return

  let playlistMap = process.env.YOUTUBE_PLAYLIST_MAP ? JSON.parse(process.env.YOUTUBE_PLAYLIST_MAP) : {}
  if (args.createPlaylists) {
    const ensured = await ensureChannelPlaylists({
      accessToken,
      desiredPlaylists: AD_STUDIO_DEFAULT_PLAYLISTS,
    })
    playlistMap = { ...playlistMap, ...ensured.playlistMap }
    console.log('\nYOUTUBE_PLAYLIST_MAP (save this JSON in your 1Password "Youtube - Ad Studio" item):')
    console.log(JSON.stringify(playlistMap))
  }

  if (!args.publishAll) return

  const root = process.cwd()
  const catalogDir = resolve(root, VIDEO_CATALOG_DIR)
  const files = readdirSync(catalogDir)
    .filter((name) => name.endsWith('.json'))
    .sort()

  const envWithPlaylists = {
    ...process.env,
    YOUTUBE_PLAYLIST_MAP: JSON.stringify(playlistMap),
  }

  for (const file of files) {
    const entryPath = join(catalogDir, file)
    const entry = JSON.parse(readFileSync(entryPath, 'utf8'))
    if (args.onlyId && entry.id !== args.onlyId) continue
    if (entry.youtubeVideoId) {
      console.log(`Skipping ${entry.id}: already linked to ${entry.youtubeUrl}`)
      continue
    }

    console.log(`Publishing ${entry.id} -> YouTube (${args.privacy})...`)
    const videoBytes = await fetchBuffer(entry.videoUrl)
    const thumbBytes = entry.thumbnailUrl ? await fetchBuffer(entry.thumbnailUrl) : null
    const captionsText = entry.captionsUrl ? await fetchText(entry.captionsUrl) : null

    const published = await publishToYouTube({
      entry,
      artifacts: { videoBytes, thumbBytes, captionsText },
      privacyStatus: args.privacy,
      env: envWithPlaylists,
    })

    entry.youtubeVideoId = published.youtubeVideoId
    entry.youtubeUrl = published.youtubeUrl
    const errors = validateVideoEntry(entry, file)
    if (errors.length > 0) {
      throw new Error(`Catalog validation failed after YouTube publish:\n${errors.join('\n')}`)
    }
    writeFileSync(entryPath, `${JSON.stringify(entry, null, 2)}\n`, 'utf8')
    console.log(`Linked ${entry.id} -> ${published.youtubeUrl} (${published.playlistsAdded.length} playlists)`)
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch((err) => {
    console.error(`bootstrap-youtube-channel: ${err instanceof Error ? err.message : err}`)
    process.exit(1)
  })
}
