import { basename } from 'node:path'
import { SLUG_RE, VALID_AUDIENCES, scanCustomerCopyDenylist } from './video-schema.mjs'

export const RELEASE_CONTENT_DIR = 'frontend/src/content/releases'
export const VALID_RELEASE_CATEGORIES = ['new', 'improved', 'fixed']
export const DATE_RE = /^\d{4}-\d{2}-\d{2}$/

const nonempty = (v) => typeof v === 'string' && v.trim().length > 0

function isInternalHref(href) {
  return nonempty(href) && href.startsWith('/') && !href.startsWith('//')
}

export function validateReleaseEntry(entry, filename, { knownVideoIds = null } = {}) {
  const errors = []
  const fail = (msg) => errors.push(`${filename}: ${msg}`)

  if (!entry || typeof entry !== 'object' || Array.isArray(entry)) {
    return [`${filename}: expected a JSON object`]
  }

  if (!SLUG_RE.test(entry.id ?? '') || basename(filename) !== `${entry.id}.json`) {
    fail('id must be a lowercase kebab-case slug matching its filename')
  }

  if (!DATE_RE.test(entry.date ?? '') || !Number.isFinite(Date.parse(`${entry.date}T12:00:00Z`))) {
    fail('date must be a valid YYYY-MM-DD date')
  }

  if (!VALID_RELEASE_CATEGORIES.includes(entry.category)) {
    fail(`category must be one of: ${VALID_RELEASE_CATEGORIES.join(', ')}`)
  }

  if (!nonempty(entry.title)) fail('title is required')
  if (!nonempty(entry.description)) fail('description is required')

  if (entry.highlight !== undefined && typeof entry.highlight !== 'boolean') {
    fail('highlight must be a boolean when provided')
  }

  if (entry.details !== undefined) {
    if (!Array.isArray(entry.details) || entry.details.some((item) => !nonempty(item))) {
      fail('details must be an array of non-empty strings')
    }
  }

  if (
    !Array.isArray(entry.audiences) ||
    entry.audiences.length === 0 ||
    entry.audiences.some((a) => !VALID_AUDIENCES.includes(a))
  ) {
    fail(`audiences must contain at least one of: ${VALID_AUDIENCES.join(', ')}`)
  }

  if (entry.videoId !== undefined && entry.videoId !== null) {
    if (!SLUG_RE.test(entry.videoId)) {
      fail('videoId must be a valid kebab-case video slug')
    } else if (knownVideoIds && !knownVideoIds.has(entry.videoId)) {
      fail(`videoId "${entry.videoId}" does not match any published video in frontend/src/content/videos/`)
    }
  }

  if (entry.primaryLink !== undefined && entry.primaryLink !== null) {
    if (!nonempty(entry.primaryLink.label) || !isInternalHref(entry.primaryLink.href)) {
      fail('primaryLink must have a non-empty label and an internal href starting with "/"')
    }
  }

  if (entry.links !== undefined) {
    if (
      !Array.isArray(entry.links) ||
      entry.links.some((link) => !link || !nonempty(link.label) || !isInternalHref(link.href))
    ) {
      fail('links must be an array of { label, href } objects with internal "/" hrefs')
    }
  }

  const textBlob = [
    entry.title,
    entry.description,
    ...(Array.isArray(entry.details) ? entry.details : []),
    entry.primaryLink?.label,
    ...(Array.isArray(entry.links) ? entry.links.map((l) => l?.label) : []),
  ]
    .filter(Boolean)
    .join('\n')

  for (const hit of scanCustomerCopyDenylist(textBlob, filename)) {
    errors.push(hit)
  }

  return errors
}
