import assert from 'node:assert/strict'
import test from 'node:test'
import {
  AD_STUDIO_DEFAULT_PLAYLISTS,
  ensureChannelPlaylists,
  publishToYouTube,
  resolveYouTubePlaylistsForEntry,
} from './lib/youtube-api.mjs'

test('resolveYouTubePlaylistsForEntry maps onboarding, feature, agents, and analytics videos cleanly', () => {
  const map = {
    'start-here': 'PL_START',
    'feature-releases': 'PL_REL',
    agents: 'PL_AGENTS',
    analytics: 'PL_ANALYTICS',
  }
  assert.deepEqual(
    resolveYouTubePlaylistsForEntry({ series: 'onboarding', topic: 'agents' }, map),
    ['PL_START', 'PL_AGENTS'],
  )
  assert.deepEqual(
    resolveYouTubePlaylistsForEntry({ series: 'feature', topic: 'onboarding' }, map),
    ['PL_REL'],
  )
  assert.deepEqual(
    resolveYouTubePlaylistsForEntry({ series: 'onboarding', topic: 'setup' }, map),
    ['PL_START', 'PL_ANALYTICS'],
  )
})

test('ensureChannelPlaylists reuses existing playlists and creates missing ones idempotently', async () => {
  const calls = []
  const fakeFetch = async (url, init = {}) => {
    calls.push({ url, method: init.method ?? 'GET' })
    if (url.includes('/playlists?part=snippet&mine=true')) {
      return new Response(
        JSON.stringify({
          items: [{ id: 'PL_EXISTING_1', snippet: { title: AD_STUDIO_DEFAULT_PLAYLISTS[0].title } }],
        }),
        { status: 200 },
      )
    }
    if (url.includes('/playlists?part=snippet,status') && init.method === 'POST') {
      const body = JSON.parse(init.body)
      return new Response(JSON.stringify({ id: `PL_NEW_${calls.length}`, snippet: body.snippet }), {
        status: 200,
      })
    }
    throw new Error(`Unexpected fetch: ${url}`)
  }

  const res = await ensureChannelPlaylists({ accessToken: 'tok', fetchImpl: fakeFetch })
  assert.equal(res.playlistMap['start-here'], 'PL_EXISTING_1')
  assert.equal(res.created.length, AD_STUDIO_DEFAULT_PLAYLISTS.length - 1)
})

test('publishToYouTube uploads MP4, thumbnail, captions, and assigns playlists', async () => {
  const calls = []
  const fakeFetch = async (url, init = {}) => {
    calls.push({ url, method: init.method ?? 'GET' })
    if (url === 'https://oauth2.googleapis.com/token') {
      return new Response(JSON.stringify({ access_token: 'yt_access_tok' }), { status: 200 })
    }
    if (url.includes('/upload/youtube/v3/videos?uploadType=resumable')) {
      return new Response('', {
        status: 200,
        headers: { location: 'https://upload.example/resumable-session' },
      })
    }
    if (url === 'https://upload.example/resumable-session') {
      return new Response(JSON.stringify({ id: 'YT_NEW_123' }), { status: 200 })
    }
    if (url.includes('/thumbnails/set?videoId=YT_NEW_123')) {
      return new Response(JSON.stringify({ items: [] }), { status: 200 })
    }
    if (url.includes('/captions?uploadType=multipart')) {
      return new Response(JSON.stringify({ id: 'CAP_1' }), { status: 200 })
    }
    if (url.includes('/playlistItems?part=snippet')) {
      return new Response(JSON.stringify({ id: 'PLI_1' }), { status: 200 })
    }
    throw new Error(`Unexpected fetch: ${url}`)
  }

  const result = await publishToYouTube({
    entry: {
      id: 'release-sample',
      series: 'feature',
      format: 'landscape',
      topic: 'onboarding',
      title: 'New Feature Release',
      youtubeTitle: 'New Feature Release | Ad Studio',
      summary: 'A concise feature release demo.',
      chapters: [{ timeSec: 0, label: 'Overview' }],
      tags: ['ad studio', 'ai marketing agents'],
    },
    artifacts: {
      videoBytes: new Uint8Array([1, 2, 3, 4]),
      thumbBytes: new Uint8Array([5, 6, 7]),
      captionsText: 'WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nHello Ad Studio.\n',
    },
    env: {
      YOUTUBE_CLIENT_ID: 'cid',
      YOUTUBE_CLIENT_SECRET: 'csec',
      YOUTUBE_REFRESH_TOKEN: 'rtok',
      YOUTUBE_PLAYLIST_MAP: JSON.stringify({ 'feature-releases': 'PL_REL' }),
    },
    fetchImpl: fakeFetch,
  })

  assert.equal(result.youtubeVideoId, 'YT_NEW_123')
  assert.equal(result.youtubeUrl, 'https://youtu.be/YT_NEW_123')
  assert.deepEqual(result.playlistsAdded, ['PL_REL'])
  assert.equal(calls.length, 6)
})
