import { existsSync, readFileSync } from 'node:fs'
import {
  buildYouTubeDescription,
  buildYouTubeTitle,
  normalizeYouTubeTags,
  validateYouTubeMetadata,
} from './video-schema.mjs'

export const AD_STUDIO_DEFAULT_PLAYLISTS = [
  {
    key: 'start-here',
    title: 'Start Here — Ad Studio Walkthroughs',
    description:
      'Quick-start walkthroughs showing how human media buyers and AI marketing agents launch, track, and optimize ads together in the open-source Ad Studio workspace.',
  },
  {
    key: 'feature-releases',
    title: 'Ad Studio Feature Releases',
    description:
      'Short feature release demos covering new Ad Studio workflows, creative analytics upgrades, and operator tools.',
  },
  {
    key: 'agents',
    title: 'AI Marketing Agents & Guardrails',
    description:
      'Connect Claude Code and autonomous marketing agents safely with scoped API keys, paused-first launches, and budget guardrails.',
  },
  {
    key: 'analytics',
    title: 'Creative Analytics & Ad Remix',
    description:
      'Track creative DNA, run closed-loop hook pattern analysis, and remix winning ad blueprints across brands.',
  },
]

export function hasYouTubeCredentials(env = process.env) {
  return Boolean(env.YOUTUBE_CLIENT_ID && env.YOUTUBE_CLIENT_SECRET && env.YOUTUBE_REFRESH_TOKEN)
}

export async function fetchYouTubeAccessToken(env = process.env, fetchImpl = fetch) {
  const clientId = env.YOUTUBE_CLIENT_ID
  const clientSecret = env.YOUTUBE_CLIENT_SECRET
  const refreshToken = env.YOUTUBE_REFRESH_TOKEN
  if (!clientId || !clientSecret || !refreshToken) {
    throw new Error(
      'Missing YouTube OAuth env vars (YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN)',
    )
  }
  const res = await fetchImpl('https://oauth2.googleapis.com/token', {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({
      client_id: clientId,
      client_secret: clientSecret,
      refresh_token: refreshToken,
      grant_type: 'refresh_token',
    }),
  })
  if (!res.ok) {
    throw new Error(`YouTube OAuth token refresh failed (${res.status}): ${await res.text()}`)
  }
  const data = await res.json()
  if (!data.access_token) throw new Error('YouTube OAuth response missing access_token')
  return data.access_token
}

export async function getAuthenticatedChannel(accessToken, fetchImpl = fetch) {
  const res = await fetchImpl(
    'https://www.googleapis.com/youtube/v3/channels?part=snippet,statistics&mine=true',
    { headers: { Authorization: `Bearer ${accessToken}` } },
  )
  if (!res.ok) {
    throw new Error(`YouTube channels.list failed (${res.status}): ${await res.text()}`)
  }
  const data = await res.json()
  const ch = data.items?.[0]
  if (!ch) throw new Error('No YouTube channel found for the authorized Google account')
  return {
    id: ch.id,
    title: ch.snippet?.title ?? '',
    customUrl: ch.snippet?.customUrl ?? '',
    description: ch.snippet?.description ?? '',
    videoCount: Number(ch.statistics?.videoCount ?? 0),
    subscriberCount: Number(ch.statistics?.subscriberCount ?? 0),
  }
}

export async function ensureChannelPlaylists({
  accessToken,
  desiredPlaylists = AD_STUDIO_DEFAULT_PLAYLISTS,
  fetchImpl = fetch,
}) {
  const existingByTitle = new Map()
  let pageToken = ''
  do {
    const tokenParam = pageToken ? `&pageToken=${encodeURIComponent(pageToken)}` : ''
    const res = await fetchImpl(
      `https://www.googleapis.com/youtube/v3/playlists?part=snippet&mine=true&maxResults=50${tokenParam}`,
      { headers: { Authorization: `Bearer ${accessToken}` } },
    )
    if (!res.ok) {
      throw new Error(`YouTube playlists.list failed (${res.status}): ${await res.text()}`)
    }
    const data = await res.json()
    for (const item of data.items ?? []) {
      const title = (item.snippet?.title ?? '').trim().toLowerCase()
      if (title && item.id) existingByTitle.set(title, item.id)
    }
    pageToken = data.nextPageToken ?? ''
  } while (pageToken)

  const playlistMap = {}
  const created = []
  for (const pl of desiredPlaylists) {
    const normalized = pl.title.trim().toLowerCase()
    if (existingByTitle.has(normalized)) {
      playlistMap[pl.key] = existingByTitle.get(normalized)
      continue
    }
    const createRes = await fetchImpl(
      'https://www.googleapis.com/youtube/v3/playlists?part=snippet,status',
      {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${accessToken}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          snippet: { title: pl.title, description: pl.description, defaultLanguage: 'en' },
          status: { privacyStatus: 'public' },
        }),
      },
    )
    if (!createRes.ok) {
      throw new Error(`YouTube playlists.insert failed for "${pl.title}" (${createRes.status}): ${await createRes.text()}`)
    }
    const createdItem = await createRes.json()
    playlistMap[pl.key] = createdItem.id
    created.push({ key: pl.key, id: createdItem.id, title: pl.title })
  }

  return { playlistMap, created }
}

export function resolveYouTubePlaylistsForEntry(entry, playlistMap = {}) {
  const ids = []
  const add = (key) => {
    const id = playlistMap?.[key]
    if (typeof id === 'string' && id.trim() && !ids.includes(id)) ids.push(id)
  }
  if (entry?.series === 'onboarding') add('start-here')
  if (entry?.series === 'feature') add('feature-releases')
  if (entry?.topic === 'agents') add('agents')
  if (entry?.topic === 'analytics' || entry?.topic === 'creatives' || entry?.topic === 'setup') {
    add('analytics')
  }
  if (entry?.topic && playlistMap?.[entry.topic]) add(entry.topic)
  return ids
}

export function buildYouTubeRetirementDescription(oldDescription, newYoutubeUrl) {
  const prefix = `Updated version: ${newYoutubeUrl}`
  const cleaned = String(oldDescription ?? '').trim()
  if (cleaned.startsWith(prefix)) return cleaned
  return cleaned ? `${prefix}\n\n${cleaned}` : prefix
}

export async function retireOldYouTubeVideo({
  oldVideoId,
  newYoutubeUrl,
  playlists = [],
  accessToken,
  fetchImpl = fetch,
}) {
  const getRes = await fetchImpl(
    `https://www.googleapis.com/youtube/v3/videos?part=snippet,status&id=${encodeURIComponent(oldVideoId)}`,
    { headers: { Authorization: `Bearer ${accessToken}` } },
  )
  if (!getRes.ok) throw new Error(`YouTube videos.list failed for ${oldVideoId} (${getRes.status})`)
  const getData = await getRes.json()
  const existing = getData.items?.[0]
  if (!existing) throw new Error(`Old YouTube video ${oldVideoId} not found`)

  const playlistItemIds = []
  for (const playlistId of [...new Set(playlists)]) {
    let pageToken = ''
    do {
      const tokenParam = pageToken ? `&pageToken=${encodeURIComponent(pageToken)}` : ''
      const plRes = await fetchImpl(
        `https://www.googleapis.com/youtube/v3/playlistItems?part=id,snippet&playlistId=${encodeURIComponent(playlistId)}&videoId=${encodeURIComponent(oldVideoId)}&maxResults=50${tokenParam}`,
        { headers: { Authorization: `Bearer ${accessToken}` } },
      )
      if (!plRes.ok) {
        throw new Error(`YouTube playlistItems.list failed for playlist ${playlistId} (${plRes.status})`)
      }
      const plData = await plRes.json()
      for (const item of plData.items ?? []) {
        if (item.id) playlistItemIds.push(item.id)
      }
      pageToken = plData.nextPageToken ?? ''
    } while (pageToken)
  }

  const updatedDescription = buildYouTubeRetirementDescription(
    existing.snippet?.description ?? '',
    newYoutubeUrl,
  )

  const updateRes = await fetchImpl('https://www.googleapis.com/youtube/v3/videos?part=snippet,status', {
    method: 'PUT',
    headers: {
      Authorization: `Bearer ${accessToken}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      id: oldVideoId,
      snippet: {
        title: existing.snippet.title,
        categoryId: existing.snippet.categoryId ?? '28',
        description: updatedDescription,
        ...(existing.snippet.tags ? { tags: existing.snippet.tags } : {}),
      },
      status: {
        privacyStatus: 'unlisted',
        selfDeclaredMadeForKids: false,
      },
    }),
  })
  if (!updateRes.ok) {
    throw new Error(`YouTube videos.update (retire) failed (${oldVideoId}, ${updateRes.status})`)
  }

  for (const playlistItemId of playlistItemIds) {
    const delRes = await fetchImpl(
      `https://www.googleapis.com/youtube/v3/playlistItems?id=${encodeURIComponent(playlistItemId)}`,
      { method: 'DELETE', headers: { Authorization: `Bearer ${accessToken}` } },
    )
    if (!delRes.ok) {
      throw new Error(`YouTube playlistItems.delete failed (${playlistItemId}, ${delRes.status})`)
    }
  }

  return { oldVideoId, privacyStatus: 'unlisted', removedPlaylistItems: playlistItemIds.length }
}

export async function publishToYouTube({
  entry,
  artifacts,
  oldVideoId = null,
  privacyStatus = 'public',
  env = process.env,
  fetchImpl = fetch,
}) {
  const description = buildYouTubeDescription(entry)
  const ytMetaErrors = validateYouTubeMetadata(entry, description)
  if (ytMetaErrors.length > 0) {
    throw new Error(`Invalid YouTube metadata for "${entry.id}": ${ytMetaErrors.join('; ')}`)
  }

  const accessToken = await fetchYouTubeAccessToken(env, fetchImpl)
  const playlistMap = env.YOUTUBE_PLAYLIST_MAP ? JSON.parse(env.YOUTUBE_PLAYLIST_MAP) : {}
  const targetPlaylists = resolveYouTubePlaylistsForEntry(entry, playlistMap)

  const ytTitle = buildYouTubeTitle(entry)
  const ytTags = normalizeYouTubeTags(entry.tags)
  const isShort = entry.format === 'short'

  const videoBytes =
    artifacts.videoBytes instanceof Uint8Array
      ? artifacts.videoBytes
      : readFileSync(artifacts.videoPath)

  const initRes = await fetchImpl(
    'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status',
    {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${accessToken}`,
        'Content-Type': 'application/json; charset=UTF-8',
        'X-Upload-Content-Length': String(videoBytes.length),
        'X-Upload-Content-Type': 'video/mp4',
      },
      body: JSON.stringify({
        snippet: {
          title: ytTitle,
          description,
          ...(ytTags.length > 0 ? { tags: ytTags } : {}),
          categoryId: '28',
          defaultLanguage: 'en',
        },
        status: {
          privacyStatus,
          selfDeclaredMadeForKids: false,
        },
      }),
    },
  )
  if (!initRes.ok) {
    throw new Error(`YouTube resumable init failed (${initRes.status}): ${await initRes.text()}`)
  }
  const uploadUrl = initRes.headers.get('location')
  if (!uploadUrl) throw new Error('YouTube resumable init response missing Location header')

  const uploadRes = await fetchImpl(uploadUrl, {
    method: 'PUT',
    headers: {
      Authorization: `Bearer ${accessToken}`,
      'Content-Type': 'video/mp4',
      'Content-Length': String(videoBytes.length),
    },
    body: videoBytes,
  })
  if (!uploadRes.ok) {
    throw new Error(`YouTube MP4 upload failed (${uploadRes.status}): ${await uploadRes.text()}`)
  }
  const uploaded = await uploadRes.json()
  const youtubeVideoId = uploaded.id
  if (!youtubeVideoId) throw new Error('YouTube upload response missing video id')

  const youtubeUrl = `https://youtu.be/${youtubeVideoId}`

  const thumbBytes =
    artifacts.thumbBytes instanceof Uint8Array
      ? artifacts.thumbBytes
      : artifacts.thumbPath && existsSync(artifacts.thumbPath)
        ? readFileSync(artifacts.thumbPath)
        : null

  if (!isShort && thumbBytes) {
    const thumbRes = await fetchImpl(
      `https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId=${encodeURIComponent(youtubeVideoId)}&uploadType=media`,
      {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${accessToken}`,
          'Content-Type': 'image/jpeg',
        },
        body: thumbBytes,
      },
    )
    if (!thumbRes.ok) {
      throw new Error(`YouTube thumbnail upload failed (${thumbRes.status}): ${await thumbRes.text()}`)
    }
  }

  const vttBody =
    typeof artifacts.captionsText === 'string'
      ? artifacts.captionsText
      : artifacts.captionsPath && existsSync(artifacts.captionsPath)
        ? readFileSync(artifacts.captionsPath, 'utf8')
        : null

  if (vttBody) {
    const boundary = `vtt_${Date.now()}`
    const metaPart = JSON.stringify({
      snippet: { videoId: youtubeVideoId, language: 'en', name: 'English', isDraft: false },
    })
    const multipart = [
      `--${boundary}`,
      'Content-Type: application/json; charset=UTF-8',
      '',
      metaPart,
      `--${boundary}`,
      'Content-Type: text/vtt',
      '',
      vttBody,
      `--${boundary}--`,
      '',
    ].join('\r\n')

    const capRes = await fetchImpl(
      'https://www.googleapis.com/upload/youtube/v3/captions?uploadType=multipart&part=snippet',
      {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${accessToken}`,
          'Content-Type': `multipart/related; boundary=${boundary}`,
        },
        body: multipart,
      },
    )
    if (!capRes.ok) {
      throw new Error(`YouTube captions upload failed (${capRes.status}): ${await capRes.text()}`)
    }
  }

  const playlistsAdded = []
  for (const playlistId of targetPlaylists) {
    const plRes = await fetchImpl('https://www.googleapis.com/youtube/v3/playlistItems?part=snippet', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${accessToken}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        snippet: {
          playlistId,
          resourceId: { kind: 'youtube#video', videoId: youtubeVideoId },
        },
      }),
    })
    if (!plRes.ok) {
      throw new Error(`YouTube playlistItems.insert failed (${playlistId}, ${plRes.status})`)
    }
    playlistsAdded.push(playlistId)
  }

  let retired = null
  if (oldVideoId && oldVideoId !== youtubeVideoId) {
    retired = await retireOldYouTubeVideo({
      oldVideoId,
      newYoutubeUrl: youtubeUrl,
      playlists: Object.values(playlistMap).filter((id) => typeof id === 'string' && id.trim()),
      accessToken,
      fetchImpl,
    })
  }

  return { youtubeVideoId, youtubeUrl, playlistsAdded, retired }
}
