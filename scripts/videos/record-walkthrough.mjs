#!/usr/bin/env node
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  buildNarrationCacheKey,
  buildYouTubeDescription,
  hashNarrationScript,
  hashStoryboardRevision,
  scanCustomerCopyDenylist,
  validateYouTubeMetadata,
} from './lib/video-schema.mjs'
import {
  SCREEN_STUDIO_RIPPLE_INIT_JS,
  VIEWPORT_HEIGHT,
  VIEWPORT_SCALE,
  VIEWPORT_WIDTH,
  buildTargetBoxEvalJs,
  concatRenderedBeats,
  renderScreenStudioVideo,
} from './lib/screen-studio.mjs'
import {
  DEFAULT_MODEL_ID,
  DEFAULT_OUTRO_TEXT,
  DEFAULT_VOICE_ID,
  DEFAULT_VOICE_SETTINGS,
  concatClipsMp4,
  escapeHtml,
  normalizeTtsPronunciation,
  probeDurationSec,
  renderBrandedIntroMp4,
  renderBrandedOutroMp4,
  renderYouTubeThumbnailJpg,
} from './lib/branded-motion.mjs'

const VALID_CAMERA_STYLES = new Set(['screen-studio', 'zoom-only', 'flat'])
const BEAT_BREATH_SEC = 0.45
const DEFAULT_EDGE_VOICE = 'en-US-AndrewMultilingualNeural'

export function formatBeatBaselineFilename(beatIndex) {
  return `beat-${String(beatIndex).padStart(2, '0')}.png`
}

export function computeMeasuredChapters(
  storyboard,
  measuredBeatDurationsSec,
  { introOffsetSec = 0, totalDurationSec = null } = {},
) {
  const beats = storyboard.beats ?? []
  const declared = storyboard.chapters ?? []
  if (!Array.isArray(measuredBeatDurationsSec) || measuredBeatDurationsSec.length !== beats.length) {
    return declared.map((ch, idx) => ({
      timeSec: idx === 0 ? 0 : Math.round((ch.timeSec ?? 0) + introOffsetSec),
      label: ch.label,
    }))
  }

  const beatStarts = []
  const beatEnds = []
  let cursor = introOffsetSec
  for (let i = 0; i < beats.length; i++) {
    const start = Math.round(cursor)
    cursor += Math.max(0.5, Number(measuredBeatDurationsSec[i] ?? beats[i].durationSec ?? 5))
    beatStarts.push(start)
    beatEnds.push(Math.round(cursor))
  }
  const finalEnd = totalDurationSec ? Math.round(totalDurationSec) : Math.round(cursor)

  if (declared.every((ch) => Number.isInteger(ch.beatIndex) && ch.beatIndex >= 0 && ch.beatIndex < beats.length)) {
    return declared.map((ch, idx) => {
      const start = idx === 0 ? 0 : beatStarts[ch.beatIndex]
      const nextStart = idx + 1 < declared.length ? beatStarts[declared[idx + 1].beatIndex] : finalEnd
      const endSec = Math.max(beatEnds[ch.beatIndex], nextStart)
      return { timeSec: start, endSec, label: ch.label }
    })
  }
  if (declared.length === beats.length) {
    return declared.map((ch, i) => ({
      timeSec: i === 0 ? 0 : beatStarts[i],
      endSec: i + 1 < beats.length ? beatStarts[i + 1] : finalEnd,
      label: ch.label,
    }))
  }
  return declared.map((ch, idx) => ({
    timeSec: idx === 0 ? 0 : Math.round((ch.timeSec ?? 0) + introOffsetSec),
    label: ch.label,
  }))
}

function parseBoxEvalOutput(raw) {
  if (!raw) return null
  const trimmed = String(raw).trim()
  if (!trimmed || trimmed === 'null' || trimmed === 'undefined') return null
  try {
    const first = JSON.parse(trimmed)
    const obj = typeof first === 'string' ? JSON.parse(first) : first
    if (obj && Number.isFinite(Number(obj.x)) && Number.isFinite(Number(obj.y))) {
      return {
        x: Number(obj.x),
        y: Number(obj.y),
        width: Number(obj.width ?? 0),
        height: Number(obj.height ?? 0),
        matchedText: typeof obj.matchedText === 'string' ? obj.matchedText : null,
      }
    }
  } catch {}
  return null
}

function glideCursorAndRecordZoom({
  abSession,
  runBrowser,
  cameraContext,
  selector = null,
  text = null,
  offsetX = 0,
  offsetY = 0,
  zoom = 1.48,
  holdSec = 3.0,
  seed = 42,
}) {
  if (!cameraContext) return
  try {
    const rawBox = runBrowser(abSession, ['eval', buildTargetBoxEvalJs({ selector, text, offsetX, offsetY })])
    const box = parseBoxEvalOutput(rawBox)
    if (!box) return
    const x = Math.max(8, Math.min(VIEWPORT_WIDTH - 8, Math.round(box.x)))
    const y = Math.max(8, Math.min(VIEWPORT_HEIGHT - 8, Math.round(box.y)))
    runBrowser(abSession, [
      'mouse',
      'move',
      String(x),
      String(y),
      '--human',
      '--duration',
      '420',
      '--steps',
      '28',
      '--seed',
      String(seed),
    ])
    const timeSec = Number(Math.max(0, (Date.now() - cameraContext.recStartMs) / 1000).toFixed(3))
    cameraContext.events.push({
      timeSec,
      x,
      y,
      zoom,
      holdSec,
      ...(box.matchedText ? { matchedText: box.matchedText } : {}),
    })
  } catch {}
}

export function executeBeatInBrowser(
  abSession,
  baseUrl,
  beat,
  runBrowser = runAgentBrowser,
  cameraContext = null,
  options = {},
) {
  const base = baseUrl.replace(/\/+$/, '')
  if (!options.skipOpen) {
    runBrowser(abSession, ['open', `${base}${beat.route}`])
    if (beat.assertSelector) {
      runBrowser(abSession, ['wait', beat.assertSelector])
    } else if (beat.assertHeading) {
      runBrowser(abSession, ['wait', '--text', beat.assertHeading])
    }
  }

  if (cameraContext) {
    try {
      runBrowser(abSession, ['eval', SCREEN_STUDIO_RIPPLE_INIT_JS])
    } catch {}
  }

  const actions = beat.actions ?? []
  for (let idx = 0; idx < actions.length; idx++) {
    const action = actions[idx]
    if (cameraContext?.recStartMs && Number.isFinite(Number(action.atSec))) {
      const leadSec =
        action.type === 'focus' ||
        action.type === 'click' ||
        action.type === 'findTextClick' ||
        action.type === 'scrollIntoView'
          ? 0.42
          : 0
      const dueMs = Math.max(0, Math.round((Number(action.atSec) - leadSec) * 1000))
      const waitMs = dueMs - (Date.now() - cameraContext.recStartMs)
      if (waitMs > 40) {
        runBrowser(abSession, ['wait', String(waitMs)])
      }
    }
    const seed = 100 + (cameraContext?.beatIndex ?? 0) * 17 + idx
    if (action.type === 'click') {
      glideCursorAndRecordZoom({
        abSession,
        runBrowser,
        cameraContext,
        selector: action.selector,
        text: action.text ?? null,
        offsetX: action.offsetX ?? 0,
        offsetY: action.offsetY ?? 0,
        zoom: action.zoom ?? 1.52,
        holdSec: action.holdSec ?? 2.8,
        seed,
      })
      runBrowser(abSession, ['click', action.selector])
    } else if (action.type === 'findTextClick') {
      glideCursorAndRecordZoom({
        abSession,
        runBrowser,
        cameraContext,
        text: action.text,
        offsetX: action.offsetX ?? 0,
        offsetY: action.offsetY ?? 0,
        zoom: action.zoom ?? 1.52,
        holdSec: action.holdSec ?? 2.8,
        seed,
      })
      const clickedInMain = runBrowser(abSession, [
        'eval',
        `(() => { const needle = ${JSON.stringify(String(action.text ?? '').replace(/\s+/g, ' ').trim().toLowerCase())}; const root = document.querySelector('main') || document.body; const els = Array.from(root.querySelectorAll('button, [role="tab"], a')); const isVis = (e) => { const r = e.getBoundingClientRect(); const cs = getComputedStyle(e); return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 4 && r.height > 4; }; const exact = els.find((e) => isVis(e) && (e.textContent || '').replace(/\\s+/g, ' ').trim().toLowerCase() === needle); const partial = exact || els.find((e) => isVis(e) && (e.textContent || '').replace(/\\s+/g, ' ').trim().toLowerCase().includes(needle)); if (!partial) return 'MISS'; partial.click(); return 'HIT'; })()`,
      ])
      if (!String(clickedInMain ?? '').includes('HIT')) {
        runBrowser(abSession, ['find', 'text', action.text, 'click'])
      }
    } else if (action.type === 'focus') {
      glideCursorAndRecordZoom({
        abSession,
        runBrowser,
        cameraContext,
        selector: action.selector ?? null,
        text: action.text ?? null,
        offsetX: action.offsetX ?? 0,
        offsetY: action.offsetY ?? 0,
        zoom: action.zoom ?? 1.46,
        holdSec: action.holdSec ?? 3.0,
        seed,
      })
    } else if (action.type === 'scroll') {
      const px = Number(action.pixels ?? 300)
      const dir = action.direction === 'up' ? -px : px
      runBrowser(abSession, [
        'eval',
        `(() => { const m = document.querySelector('.studio-main') || document.scrollingElement || window; m.scrollBy({ top: ${dir}, behavior: 'smooth' }); return true; })()`,
      ])
    } else if (action.type === 'scrollIntoView') {
      runBrowser(abSession, ['scrollintoview', action.selector])
      glideCursorAndRecordZoom({
        abSession,
        runBrowser,
        cameraContext,
        selector: action.selector,
        offsetX: action.offsetX ?? 0,
        offsetY: action.offsetY ?? 0,
        zoom: action.zoom ?? 1.46,
        holdSec: action.holdSec ?? 2.8,
        seed,
      })
    } else if (action.type === 'wait') {
      runBrowser(abSession, ['wait', String(action.ms ?? 800)])
    }
    if (action.waitForSelector) runBrowser(abSession, ['wait', action.waitForSelector])
    if (action.waitForText) runBrowser(abSession, ['wait', '--text', action.waitForText])
  }
}

export function chunkCaptionText(text, maxCharsPerLine = 42, maxLines = 2) {
  const words = String(text ?? '').replace(/\s+/g, ' ').trim().split(' ').filter(Boolean)
  if (!words.length) return []
  const lines = []
  let current = ''
  for (const word of words) {
    if (!current) {
      current = word
    } else if (current.length + 1 + word.length <= maxCharsPerLine) {
      current += ` ${word}`
    } else {
      lines.push(current)
      current = word
    }
  }
  if (current) lines.push(current)
  const cues = []
  for (let i = 0; i < lines.length; i += maxLines) {
    cues.push(lines.slice(i, i + maxLines).join('\n'))
  }
  return cues
}

function formatVttTime(seconds) {
  const msTotal = Math.max(0, Math.round(seconds * 1000))
  const hours = Math.floor(msTotal / 3600000)
  const minutes = Math.floor((msTotal % 3600000) / 60000)
  const secs = Math.floor((msTotal % 60000) / 1000)
  const ms = msTotal % 1000
  return `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:${String(secs).padStart(2, '0')}.${String(ms).padStart(3, '0')}`
}

export function buildWebVttFromBeats(
  beats,
  measuredDurationsSec = null,
  { offsetSec = 0, outroCue = null } = {},
) {
  const lines = ['WEBVTT', '']
  let cursor = Number(offsetSec) || 0
  let cueIndex = 1

  const appendTextWindow = (text, startSec, durationSec) => {
    const chunks = chunkCaptionText(text)
    if (!chunks.length) return
    const totalChars = chunks.reduce((sum, c) => sum + c.length, 0)
    let subCursor = startSec
    for (let j = 0; j < chunks.length; j++) {
      const chunkDur = Math.max(0.4, (durationSec * chunks[j].length) / totalChars)
      const start = formatVttTime(subCursor)
      const end = formatVttTime(j === chunks.length - 1 ? startSec + durationSec : subCursor + chunkDur)
      lines.push(`${cueIndex++}`)
      lines.push(`${start} --> ${end}`)
      lines.push(chunks[j])
      lines.push('')
      subCursor += chunkDur
    }
  }

  for (let i = 0; i < beats.length; i++) {
    const beat = beats[i]
    const duration = Math.max(0.5, Number(measuredDurationsSec?.[i] ?? beat.durationSec ?? 5))
    const text = String(beat.narration ?? '').trim()
    if (text) appendTextWindow(text, cursor, Math.max(0.5, duration - 0.2))
    cursor += duration
  }

  if (outroCue && outroCue.text) {
    appendTextWindow(outroCue.text, cursor + (outroCue.delaySec ?? 0.45), outroCue.durationSec ?? 4.0)
  }

  return lines.join('\n')
}

export function computeContactSheetTimestamps(totalDurationSec, frameCount = 6) {
  const safeDur = Math.max(1, Number(totalDurationSec))
  if (frameCount <= 1) return [Number((safeDur * 0.5).toFixed(2))]
  const start = safeDur * 0.04
  const end = safeDur * 0.96
  const step = (end - start) / (frameCount - 1)
  return Array.from({ length: frameCount }, (_, i) => Number((start + i * step).toFixed(2)))
}

export function assertScopedAction(action) {
  if (!action || typeof action !== 'object') throw new Error('Storyboard action must be an object')
  if (action.type === 'click') {
    const sel = String(action.selector ?? '').trim()
    const ok =
      sel.startsWith('main ') ||
      sel.startsWith('main>') ||
      sel.includes('[data-testid=') ||
      sel.includes('[aria-label=')
    if (!ok) {
      throw new Error(
        `Unsafe unscoped click selector "${sel}". Scope clicks to \`main ...\`, \`[data-testid=...]\`, or \`[aria-label=...]\`.`,
      )
    }
  } else if (action.type === 'focus') {
    const sel = String(action.selector ?? '').trim()
    const txt = String(action.text ?? '').trim()
    if (!sel && !txt) {
      throw new Error('Storyboard focus action requires a scoped `selector` or `text`')
    }
    if (sel) {
      const ok =
        sel === 'main' ||
        sel.startsWith('main ') ||
        sel.startsWith('main>') ||
        sel.includes('[data-testid=') ||
        sel.includes('[aria-label=')
      if (!ok) {
        throw new Error(
          `Unsafe unscoped focus selector "${sel}". Scope focus to \`main ...\`, \`[data-testid=...]\`, or \`[aria-label=...]\`.`,
        )
      }
    }
  }
}

export function validateStoryboard(storyboard) {
  if (!storyboard || typeof storyboard !== 'object') throw new Error('Storyboard must be a JSON object')
  if (!storyboard.id || typeof storyboard.id !== 'string') throw new Error('Storyboard requires string `id`')
  if (!Array.isArray(storyboard.beats) || storyboard.beats.length === 0) {
    throw new Error('Storyboard requires a non-empty `beats` array')
  }

  const allNarration = []
  for (let i = 0; i < storyboard.beats.length; i++) {
    const beat = storyboard.beats[i]
    if (!beat.route || !String(beat.route).startsWith('/')) {
      throw new Error(`Beat ${i}: route must start with "/"`)
    }
    if (!beat.assertHeading && !beat.assertSelector) {
      throw new Error(`Beat ${i} (${beat.route}): requires assertHeading or assertSelector`)
    }
    for (const action of beat.actions ?? []) assertScopedAction(action)
    if (beat.narration) allNarration.push(String(beat.narration))
  }

  const fullScript = allNarration.join('\n\n')
  const hits = scanCustomerCopyDenylist(fullScript, `${storyboard.id}:narration`)
  if (hits.length > 0) {
    throw new Error(`Public-hygiene denylist blocked narration:\n${hits.join('\n')}`)
  }
  if (storyboard.summary) {
    const ytErrors = validateYouTubeMetadata(storyboard, buildYouTubeDescription(storyboard))
    if (ytErrors.length > 0) {
      throw new Error(`YouTube metadata validation failed:\n${ytErrors.join('\n')}`)
    }
  }

  return {
    fullScript,
    narrationHash: hashNarrationScript(fullScript),
    storyboardHash: hashStoryboardRevision(storyboard),
  }
}

async function synthesizeElevenLabs({ text, outPath, apiKey, voiceId, modelId = DEFAULT_MODEL_ID }) {
  if (!apiKey || !voiceId) {
    throw new Error('ELEVENLABS_API_KEY is required for production voiceover (or pass --dry-run-tts)')
  }
  const res = await fetch(`https://api.elevenlabs.io/v1/text-to-speech/${encodeURIComponent(voiceId)}`, {
    method: 'POST',
    headers: {
      'xi-api-key': apiKey,
      'Content-Type': 'application/json',
      Accept: 'audio/mpeg',
    },
    body: JSON.stringify({
      text,
      model_id: modelId,
      voice_settings: DEFAULT_VOICE_SETTINGS,
    }),
  })
  if (!res.ok) {
    const detail = await res.text().catch(() => '')
    throw new Error(`ElevenLabs TTS failed (${res.status}): ${detail.slice(0, 300)}`)
  }
  mkdirSync(dirname(outPath), { recursive: true, mode: 0o700 })
  writeFileSync(outPath, Buffer.from(await res.arrayBuffer()), { mode: 0o600 })
}

function synthesizeDryRunTts({ text, outPath, voice = DEFAULT_EDGE_VOICE }) {
  mkdirSync(dirname(outPath), { recursive: true })
  try {
    execFileSync('edge-tts', ['--voice', voice, '--text', text, '--write-media', outPath], { stdio: 'ignore' })
    return
  } catch (err) {
    if (process.platform !== 'darwin' || err?.code !== 'ENOENT') throw err
  }
  const aiffPath = `${outPath}.aiff`
  execFileSync('say', ['-v', 'Samantha', '-r', '185', '-o', aiffPath, text], { stdio: 'ignore' })
  execFileSync('ffmpeg', ['-y', '-i', aiffPath, '-c:a', 'libmp3lame', '-b:a', '128k', outPath], { stdio: 'ignore' })
}

function redactSensitiveCliText(text, sensitiveValues = []) {
  let out = String(text ?? '')
  for (const secret of sensitiveValues) {
    if (typeof secret === 'string' && secret.length >= 6) {
      out = out.split(secret).join('[REDACTED]')
    }
  }
  return out
}

function runAgentBrowser(session, args, sensitiveValues = []) {
  try {
    return execFileSync('agent-browser', ['--session', session, ...args], {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe'],
    }).trim()
  } catch (err) {
    const rawMsg = err instanceof Error ? err.message : String(err)
    throw new Error(redactSensitiveCliText(rawMsg, sensitiveValues))
  }
}

function sha256File(filePath) {
  return createHash('sha256').update(readFileSync(filePath)).digest('hex')
}

async function synthesizePerBeatAudio({ storyboard, outDir, cacheDir, dryRunTts }) {
  const ttsEngine = dryRunTts ? 'edge-tts' : 'elevenlabs'
  const ttsVoiceId = dryRunTts ? DEFAULT_EDGE_VOICE : process.env.ELEVENLABS_VOICE_ID || DEFAULT_VOICE_ID
  const ttsModelId = dryRunTts ? 'edge-neural' : DEFAULT_MODEL_ID
  const beatAudioFiles = []
  const measuredBeatDurationsSec = []

  for (let i = 0; i < storyboard.beats.length; i++) {
    const beat = storyboard.beats[i]
    const narration = normalizeTtsPronunciation(String(beat.ttsText ?? beat.narration ?? '').trim())
    const beatFile = join(outDir, `beat-${String(i).padStart(2, '0')}.mp3`)
    if (!narration) {
      const silentDur = Math.max(1, Number(beat.durationSec ?? 3))
      execFileSync(
        'ffmpeg',
        ['-y', '-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=mono', '-t', String(silentDur), '-c:a', 'libmp3lame', beatFile],
        { stdio: 'ignore' },
      )
      beatAudioFiles.push(beatFile)
      measuredBeatDurationsSec.push(silentDur)
      continue
    }

    const cacheKey = buildNarrationCacheKey({
      engine: ttsEngine,
      voiceId: ttsVoiceId,
      modelId: ttsModelId,
      voiceSettings: dryRunTts ? null : DEFAULT_VOICE_SETTINGS,
      text: narration,
    })
    const cachedBeat = join(cacheDir, `${storyboard.id}-b${i}-${cacheKey.slice(0, 16)}.mp3`)
    if (existsSync(cachedBeat)) {
      writeFileSync(beatFile, readFileSync(cachedBeat))
    } else if (dryRunTts) {
      synthesizeDryRunTts({ text: narration, outPath: cachedBeat, voice: ttsVoiceId })
      writeFileSync(beatFile, readFileSync(cachedBeat))
    } else {
      await synthesizeElevenLabs({
        text: narration,
        outPath: cachedBeat,
        apiKey: process.env.ELEVENLABS_API_KEY,
        voiceId: ttsVoiceId,
        modelId: ttsModelId,
      })
      writeFileSync(beatFile, readFileSync(cachedBeat))
    }

    beatAudioFiles.push(beatFile)
    measuredBeatDurationsSec.push(probeDurationSec(beatFile))
  }

  return { beatAudioFiles, measuredBeatDurationsSec, ttsEngine, ttsVoiceId, ttsModelId }
}

function padBeatAudioToDuration(srcAudioPath, targetDurSec, outPath) {
  execFileSync(
    'ffmpeg',
    [
      '-y',
      '-i',
      resolve(srcAudioPath),
      '-af',
      `apad=whole_dur=${Number(targetDurSec).toFixed(3)},atrim=0:${Number(targetDurSec).toFixed(3)}`,
      '-c:a',
      'libmp3lame',
      '-ar',
      '44100',
      '-ac',
      '2',
      '-b:a',
      '128k',
      resolve(outPath),
    ],
    { stdio: 'ignore' },
  )
  return outPath
}

function generateVideoAuditAssets({
  finalVideo,
  outDir,
  storyboard = null,
  posterTimeSec = null,
  previewFramePath = null,
}) {
  const finalDur = Math.round(probeDurationSec(finalVideo))
  const posterPath = join(outDir, 'poster.jpg')
  const thumbPath = join(outDir, 'thumb-1280x720.jpg')
  const contactSheetPath = join(outDir, 'contact-sheet.jpg')

  const posterAt =
    posterTimeSec !== null ? Math.min(finalDur - 0.5, Math.max(0.2, posterTimeSec)) : Math.min(4.5, Math.max(0.4, finalDur * 0.15))
  execFileSync('ffmpeg', ['-y', '-ss', String(posterAt), '-i', finalVideo, '-frames:v', '1', '-q:v', '2', posterPath], {
    stdio: 'ignore',
  })

  let renderedBrandedThumb = false
  if (storyboard && storyboard.format !== 'short') {
    try {
      const hook = storyboard.thumbnailHook ?? {}
      const epBadge =
        typeof storyboard.episode === 'number'
          ? `EPISODE ${String(storyboard.episode).padStart(2, '0')}`
          : String(storyboard.topic ?? 'WALKTHROUGH').toUpperCase()
      renderYouTubeThumbnailJpg({
        badge: hook.badge ?? epBadge,
        headline: hook.headline ?? storyboard.title,
        highlight: hook.highlight ?? '',
        subheadline: hook.subheadline ?? '',
        previewImagePath: previewFramePath && existsSync(previewFramePath) ? previewFramePath : posterPath,
        chips: (storyboard.chapters ?? []).slice(0, 3).map((c) => c.label),
        outJpgPath: thumbPath,
      })
      renderedBrandedThumb = true
    } catch (err) {
      console.warn(`Branded thumbnail render failed; falling back to poster (${err instanceof Error ? err.message : err})`)
    }
  }
  if (!renderedBrandedThumb) {
    execFileSync(
      'ffmpeg',
      ['-y', '-i', posterPath, '-vf', 'scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720', '-q:v', '2', thumbPath],
      { stdio: 'ignore' },
    )
  }

  const sampleDir = join(outDir, 'contact-frames')
  mkdirSync(sampleDir, { recursive: true })
  const timestamps = computeContactSheetTimestamps(finalDur, 6)
  const sampleFiles = []
  for (let i = 0; i < timestamps.length; i++) {
    const outFrame = join(sampleDir, `sample-${i}.jpg`)
    execFileSync(
      'ffmpeg',
      ['-y', '-ss', String(timestamps[i]), '-i', finalVideo, '-frames:v', '1', '-vf', 'scale=426:240', '-q:v', '3', outFrame],
      { stdio: 'ignore' },
    )
    sampleFiles.push(outFrame)
  }
  const tileArgs = ['-y']
  for (const f of sampleFiles) tileArgs.push('-i', f)
  tileArgs.push(
    '-filter_complex',
    '[0:v][1:v][2:v]hstack=inputs=3[top];[3:v][4:v][5:v]hstack=inputs=3[bot];[top][bot]vstack=inputs=2',
    '-frames:v',
    '1',
    '-q:v',
    '3',
    contactSheetPath,
  )
  execFileSync('ffmpeg', tileArgs, { stdio: 'ignore' })

  return { finalVideo, posterPath, thumbPath, contactSheetPath, durationSec: finalDur }
}

async function loginToAdStudioApi({ apiBase, email, password }) {
  const res = await fetch(`${apiBase}/auth/login/json`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  })
  if (!res.ok) {
    throw new Error(`Ad Studio API login failed (${res.status})`)
  }
  const data = await res.json()
  return {
    accessToken: data.access_token,
    refreshToken: data.refresh_token,
  }
}

async function updateInstallationSetupStep({ apiBase, accessToken, step, status = 'in_progress' }) {
  const res = await fetch(`${apiBase}/installation`, {
    method: 'PATCH',
    headers: {
      'Content-Type': 'application/json',
      'X-Requested-With': 'XMLHttpRequest',
      Authorization: `Bearer ${accessToken}`,
    },
    body: JSON.stringify({ step, status }),
  })
  if (!res.ok) {
    throw new Error(`Failed to update setup step to "${step}" (${res.status})`)
  }
}

function parseArgs(argv) {
  const get = (flag) => {
    const idx = argv.indexOf(flag)
    return idx !== -1 ? argv[idx + 1] : null
  }
  const cameraStyle = get('--camera-style') ?? 'screen-studio'
  if (!VALID_CAMERA_STYLES.has(cameraStyle)) {
    throw new Error(`Invalid --camera-style "${cameraStyle}". Expected screen-studio, zoom-only, or flat.`)
  }
  return {
    storyboardPath: get('--storyboard'),
    baseUrl: get('--base-url'),
    apiUrl: get('--api-url') ?? null,
    outDir: get('--out-dir'),
    loginEmail: get('--login-email') ?? process.env.VIDEO_LOGIN_EMAIL ?? null,
    loginPassword: get('--login-password') ?? process.env.VIDEO_LOGIN_PASSWORD ?? null,
    theme: get('--theme') ?? 'dark',
    cacheDir: get('--tts-cache-dir') ?? resolve(process.cwd(), '.cache/ad-studio-video-tts'),
    cameraStyle,
    composeBranded: !argv.includes('--no-branded'),
    dryRunTts: argv.includes('--dry-run-tts'),
    validateOnly: argv.includes('--validate-only'),
  }
}

async function main() {
  const args = parseArgs(process.argv.slice(2))
  if (!args.storyboardPath) throw new Error('--storyboard <path.json> is required')

  const root = process.cwd()
  const absStoryboard = resolve(root, args.storyboardPath)
  const repoRelScriptPath = relative(root, absStoryboard).replaceAll('\\', '/')
  const storyboard = JSON.parse(readFileSync(absStoryboard, 'utf8'))
  const { narrationHash, storyboardHash } = validateStoryboard(storyboard)

  if (args.validateOnly) {
    console.log(
      JSON.stringify({
        valid: true,
        id: storyboard.id,
        scriptPath: repoRelScriptPath,
        narrationHash,
        storyboardHash,
        beats: storyboard.beats.length,
      }),
    )
    return
  }

  if (!args.baseUrl) throw new Error('--base-url <url> is required')
  if (!args.outDir) throw new Error('--out-dir <dir> is required')

  mkdirSync(args.outDir, { recursive: true })
  mkdirSync(args.cacheDir, { recursive: true })
  const framesDir = join(args.outDir, 'reference-frames')
  mkdirSync(framesDir, { recursive: true })

  const { beatAudioFiles, measuredBeatDurationsSec, ttsEngine, ttsVoiceId, ttsModelId } = await synthesizePerBeatAudio({
    storyboard,
    outDir: args.outDir,
    cacheDir: args.cacheDir,
    dryRunTts: args.dryRunTts,
  })

  const abSession = `video-${storyboard.id}-${Date.now()}`
  const visitedRoutes = []
  const referenceFrames = []
  const actualBeatDurationsSec = []
  const cameraEvents = []
  const beatRecordings = []
  const base = args.baseUrl.replace(/\/+$/, '')
  const apiBase = (args.apiUrl ? args.apiUrl.replace(/\/+$/, '') : `${base}/api/v1`)
  let authTokens = null

  if (args.loginEmail && args.loginPassword) {
    authTokens = await loginToAdStudioApi({
      apiBase,
      email: args.loginEmail,
      password: args.loginPassword,
    })
  }

  try {
    runAgentBrowser(abSession, [
      'set',
      'viewport',
      String(VIEWPORT_WIDTH),
      String(VIEWPORT_HEIGHT),
      String(VIEWPORT_SCALE),
    ])
    const sensitiveSecrets = []
    if (args.loginPassword) sensitiveSecrets.push(args.loginPassword)
    if (authTokens?.accessToken) sensitiveSecrets.push(authTokens.accessToken)
    if (authTokens?.refreshToken) sensitiveSecrets.push(authTokens.refreshToken)

    runAgentBrowser(abSession, ['open', `${base}/login`], sensitiveSecrets)
    runAgentBrowser(abSession, ['wait', '600'])
    runAgentBrowser(
      abSession,
      [
        'eval',
        `(() => {
          localStorage.setItem('breadwinner:appearance', ${JSON.stringify(args.theme)});
          ${
            authTokens
              ? `localStorage.setItem('accessToken', ${JSON.stringify(authTokens.accessToken)});
                 localStorage.setItem('refreshToken', ${JSON.stringify(authTokens.refreshToken)});`
              : ''
          }
          return true;
        })()`,
      ],
      sensitiveSecrets,
    )

    for (let i = 0; i < storyboard.beats.length; i++) {
      const beat = storyboard.beats[i]
      const route = beat.route
      if (!visitedRoutes.includes(route)) visitedRoutes.push(route)

      if (beat.setupStep && authTokens?.accessToken) {
        await updateInstallationSetupStep({
          apiBase,
          accessToken: authTokens.accessToken,
          step: beat.setupStep,
          status: beat.setupStatus ?? 'in_progress',
        })
      }

      const prevRoute = i > 0 ? storyboard.beats[i - 1]?.route : null
      const prevSetupStep = i > 0 ? storyboard.beats[i - 1]?.setupStep : null
      if (i === 0 || route !== prevRoute || beat.setupStep !== prevSetupStep || beat.reload === true) {
        runAgentBrowser(abSession, ['open', `${base}${route}`], sensitiveSecrets)
        if (beat.assertSelector) {
          runAgentBrowser(abSession, ['wait', beat.assertSelector], sensitiveSecrets)
        } else if (beat.assertHeading) {
          runAgentBrowser(abSession, ['wait', '--text', beat.assertHeading], sensitiveSecrets)
        }
        runAgentBrowser(abSession, ['wait', String(beat.settleMs ?? 1500)])
        try {
          runAgentBrowser(abSession, ['mouse', 'move', '320', '220'])
        } catch {}
      }

      const beatTag = String(i).padStart(2, '0')
      const beatRawPath = join(args.outDir, `beat-${beatTag}-raw.mp4`)
      const beatCameraEvents = []

      runAgentBrowser(abSession, ['record', 'start', beatRawPath, '--fps', '30', '--cursor'])
      const beatRecStartMs = Date.now()

      const cameraContext =
        args.cameraStyle === 'flat' ? null : { recStartMs: beatRecStartMs, beatIndex: i, events: beatCameraEvents }
      executeBeatInBrowser(abSession, base, beat, runAgentBrowser, cameraContext, { skipOpen: true })

      const targetBeatSec = Number(((measuredBeatDurationsSec[i] ?? 4) + BEAT_BREATH_SEC).toFixed(3))
      const remainingMs = Math.round(targetBeatSec * 1000) - (Date.now() - beatRecStartMs)
      if (remainingMs > 100) {
        runAgentBrowser(abSession, ['wait', String(remainingMs)])
      }

      runAgentBrowser(abSession, ['record', 'stop'])

      const baselineName = formatBeatBaselineFilename(i)
      const frameFile = join(framesDir, baselineName)
      runAgentBrowser(abSession, ['screenshot', frameFile])
      referenceFrames.push({
        beatIndex: i,
        route,
        file: baselineName,
        hash: sha256File(frameFile),
      })

      beatRecordings.push({
        index: i,
        beatTag,
        route,
        rawVideoPath: beatRawPath,
        targetBeatSec,
        beatCameraEvents,
      })
    }
  } finally {
    try {
      runAgentBrowser(abSession, ['close'])
    } catch {}
    if (authTokens?.accessToken && storyboard.restoreSetupComplete !== false) {
      try {
        await updateInstallationSetupStep({
          apiBase,
          accessToken: authTokens.accessToken,
          step: 'create',
          status: 'complete',
        })
      } catch {}
    }
  }

  const renderedBeatPaths = []
  let cumulativeSec = 0
  for (const rec of beatRecordings) {
    const rawDur = probeDurationSec(rec.rawVideoPath)
    const beatDur = Number(
      Math.max(rec.targetBeatSec, Number((measuredBeatDurationsSec[rec.index] ?? 4) + BEAT_BREATH_SEC)).toFixed(3),
    )
    const beatAudioPadded = join(args.outDir, `beat-${rec.beatTag}-aligned.mp3`)
    padBeatAudioToDuration(beatAudioFiles[rec.index], beatDur, beatAudioPadded)

    const beatRenderedPath = join(args.outDir, `beat-${rec.beatTag}-rendered.mp4`)
    const padSec = Number(Math.max(0.4, beatDur - rawDur + 0.5).toFixed(2))
    renderScreenStudioVideo({
      rawVideoPath: rec.rawVideoPath,
      audioPath: beatAudioPadded,
      outDir: args.outDir,
      outVideoPath: beatRenderedPath,
      cameraEvents: rec.beatCameraEvents,
      totalDurationSec: beatDur,
      targetDurationSec: beatDur,
      padSec,
      style: args.cameraStyle,
      filterFileName: `screen-studio-filter-beat-${rec.beatTag}.txt`,
    })

    for (const ev of rec.beatCameraEvents) {
      cameraEvents.push({
        ...ev,
        beatIndex: rec.index,
        beatTimeSec: ev.timeSec,
        timeSec: Number((cumulativeSec + ev.timeSec).toFixed(3)),
      })
    }
    renderedBeatPaths.push(beatRenderedPath)
    actualBeatDurationsSec.push(beatDur)
    cumulativeSec = Number((cumulativeSec + beatDur).toFixed(3))
  }

  const beatsOnlyVideo = join(args.outDir, 'beats-walkthrough.mp4')
  concatRenderedBeats({ beatVideoPaths: renderedBeatPaths, outVideoPath: beatsOnlyVideo })

  const finalVideo = join(args.outDir, 'video.mp4')
  let introOffsetSec = 0
  let outroCue = null

  if (args.composeBranded && storyboard.format !== 'short') {
    const hook = storyboard.thumbnailHook ?? {}
    const introSpec = storyboard.intro ?? {}
    const titleHtml =
      introSpec.titleHtml ??
      `${escapeHtml(hook.headline ?? storyboard.title)}${
        hook.highlight ? ` <span class="em-grad">${escapeHtml(hook.highlight)}</span>` : ''
      }`
    const intro = renderBrandedIntroMp4({
      kicker: introSpec.kicker ?? hook.badge ?? 'AD STUDIO WALKTHROUGH',
      titleHtml,
      subtitle: introSpec.subtitle ?? storyboard.summary,
      chips: introSpec.chips ?? (storyboard.chapters ?? []).slice(0, 4).map((c) => c.label),
      outDir: args.outDir,
    })
    introOffsetSec = intro.durationSec

    const sharedOutroMp3 = join(
      args.cacheDir,
      args.dryRunTts ? 'shared-outro-dryrun.mp3' : `shared-outro-${ttsVoiceId}.mp3`,
    )
    const outro = await renderBrandedOutroMp4({
      outDir: args.outDir,
      sharedOutroMp3,
      apiKey: process.env.ELEVENLABS_API_KEY,
      voiceId: ttsVoiceId,
      dryRunVoiceFn: args.dryRunTts ? (txt, out) => synthesizeDryRunTts({ text: txt, outPath: out }) : null,
      outroText: DEFAULT_OUTRO_TEXT,
    })
    outroCue = {
      text: outro.outroText,
      delaySec: outro.voiceDelaySec,
      durationSec: outro.voiceDurationSec,
    }
    concatClipsMp4([intro.mp4, beatsOnlyVideo, outro.mp4], finalVideo)
  } else {
    execFileSync('ffmpeg', ['-y', '-i', beatsOnlyVideo, '-c', 'copy', '-movflags', '+faststart', finalVideo], {
      stdio: 'ignore',
    })
  }

  const vttPath = join(args.outDir, 'captions.vtt')
  writeFileSync(
    vttPath,
    buildWebVttFromBeats(storyboard.beats, actualBeatDurationsSec, { offsetSec: introOffsetSec, outroCue }),
    'utf8',
  )

  const previewIdx = Number.isInteger(storyboard.thumbnailHook?.previewBeatIndex)
    ? storyboard.thumbnailHook.previewBeatIndex
    : 0
  const previewFramePath = join(framesDir, formatBeatBaselineFilename(previewIdx))

  const artifacts = generateVideoAuditAssets({
    finalVideo,
    outDir: args.outDir,
    storyboard,
    posterTimeSec: introOffsetSec + 1.4,
    previewFramePath,
  })

  const finalChapters = computeMeasuredChapters(storyboard, actualBeatDurationsSec, {
    introOffsetSec,
    totalDurationSec: artifacts.durationSec,
  })

  const manifest = {
    id: storyboard.id,
    scriptPath: repoRelScriptPath,
    recordedAt: new Date().toISOString(),
    narrationHash,
    storyboardHash,
    ttsEngine,
    ttsVoiceId,
    ttsModelId,
    cameraStyle: args.cameraStyle,
    introOffsetSec: Number(introOffsetSec.toFixed(3)),
    cameraEvents,
    publishable: !args.dryRunTts,
    durationSec: artifacts.durationSec,
    measuredBeatDurationsSec: actualBeatDurationsSec,
    chapters: finalChapters,
    visitedRoutes,
    referenceFrames,
    artifacts: {
      videoPath: artifacts.finalVideo,
      posterPath: artifacts.posterPath,
      thumbPath: artifacts.thumbPath,
      captionsPath: vttPath,
      contactSheetPath: artifacts.contactSheetPath,
      referenceFramesDir: framesDir,
    },
  }
  const manifestPath = join(args.outDir, 'recording-manifest.json')
  writeFileSync(manifestPath, `${JSON.stringify(manifest, null, 2)}\n`, 'utf8')
  console.log(`Walkthrough recorded & audited -> ${manifestPath}`)
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch((err) => {
    console.error(`record-walkthrough: ${err instanceof Error ? err.message : err}`)
    process.exit(1)
  })
}
