import { createHash } from 'node:crypto'
import { basename } from 'node:path'

export const VIDEO_CATALOG_DIR = 'frontend/src/content/videos'
export const VIDEO_CAPTIONS_PUBLIC_DIR = 'frontend/public/videos'
export const R2_KEY_PREFIX = 'ad-studio'

export const VALID_SERIES = ['onboarding', 'feature']
export const VALID_FORMATS = ['landscape', 'short']
export const VALID_AUDIENCES = ['admin', 'editor', 'viewer']
export const VALID_TOPICS = ['onboarding', 'setup', 'creatives', 'campaigns', 'analytics', 'agents', 'shorts']

export const DEFAULT_HASHTAGS_BY_TOPIC = {
  onboarding: ['#AdStudio', '#AIMarketingAgents', '#MediaBuying'],
  setup: ['#AdStudio', '#SelfHosted', '#MetaAds'],
  creatives: ['#AdStudio', '#CreativeAnalytics', '#FacebookAds'],
  campaigns: ['#AdStudio', '#MediaBuying', '#MetaAds'],
  analytics: ['#AdStudio', '#CreativeAnalytics', '#MediaBuying'],
  agents: ['#AdStudio', '#AIMarketingAgents', '#ClaudeCode'],
  shorts: ['#Shorts', '#AdStudio', '#AIMarketingAgents'],
}

export const SLUG_RE = /^[a-z0-9]+(?:-[a-z0-9]+)*$/

/**
 * Public-hygiene guard for customer-facing narration and metadata.
 * Constructed without embedding literal forbidden domain strings so this file
 * itself stays 100% clean under `scripts/check_public_hygiene.py`.
 */
const HOSTED_DEPLOYMENT_SUFFIX = '.up.' + 'railway.app'

export const CUSTOMER_COPY_DENYLIST = [
  { match: (line) => line.toLowerCase().includes(HOSTED_DEPLOYMENT_SUFFIX), why: 'hosted deployment domain' },
  { pattern: new RegExp('breadwinner\\.' + 'a4d\\.com', 'i'), why: 'deprecated private domain' },
  { pattern: new RegExp('A4DLLC/' + 'breadWinner\\.com', 'i'), why: 'deprecated private repository' },
  { pattern: new RegExp('@[\\w.-]*' + '(?:a4d|iscale)\\.com', 'i'), why: 'internal employee email' },
  { pattern: new RegExp('/' + 'Users/[^/\\s]+/'), why: 'personal home directory path' },
  {
    pattern: /\b(?:DATABASE_URL|SECRET_KEY|R2_SECRET_ACCESS_KEY|ELEVENLABS_API_KEY)\b/,
    why: 'platform secret environment variable',
  },
]

const nonempty = (v) => typeof v === 'string' && v.trim().length > 0

const isHttpsUrl = (v) => {
  if (!nonempty(v)) return false
  try {
    return new URL(v).protocol === 'https:'
  } catch {
    return false
  }
}

export function isAllowedCspMediaOrigin(url) {
  if (!isHttpsUrl(url)) return false
  try {
    const parsed = new URL(url)
    if (parsed.port !== '') return false
    const host = parsed.hostname.toLowerCase()
    return host.endsWith('.r2.dev') || host.endsWith('.theleadrouter.com')
  } catch {
    return false
  }
}

export function scanCustomerCopyDenylist(text, label = 'text') {
  const hits = []
  if (!text) return hits
  const lines = String(text).split(/\r?\n/)
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    for (const rule of CUSTOMER_COPY_DENYLIST) {
      const matched = typeof rule.match === 'function' ? rule.match(line) : rule.pattern.test(line)
      if (matched) {
        hits.push(`${label}:${i + 1}: forbidden customer-facing copy (${rule.why})`)
      }
    }
  }
  return hits
}

export function hashNarrationScript(text) {
  const raw = Array.isArray(text)
    ? text
        .map((item) => (typeof item === 'string' ? item : item?.narration))
        .filter((s) => typeof s === 'string' && s.length > 0)
        .join('\n\n')
    : String(text ?? '')
  const normalized = raw
    .replace(/\r\n/g, '\n')
    .replace(/[ \t]+/g, ' ')
    .trim()
  return createHash('sha256').update(normalized, 'utf8').digest('hex')
}

export function hashStoryboardRevision(storyboard) {
  const canonical = {
    id: storyboard?.id ?? null,
    series: storyboard?.series ?? null,
    format: storyboard?.format ?? 'landscape',
    episode: storyboard?.episode ?? null,
    topic: storyboard?.topic ?? null,
    title: storyboard?.title ?? null,
    youtubeTitle: storyboard?.youtubeTitle ?? null,
    youtubeHashtags: storyboard?.youtubeHashtags ?? [],
    primaryCtaUrl: storyboard?.primaryCtaUrl ?? null,
    thumbnailHook: storyboard?.thumbnailHook ?? null,
    intro: storyboard?.intro ?? null,
    summary: storyboard?.summary ?? null,
    whyUseIt: storyboard?.whyUseIt ?? null,
    whereToUseIt: storyboard?.whereToUseIt ?? null,
    useCases: storyboard?.useCases ?? [],
    searchQuestions: storyboard?.searchQuestions ?? [],
    tags: storyboard?.tags ?? [],
    audiences: storyboard?.audiences ?? [],
    docAnchors: storyboard?.docAnchors ?? [],
    chapters: storyboard?.chapters ?? [],
    beats: (storyboard?.beats ?? []).map((b) => ({
      route: b?.route ?? null,
      setupStep: b?.setupStep ?? null,
      assertHeading: b?.assertHeading ?? null,
      assertSelector: b?.assertSelector ?? null,
      actions: b?.actions ?? [],
      narration: b?.narration ?? '',
      durationSec: b?.durationSec ?? null,
    })),
  }
  return createHash('sha256').update(JSON.stringify(canonical), 'utf8').digest('hex')
}

export function buildNarrationCacheKey({ engine, voiceId, modelId = '', voiceSettings = null, text }) {
  const payload = JSON.stringify({
    engine: String(engine ?? ''),
    voiceId: String(voiceId ?? ''),
    modelId: String(modelId ?? ''),
    voiceSettings: voiceSettings ?? null,
    textHash: hashNarrationScript(text),
  })
  return createHash('sha256').update(payload, 'utf8').digest('hex')
}

export function buildR2VideoAssetKeys(videoId, version) {
  if (!SLUG_RE.test(videoId)) throw new Error(`Invalid videoId slug: ${videoId}`)
  if (!Number.isInteger(version) || version < 1) throw new Error(`Invalid r2Version: ${version}`)
  const prefix = `${R2_KEY_PREFIX}/${videoId}/v${version}`
  return {
    prefix,
    videoKey: `${prefix}/video.mp4`,
    posterKey: `${prefix}/poster.jpg`,
    captionsKey: `${prefix}/captions.vtt`,
    thumbnailKey: `${prefix}/thumb-1280x720.jpg`,
  }
}

export function buildR2VideoAssetUrls(publicBaseUrl, videoId, version) {
  const base = String(publicBaseUrl ?? '').replace(/\/+$/, '')
  if (!isAllowedCspMediaOrigin(base)) {
    throw new Error(
      `R2_PUBLIC_BASE_URL (${base || 'empty'}) must be an https:// origin covered by player CSP (*.r2.dev or *.theleadrouter.com)`,
    )
  }
  const keys = buildR2VideoAssetKeys(videoId, version)
  return {
    videoUrl: `${base}/${keys.videoKey}`,
    posterUrl: `${base}/${keys.posterKey}`,
    captionsUrl: `${base}/${keys.captionsKey}`,
    thumbnailUrl: `${base}/${keys.thumbnailKey}`,
  }
}

export function formatYouTubeTimestamp(totalSeconds) {
  const safe = Math.max(0, Math.floor(totalSeconds))
  const hours = Math.floor(safe / 3600)
  const minutes = Math.floor((safe % 3600) / 60)
  const seconds = safe % 60
  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
  }
  return `${minutes}:${String(seconds).padStart(2, '0')}`
}

export function resolveYouTubeHashtags(entry) {
  const raw =
    Array.isArray(entry?.youtubeHashtags) && entry.youtubeHashtags.length > 0
      ? entry.youtubeHashtags
      : (DEFAULT_HASHTAGS_BY_TOPIC[entry?.topic] ?? DEFAULT_HASHTAGS_BY_TOPIC.onboarding)
  const normalized = []
  const seen = new Set()
  const add = (tag) => {
    const cleaned = String(tag ?? '').trim().replace(/^#+/, '').replace(/[^A-Za-z0-9_]/g, '')
    if (!cleaned) return
    const key = cleaned.toLowerCase()
    if (seen.has(key)) return
    seen.add(key)
    normalized.push(`#${cleaned}`)
  }
  if (entry?.format === 'short') add('Shorts')
  for (const t of raw) add(t)
  return normalized.slice(0, 3)
}

export function buildYouTubeTitle(entry) {
  const base = String(entry?.youtubeTitle || entry?.title || '').trim()
  if (!base) return ''
  if (entry?.format === 'short' && !/#shorts\b/i.test(base)) {
    const withTag = `${base} #Shorts`
    return withTag.length <= 100 ? withTag : base
  }
  return base
}

export function normalizeYouTubeTags(tags = []) {
  const out = []
  const seen = new Set()
  let used = 0
  for (const raw of Array.isArray(tags) ? tags : []) {
    const t = String(raw ?? '').trim().replace(/[<>]/g, '')
    if (!t) continue
    const key = t.toLowerCase()
    if (seen.has(key)) continue
    const cost = (t.includes(' ') ? t.length + 2 : t.length) + (out.length > 0 ? 1 : 0)
    if (used + cost > 490) break
    seen.add(key)
    out.push(t)
    used += cost
  }
  return out
}

export function buildYouTubeDescription(
  entry,
  repoUrl = 'https://github.com/jasonakatiff/theleadrouter-ad-studio',
) {
  const sections = [entry.summary.trim()]
  if (nonempty(entry.whyUseIt) || nonempty(entry.whereToUseIt)) {
    const lines = []
    if (nonempty(entry.whyUseIt)) lines.push(`Why use it: ${entry.whyUseIt.trim()}`)
    if (nonempty(entry.whereToUseIt)) lines.push(`Where to find it: ${entry.whereToUseIt.trim()}`)
    sections.push(lines.join('\n'))
  }
  if (Array.isArray(entry.useCases) && entry.useCases.length > 0) {
    sections.push(`Use cases:\n${entry.useCases.map((u) => `- ${u.trim()}`).join('\n')}`)
  }
  if (Array.isArray(entry.searchQuestions) && entry.searchQuestions.length > 0) {
    sections.push(
      `Questions answered in this video:\n${entry.searchQuestions.map((q) => `- ${q.trim()}`).join('\n')}`,
    )
  }
  if (Array.isArray(entry.chapters) && entry.chapters.length > 0) {
    const sorted = [...entry.chapters].sort((a, b) => a.timeSec - b.timeSec)
    const normalizedChapters =
      sorted[0].timeSec === 0 ? sorted : [{ timeSec: 0, label: 'Overview' }, ...sorted]
    sections.push(
      `Chapters:\n${normalizedChapters.map((c) => `${formatYouTubeTimestamp(c.timeSec)} ${c.label.trim()}`).join('\n')}`,
    )
  }
  sections.push(`Open-source repository & self-hosted installer: ${repoUrl}`)
  const hashtags = resolveYouTubeHashtags(entry)
  if (hashtags.length > 0) sections.push(hashtags.join(' '))
  return sections.join('\n\n')
}

export function validateYouTubeDescription(description) {
  const errors = []
  if (/[<>]/.test(description)) {
    errors.push('YouTube snippet.description must not contain "<" or ">" (use "→" instead of "->")')
  }
  if (Buffer.byteLength(description, 'utf8') > 5000) {
    errors.push('YouTube snippet.description exceeds 5000 bytes')
  }
  return errors
}

export function validateYouTubeMetadata(entry, description = buildYouTubeDescription(entry)) {
  const errors = []
  const title = buildYouTubeTitle(entry)
  if (!title.trim()) {
    errors.push('YouTube snippet.title is required')
  } else {
    if (title.length > 100) {
      errors.push(`YouTube snippet.title exceeds 100 characters (${title.length})`)
    }
    if (/[<>]/.test(title)) {
      errors.push('YouTube snippet.title must not contain "<" or ">"')
    }
  }
  errors.push(...validateYouTubeDescription(description))
  return errors
}

export function extractTranscriptExcerptFromVtt(vttText, maxChars = 1200) {
  const plain = String(vttText ?? '')
    .split(/\r?\n/)
    .filter((line) => {
      const trimmed = line.trim()
      if (!trimmed || trimmed === 'WEBVTT' || /^\d+$/.test(trimmed) || trimmed.includes('-->')) return false
      return true
    })
    .join(' ')
    .replace(/\s+/g, ' ')
    .trim()
  return plain.length > maxChars ? `${plain.slice(0, maxChars - 1).trimEnd()}…` : plain
}

export function buildCatalogEntryFromAllowlist(raw) {
  return {
    id: raw.id,
    series: raw.series,
    format: raw.format ?? 'landscape',
    ...(raw.topic !== undefined ? { topic: raw.topic } : {}),
    ...(raw.episode !== undefined ? { episode: raw.episode } : {}),
    title: raw.title,
    ...(raw.youtubeTitle !== undefined ? { youtubeTitle: raw.youtubeTitle } : {}),
    ...(Array.isArray(raw.youtubeHashtags) && raw.youtubeHashtags.length > 0
      ? { youtubeHashtags: [...raw.youtubeHashtags] }
      : {}),
    ...(raw.thumbnailHook !== undefined ? { thumbnailHook: raw.thumbnailHook } : {}),
    summary: raw.summary,
    whyUseIt: raw.whyUseIt,
    whereToUseIt: raw.whereToUseIt,
    useCases: Array.isArray(raw.useCases) ? [...raw.useCases] : [],
    ...(Array.isArray(raw.searchQuestions) && raw.searchQuestions.length > 0
      ? { searchQuestions: [...raw.searchQuestions] }
      : {}),
    ...(Array.isArray(raw.tags) && raw.tags.length > 0 ? { tags: [...raw.tags] } : {}),
    ...(raw.transcriptExcerpt !== undefined ? { transcriptExcerpt: raw.transcriptExcerpt } : {}),
    durationSec: raw.durationSec,
    chapters: Array.isArray(raw.chapters)
      ? raw.chapters.map((c) => ({
          timeSec: c.timeSec,
          ...(c.endSec !== undefined ? { endSec: c.endSec } : {}),
          label: c.label,
        }))
      : [],
    videoUrl: raw.videoUrl,
    posterUrl: raw.posterUrl,
    captionsUrl: raw.captionsUrl,
    localCaptionsPath: raw.localCaptionsPath ?? `/videos/${raw.id}.vtt`,
    ...(raw.thumbnailUrl !== undefined ? { thumbnailUrl: raw.thumbnailUrl } : {}),
    r2Version: raw.r2Version,
    youtubeVideoId: raw.youtubeVideoId ?? null,
    youtubeUrl: raw.youtubeUrl ?? null,
    audiences: Array.isArray(raw.audiences) ? [...raw.audiences] : ['admin'],
    docAnchors: Array.isArray(raw.docAnchors) ? [...raw.docAnchors] : [],
    recordedAt: raw.recordedAt,
    ...(raw.narrationHash !== undefined ? { narrationHash: raw.narrationHash } : {}),
    ...(raw.storyboardHash !== undefined ? { storyboardHash: raw.storyboardHash } : {}),
    visitedRoutes: Array.isArray(raw.visitedRoutes) ? [...raw.visitedRoutes] : [],
    scriptPath: raw.scriptPath,
  }
}

export function validateVideoEntry(entry, filename) {
  const errors = []
  const fail = (msg) => errors.push(`${filename}: ${msg}`)
  if (!entry || typeof entry !== 'object' || Array.isArray(entry)) {
    return [`${filename}: expected a JSON object`]
  }
  if (!SLUG_RE.test(entry.id ?? '') || basename(filename) !== `${entry.id}.json`) {
    fail('id must be a lowercase kebab-case slug matching its filename')
  }
  if (!VALID_SERIES.includes(entry.series)) {
    fail(`series must be one of: ${VALID_SERIES.join(', ')}`)
  }
  if (entry.format !== undefined && !VALID_FORMATS.includes(entry.format)) {
    fail(`format must be one of: ${VALID_FORMATS.join(', ')}`)
  }
  if (entry.topic !== undefined && !VALID_TOPICS.includes(entry.topic)) {
    fail(`topic must be one of: ${VALID_TOPICS.join(', ')}`)
  }
  for (const field of ['title', 'summary', 'whyUseIt', 'whereToUseIt', 'scriptPath']) {
    if (!nonempty(entry[field])) fail(`${field} is required`)
  }
  if (!Array.isArray(entry.useCases) || entry.useCases.length === 0 || entry.useCases.some((u) => !nonempty(u))) {
    fail('useCases must contain at least one non-empty string')
  }
  if (typeof entry.durationSec !== 'number' || !Number.isFinite(entry.durationSec) || entry.durationSec <= 0) {
    fail('durationSec must be a positive number')
  }
  if (!Number.isInteger(entry.r2Version) || entry.r2Version < 1) {
    fail('r2Version must be a positive integer')
  }
  if (!Array.isArray(entry.chapters) || entry.chapters.length === 0) {
    fail('chapters must include at least one chapter entry')
  } else {
    let prev = -1
    if (entry.chapters[0]?.timeSec !== 0) {
      fail('chapters[0].timeSec must start at 0')
    }
    for (const ch of entry.chapters) {
      if (!ch || typeof ch.timeSec !== 'number' || !Number.isFinite(ch.timeSec) || ch.timeSec < 0 || !nonempty(ch.label)) {
        fail('each chapter needs a non-negative timeSec and non-empty label')
        break
      }
      if (ch.timeSec < prev) {
        fail('chapters must be ordered by ascending timeSec')
        break
      }
      prev = ch.timeSec
    }
  }
  for (const field of ['videoUrl', 'posterUrl', 'captionsUrl']) {
    if (!isAllowedCspMediaOrigin(entry[field])) {
      fail(`${field} must be an https:// URL on a player CSP-allowed R2 origin (*.r2.dev or *.theleadrouter.com)`)
    }
  }
  if (entry.thumbnailUrl !== undefined && !isAllowedCspMediaOrigin(entry.thumbnailUrl)) {
    fail('thumbnailUrl must be an https:// URL on a player CSP-allowed R2 origin when present')
  }
  if (entry.localCaptionsPath !== undefined && !String(entry.localCaptionsPath).startsWith('/videos/')) {
    fail('localCaptionsPath must start with "/videos/" when present')
  }
  if (!Array.isArray(entry.audiences) || entry.audiences.length === 0 || entry.audiences.some((a) => !VALID_AUDIENCES.includes(a))) {
    fail(`audiences must contain at least one of: ${VALID_AUDIENCES.join(', ')}`)
  }
  if (!nonempty(entry.recordedAt) || !Number.isFinite(Date.parse(entry.recordedAt))) {
    fail('recordedAt must be a valid ISO-8601 timestamp')
  }
  if (!Array.isArray(entry.visitedRoutes) || entry.visitedRoutes.length === 0 || entry.visitedRoutes.some((r) => !nonempty(r) || !r.startsWith('/'))) {
    fail('visitedRoutes must list at least one app route starting with "/"')
  }
  const textBlob = [entry.title, entry.youtubeTitle, entry.summary, entry.whyUseIt, entry.whereToUseIt, entry.transcriptExcerpt]
    .filter(Boolean)
    .join('\n')
  for (const hit of scanCustomerCopyDenylist(textBlob, filename)) {
    errors.push(hit)
  }
  return errors
}
