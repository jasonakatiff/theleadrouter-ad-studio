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

const README_START_MARKER = '<!-- AD_STUDIO_YOUTUBE_START -->'
const README_END_MARKER = '<!-- AD_STUDIO_YOUTUBE_END -->'

function resolveChannelUrl(channel) {
  if (channel?.customUrl) {
    const handle = channel.customUrl.startsWith('@') ? channel.customUrl : `@${channel.customUrl}`
    return `https://www.youtube.com/${handle}`
  }
  return channel?.id ? `https://www.youtube.com/channel/${channel.id}` : null
}

function buildReadmeVideoMarkdown(channelMeta, entries) {
  const channelLine = channelMeta?.url
    ? `Subscribe on the **[${channelMeta.title || 'Ad Studio'} YouTube channel](${channelMeta.url})** for walkthroughs and every new feature release.`
    : 'Watch short guided walkthroughs and feature releases below (YouTube channel links update automatically once published).'

  const ordered = [...entries].sort((a, b) => {
    if (a.series === 'feature' && b.series !== 'feature') return -1
    if (b.series === 'feature' && a.series !== 'feature') return 1
    return (a.episode ?? 999) - (b.episode ?? 999) || String(b.recordedAt ?? '').localeCompare(String(a.recordedAt ?? ''))
  })

  const rows = []
  for (let i = 0; i < ordered.length; i += 2) {
    const pair = ordered.slice(i, i + 2)
    const cells = pair.map((v) => {
      const watchHref = v.youtubeUrl || v.videoUrl
      const thumb = v.thumbnailUrl || v.posterUrl
      const cta = v.youtubeUrl ? 'Watch on YouTube' : 'Watch video'
      return `<a href="${watchHref}"><img src="${thumb}" alt="${v.title}" width="420" /></a><br><strong><a href="${watchHref}">${v.title}</a></strong><br><em>${cta}</em>`
    })
    while (cells.length < 2) cells.push('')
    rows.push(`| ${cells[0]} | ${cells[1]} |`)
  }

  return [
    README_START_MARKER,
    channelLine,
    '',
    '| | |',
    '| :---: | :---: |',
    ...rows,
    README_END_MARKER,
  ].join('\n')
}

function syncReadmeVideosSection(root, channelMeta, entries) {
  const readmePath = resolve(root, 'README.md')
  const raw = readFileSync(readmePath, 'utf8')
  const startIdx = raw.indexOf(README_START_MARKER)
  const endIdx = raw.indexOf(README_END_MARKER)
  if (startIdx === -1 || endIdx === -1 || endIdx < startIdx) return false
  const block = buildReadmeVideoMarkdown(channelMeta, entries)
  const updated = `${raw.slice(0, startIdx)}${block}${raw.slice(endIdx + README_END_MARKER.length)}`
  writeFileSync(readmePath, updated, 'utf8')
  return true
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

  const root = process.cwd()
  const catalogDir = resolve(root, VIDEO_CATALOG_DIR)
  const channelMeta = {
    channelId: channel.id,
    title: channel.title || 'Ad Studio',
    handle: channel.customUrl || null,
    url: resolveChannelUrl(channel),
  }
  writeFileSync(join(catalogDir, 'channel.json'), `${JSON.stringify(channelMeta, null, 2)}\n`, 'utf8')
  console.log(`Updated frontend/src/content/videos/channel.json -> ${channelMeta.url}`)

  if (!args.publishAll) return

  const files = readdirSync(catalogDir)
    .filter((name) => name.endsWith('.json') && name !== 'channel.json')
    .sort()

  const envWithPlaylists = {
    ...process.env,
    YOUTUBE_PLAYLIST_MAP: JSON.stringify(playlistMap),
  }

  const allEntries = []
  for (const file of files) {
    const entryPath = join(catalogDir, file)
    const entry = JSON.parse(readFileSync(entryPath, 'utf8'))
    if (args.onlyId && entry.id !== args.onlyId) {
      allEntries.push(entry)
      continue
    }
    if (entry.youtubeVideoId) {
      console.log(`Skipping ${entry.id}: already linked to ${entry.youtubeUrl}`)
      allEntries.push(entry)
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
    allEntries.push(entry)
    console.log(`Linked ${entry.id} -> ${published.youtubeUrl} (${published.playlistsAdded.length} playlists)`)
  }

  if (syncReadmeVideosSection(root, channelMeta, allEntries)) {
    console.log('Synced README.md Video Walkthroughs section with live YouTube channel & video links.')
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch((err) => {
    console.error(`bootstrap-youtube-channel: ${err instanceof Error ? err.message : err}`)
    process.exit(1)
  })
}
