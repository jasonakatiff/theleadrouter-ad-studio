import assert from 'node:assert/strict'
import { resolve } from 'node:path'
import test from 'node:test'
import { validateAllReleases } from './create-release.mjs'
import { validateReleaseEntry } from './lib/release-schema.mjs'

const REPO_ROOT = resolve(import.meta.dirname, '..', '..')

test('all committed release and video JSON files pass schema and hygiene checks', () => {
  const result = validateAllReleases(REPO_ROOT)
  assert.deepEqual(result.errors, [])
  assert.ok(result.releaseCount >= 1, 'expected at least one release entry')
  assert.ok(result.videoCount >= 1, 'expected at least one video entry')
})

test('validateReleaseEntry rejects unknown videoId and external primaryLink href', () => {
  const errors = validateReleaseEntry(
    {
      id: '2026-12-24-sample',
      date: '2026-12-24',
      category: 'new',
      title: 'Sample',
      description: 'Sample description',
      audiences: ['admin'],
      videoId: 'missing-video-slug',
      primaryLink: { label: 'Bad link', href: 'https://example.com' },
    },
    '2026-12-24-sample.json',
    { knownVideoIds: new Set(['welcome-01-how-ad-studio-works']) },
  )
  assert.ok(errors.some((msg) => msg.includes('missing-video-slug')))
  assert.ok(errors.some((msg) => msg.includes('primaryLink')))
})
