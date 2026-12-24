import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = dirname(fileURLToPath(import.meta.url))
const ASSETS_DIR = resolve(__dirname, '../assets')

export const DEFAULT_VOICE_ID = 'FGr8QGkaG37Ub1YI8tEG' // Mike Mills — eLearning & Training
export const DEFAULT_MODEL_ID = 'eleven_v4'
export const DEFAULT_VOICE_SETTINGS = Object.freeze({ stability: 0.5, similarity_boost: 0.8 })
export const DEFAULT_OUTRO_TEXT =
  'Install, connect, and let your buyers and AI agents scale side by side. For operators, by operators. We got you.'

let cachedBrandAssets = null
export function loadBrandAssetsBase64() {
  if (cachedBrandAssets) return cachedBrandAssets
  cachedBrandAssets = {
    serifB64: readFileSync(join(ASSETS_DIR, 'DMSerifDisplay-Regular.ttf')).toString('base64'),
    sansB64: readFileSync(join(ASSETS_DIR, 'DMSans-Variable.ttf')).toString('base64'),
    tileB64: readFileSync(join(ASSETS_DIR, 'lr-tile.png')).toString('base64'),
  }
  return cachedBrandAssets
}

export function normalizeTtsPronunciation(text) {
  return String(text ?? '')
    .replace(/\bRoutes\b/g, 'Routs')
    .replace(/\broutes\b/g, 'routs')
    .replace(/\bRoute\b/g, 'Rout')
    .replace(/\broute\b/g, 'rout')
    .replace(/\bDIDs\b/g, 'D-I-Ds')
    .replace(/\bDID\b/g, 'D-I-D')
    .replace(/\bAkatiff\b/g, 'Ack-a-tiff')
}

export function buildNarrationCacheKey({
  engine = 'elevenlabs',
  voiceId = DEFAULT_VOICE_ID,
  modelId = DEFAULT_MODEL_ID,
  voiceSettings = DEFAULT_VOICE_SETTINGS,
  text,
}) {
  return createHash('sha256')
    .update(JSON.stringify({ engine, voiceId, modelId, voiceSettings, text }))
    .digest('hex')
}

export function probeDurationSec(filePath) {
  return Number(
    execFileSync(
      'ffprobe',
      ['-v', 'error', '-show_entries', 'format=duration', '-of', 'default=noprint_wrappers=1:nokey=1', filePath],
      { encoding: 'utf8' },
    ).trim(),
  )
}

export async function synthElevenLabsWithTimestamps({
  apiKey,
  voiceId = DEFAULT_VOICE_ID,
  modelId = DEFAULT_MODEL_ID,
  voiceSettings = DEFAULT_VOICE_SETTINGS,
  text,
  outMp3Path,
  cacheJsonPath = null,
}) {
  const spokenText = normalizeTtsPronunciation(text)
  if (cacheJsonPath && existsSync(cacheJsonPath) && existsSync(outMp3Path)) {
    const cached = JSON.parse(readFileSync(cacheJsonPath, 'utf8'))
    if (cached.spokenText === spokenText && cached.voiceId === voiceId && cached.modelId === modelId) {
      return {
        alignment: cached.alignment,
        durationSec: probeDurationSec(outMp3Path),
        spokenText,
        buf: readFileSync(outMp3Path),
      }
    }
  }
  const res = await fetch(
    `https://api.elevenlabs.io/v1/text-to-speech/${encodeURIComponent(voiceId)}/with-timestamps`,
    {
      method: 'POST',
      headers: { 'xi-api-key': apiKey, 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: spokenText, model_id: modelId, voice_settings: voiceSettings }),
    },
  )
  if (!res.ok) throw new Error(`ElevenLabs ${modelId} failed (${res.status}): ${await res.text()}`)
  const payload = await res.json()
  const buf = Buffer.from(payload.audio_base64, 'base64')
  mkdirSync(dirname(outMp3Path), { recursive: true })
  writeFileSync(outMp3Path, buf)
  if (cacheJsonPath) {
    mkdirSync(dirname(cacheJsonPath), { recursive: true })
    writeFileSync(cacheJsonPath, JSON.stringify({ spokenText, voiceId, modelId, alignment: payload.alignment }), 'utf8')
  }
  return { alignment: payload.alignment, durationSec: probeDurationSec(outMp3Path), spokenText, buf }
}

function writeStereoWav(outPath, L, R, sr = 44100) {
  const totalSamples = L.length
  const dataLen = totalSamples * 4
  const buf = Buffer.alloc(44 + dataLen)
  buf.write('RIFF', 0)
  buf.writeUInt32LE(36 + dataLen, 4)
  buf.write('WAVE', 8)
  buf.write('fmt ', 12)
  buf.writeUInt32LE(16, 16)
  buf.writeUInt16LE(1, 20)
  buf.writeUInt16LE(2, 22)
  buf.writeUInt32LE(sr, 24)
  buf.writeUInt32LE(sr * 4, 28)
  buf.writeUInt16LE(4, 32)
  buf.writeUInt16LE(16, 34)
  buf.write('data', 36)
  buf.writeUInt32LE(dataLen, 40)
  let off = 44
  for (let i = 0; i < totalSamples; i++) {
    buf.writeInt16LE(Math.round(Math.max(-1, Math.min(1, L[i])) * 32767), off)
    buf.writeInt16LE(Math.round(Math.max(-1, Math.min(1, R[i])) * 32767), off + 2)
    off += 4
  }
  writeFileSync(outPath, buf)
}

function addFilteredWhoosh(L, R, sr, centerSec, widthSec, amp) {
  let lp = 0
  let hp = 0
  let seed = 1337
  const rand = () => {
    seed = (seed * 16807) % 2147483647
    return (seed / 2147483647) * 2 - 1
  }
  const start = Math.max(0, Math.floor((centerSec - widthSec * 3) * sr))
  const end = Math.min(L.length, Math.ceil((centerSec + widthSec * 3) * sr))
  for (let i = start; i < end; i++) {
    const t = i / sr
    const env = Math.exp(-Math.pow((t - centerSec) / widthSec, 2))
    const n = rand()
    lp += 0.12 * (n - lp)
    hp += 0.02 * (lp - hp)
    const band = (lp - hp) * env * amp
    L[i] += band * 0.96
    R[i] += band * 1.04
  }
}

export function buildIntroSfxWav(outWav, durationSec = 3.2) {
  const sr = 44100
  const n = Math.ceil(durationSec * sr)
  const L = new Float32Array(n)
  const R = new Float32Array(n)
  addFilteredWhoosh(L, R, sr, 0.24, 0.14, 0.22)
  addFilteredWhoosh(L, R, sr, durationSec - 0.28, 0.12, 0.16)
  const notes = [
    { start: 0.20, freq: 659.25, decay: 4.8, amp: 0.13, pan: 0.44 },
    { start: 0.38, freq: 987.77, decay: 3.6, amp: 0.15, pan: 0.56 },
    { start: 0.20, freq: 164.81, decay: 3.2, amp: 0.08, pan: 0.50 },
    { start: 0.72, freq: 1318.5, decay: 6.5, amp: 0.05, pan: 0.54 },
  ]
  for (const nt of notes) {
    const sIdx = Math.floor(nt.start * sr)
    for (let i = sIdx; i < n; i++) {
      const t = (i - sIdx) / sr
      const env = Math.exp(-t * nt.decay) * Math.min(1, t / 0.008)
      const val =
        nt.amp * env * (Math.sin(2 * Math.PI * nt.freq * t) + 0.22 * Math.sin(4 * Math.PI * nt.freq * t) * Math.exp(-t * 5))
      L[i] += val * (1 - nt.pan) * 2
      R[i] += val * nt.pan * 2
    }
  }
  writeStereoWav(outWav, L, R, sr)
}

export function buildOutroSfxWav(outWav, durationSec = 5.4) {
  const sr = 44100
  const n = Math.ceil(durationSec * sr)
  const L = new Float32Array(n)
  const R = new Float32Array(n)
  addFilteredWhoosh(L, R, sr, 0.14, 0.13, 0.18)
  const chord = [
    { start: 0.08, freq: 329.63, decay: 1.8, amp: 0.065, pan: 0.46 },
    { start: 0.08, freq: 493.88, decay: 1.8, amp: 0.055, pan: 0.54 },
    { start: 0.08, freq: 739.99, decay: 2.0, amp: 0.042, pan: 0.42 },
    { start: 0.08, freq: 830.61, decay: 2.0, amp: 0.036, pan: 0.58 },
    { start: 1.25, freq: 987.77, decay: 4.5, amp: 0.055, pan: 0.52 },
    { start: 1.25, freq: 1318.5, decay: 5.0, amp: 0.028, pan: 0.48 },
  ]
  for (const nt of chord) {
    const sIdx = Math.floor(nt.start * sr)
    for (let i = sIdx; i < n; i++) {
      const t = (i - sIdx) / sr
      const env = Math.exp(-t * nt.decay) * Math.min(1, t / 0.01)
      const val = nt.amp * env * Math.sin(2 * Math.PI * nt.freq * t)
      L[i] += val * (1 - nt.pan) * 2
      R[i] += val * nt.pan * 2
    }
  }
  writeStereoWav(outWav, L, R, sr)
}

export function buildCuePingWav(outWav, durationSec, cueTimesSec = []) {
  const sr = 44100
  const n = Math.ceil(durationSec * sr)
  const L = new Float32Array(n)
  const R = new Float32Array(n)
  const freqs = [523.25, 659.25, 783.99, 987.77, 1046.5]
  for (let c = 0; c < cueTimesSec.length; c++) {
    const startSec = cueTimesSec[c]
    const f = freqs[c % freqs.length]
    const startIdx = Math.floor(startSec * sr)
    const len = Math.floor(0.45 * sr)
    for (let i = 0; i < len && startIdx + i < n; i++) {
      const t = i / sr
      const env = Math.exp(-t * 11.0) * Math.min(1, t / 0.008)
      const val = 0.046 * env * (Math.sin(2 * Math.PI * f * t) + 0.25 * Math.sin(4 * Math.PI * f * t) * Math.exp(-t * 6))
      const pan = c % 2 === 0 ? 0.56 : 0.44
      L[startIdx + i] += val * (1 - pan) * 2
      R[startIdx + i] += val * pan * 2
    }
  }
  writeStereoWav(outWav, L, R, sr)
}

export function sharedBrandCss({ width = 1920, height = 1080 } = {}) {
  const { serifB64, sansB64 } = loadBrandAssetsBase64()
  return `
@font-face {
  font-family: "DM Serif Display";
  src: url("data:font/ttf;base64,${serifB64}") format("truetype");
  font-weight: 400; font-style: normal;
}
@font-face {
  font-family: "DM Sans";
  src: url("data:font/ttf;base64,${sansB64}") format("truetype");
  font-weight: 100 900; font-style: normal;
}
* { box-sizing: border-box; }
html, body {
  margin: 0; padding: 0; width: ${width}px; height: ${height}px; overflow: hidden;
  background: #09090b; color: #ffffff;
  font-family: "DM Sans", -apple-system, BlinkMacSystemFont, sans-serif;
  font-synthesis: none; -webkit-font-smoothing: antialiased;
}
.canvas { position: relative; width: ${width}px; height: ${height}px; overflow: hidden; background: #09090b; }
.dots {
  position: absolute; inset: 0;
  background-image: radial-gradient(rgba(255,255,255,0.06) 1.5px, transparent 1.5px);
  background-size: 36px 36px;
}
.glow {
  position: absolute; border-radius: 50%;
  background: radial-gradient(circle, rgba(16,185,129,0.22) 0%, rgba(5,150,105,0.11) 45%, transparent 72%);
  filter: blur(88px);
}
.bottom-bar { position: absolute; left: 0; right: 0; bottom: 0; height: 9px; background: linear-gradient(90deg, #059669, #10b981, #34d399); }
.scene-header {
  position: absolute; top: 44px; left: 72px; right: 72px;
  display: flex; align-items: center; justify-content: space-between; z-index: 5;
}
.brand-mini { display: flex; align-items: center; gap: 12px; }
.brand-mini img { width: 38px; height: 38px; border-radius: 10px; box-shadow: 0 4px 16px rgba(16,185,129,0.28); }
.brand-mini span { font-size: 23px; font-weight: 800; letter-spacing: -0.02em; }
.brand-mini .g { color: #34d399; }
.brand-mini .sub-pill {
  margin-left: 6px; padding: 4px 12px; border-radius: 999px;
  background: rgba(16,185,129,0.14); border: 1px solid rgba(52,211,153,0.38);
  color: #6ee7b7; font-size: 13px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;
}
.serif { font-family: "DM Serif Display", Georgia, serif; font-weight: 400; }
.em-grad {
  background: linear-gradient(110deg, #34d399 0%, #10b981 45%, #6ee7b7 100%);
  -webkit-background-clip: text; background-clip: text; color: transparent;
}
@keyframes popUp { 0% { opacity: 0; transform: translateY(24px) scale(0.96); } 100% { opacity: 1; transform: translateY(0) scale(1); } }
@keyframes fadeIn { 0% { opacity: 0; } 100% { opacity: 1; } }
`
}

export function escapeHtml(str) {
  return String(str ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;')
}

export function renderAnimatedSceneMp4({
  html,
  outDir,
  name,
  durationSec,
  audioMp3 = null,
  cuePings = [],
  width = 1920,
  height = 1080,
  fadeOut = false,
  audioDelayMs = 0,
}) {
  mkdirSync(outDir, { recursive: true })
  const htmlPath = join(outDir, `${name}.html`)
  const rawMp4 = join(outDir, `${name}.raw.mp4`)
  const pngOut = join(outDir, `${name}-preview.png`)
  const finalMp4 = join(outDir, `${name}.mp4`)
  writeFileSync(htmlPath, html, 'utf8')

  const totalSec = Number((durationSec + (audioMp3 ? 0.45 : 0)).toFixed(3))
  const durMs = Math.ceil((totalSec + 0.35) * 1000)
  const sess = `anim-${name}-${Date.now()}-${Math.floor(Math.random() * 9999)}`
  try {
    execFileSync('agent-browser', ['--session', sess, 'set', 'viewport', String(width), String(height), '1'], {
      stdio: 'ignore',
    })
    execFileSync(
      'agent-browser',
      ['--session', sess, 'open', 'data:text/html,<body style="margin:0;background:%2309090b"></body>'],
      { stdio: 'ignore' },
    )
    execFileSync('agent-browser', ['--session', sess, 'wait', '120'], { stdio: 'ignore' })
    execFileSync('agent-browser', ['--session', sess, 'record', 'start', rawMp4, '--fps', '30'], { stdio: 'ignore' })
    execFileSync('agent-browser', ['--session', sess, 'open', `file://${resolve(htmlPath)}`], { stdio: 'ignore' })
    execFileSync('agent-browser', ['--session', sess, 'wait', String(durMs)], { stdio: 'ignore' })
    execFileSync('agent-browser', ['--session', sess, 'screenshot', pngOut], { stdio: 'ignore' })
    execFileSync('agent-browser', ['--session', sess, 'record', 'stop'], { stdio: 'ignore' })
  } finally {
    try {
      execFileSync('agent-browser', ['--session', sess, 'close'], { stdio: 'ignore' })
    } catch {}
  }

  const fadeFilter = fadeOut ? `,fade=t=out:st=${(totalSec - 0.3).toFixed(2)}:d=0.30` : ''
  if (!audioMp3) {
    execFileSync(
      'ffmpeg',
      [
        '-y',
        '-ss',
        '0.18',
        '-i',
        rawMp4,
        '-t',
        totalSec.toFixed(3),
        '-vf',
        `fps=30,scale=${width}:${height}${fadeFilter},format=yuv420p`,
        '-c:v',
        'libx264',
        '-preset',
        'medium',
        '-crf',
        '18',
        '-pix_fmt',
        'yuv420p',
        finalMp4,
      ],
      { stdio: 'ignore' },
    )
    return { mp4: finalMp4, png: pngOut, durationSec: totalSec }
  }

  const pingWav = join(outDir, `${name}-pings.wav`)
  buildCuePingWav(pingWav, totalSec, cuePings)
  const delayFilter = audioDelayMs > 0 ? `adelay=${audioDelayMs}|${audioDelayMs},` : ''
  execFileSync(
    'ffmpeg',
    [
      '-y',
      '-ss',
      '0.18',
      '-i',
      rawMp4,
      '-i',
      audioMp3,
      '-i',
      pingWav,
      '-filter_complex',
      `[0:v]fps=30,scale=${width}:${height}${fadeFilter},format=yuv420p[v];[1:a]${delayFilter}apad=whole_dur=${totalSec.toFixed(3)},atrim=0:${totalSec.toFixed(3)}[voice];[2:a]apad=whole_dur=${totalSec.toFixed(3)},atrim=0:${totalSec.toFixed(3)}[sfx];[voice][sfx]amix=inputs=2:normalize=0,atrim=0:${totalSec.toFixed(3)}[a]`,
      '-map',
      '[v]',
      '-map',
      '[a]',
      '-t',
      totalSec.toFixed(3),
      '-c:v',
      'libx264',
      '-preset',
      'medium',
      '-crf',
      '18',
      '-pix_fmt',
      'yuv420p',
      '-r',
      '30',
      '-c:a',
      'aac',
      '-ar',
      '44100',
      '-ac',
      '2',
      '-b:a',
      '128k',
      finalMp4,
    ],
    { stdio: 'ignore' },
  )
  return { mp4: finalMp4, png: pngOut, durationSec: totalSec }
}

export function renderBrandedIntroMp4({ kicker, titleHtml, subtitle, chips = [], outDir, name = 'intro-final' }) {
  mkdirSync(outDir, { recursive: true })
  const { tileB64 } = loadBrandAssetsBase64()
  const chipsHtml = chips
    .slice(0, 4)
    .map(
      (c, idx) =>
        `<div class="chip" style="animation: popUp 460ms ease-out ${720 + idx * 90}ms both"><strong>0${idx + 1}</strong>${escapeHtml(c)}</div>`,
    )
    .join('')
  const html = `<!doctype html><html><head><meta charset="utf-8"><style>
${sharedBrandCss()}
.glow-main { top: 120px; left: 330px; width: 1260px; height: 860px; }
.center { position: relative; z-index: 2; width: 100%; height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; padding: 0 80px; }
.kicker {
  display: inline-flex; align-items: center; gap: 12px; padding: 12px 28px; border-radius: 999px;
  background: rgba(16,185,129,0.12); border: 2px solid rgba(52,211,153,0.45);
  color: #34d399; font-size: 21px; font-weight: 700; letter-spacing: 0.12em; text-transform: uppercase;
  margin-bottom: 32px; animation: popUp 520ms cubic-bezier(0.16,1,0.3,1) 180ms both;
}
.kicker .dot { width: 10px; height: 10px; border-radius: 999px; background: #10b981; box-shadow: 0 0 12px #10b981; }
h1 { margin: 0; font-size: 96px; line-height: 1.06; letter-spacing: -0.015em; animation: popUp 620ms cubic-bezier(0.16,1,0.3,1) 320ms both; max-width: 1580px; }
.sub { margin: 26px 0 0; font-size: 28px; color: #a1a1aa; max-width: 1380px; line-height: 1.35; animation: popUp 560ms cubic-bezier(0.16,1,0.3,1) 520ms both; }
.chips { margin-top: 42px; display: flex; gap: 14px; flex-wrap: wrap; justify-content: center; }
.chip { padding: 12px 20px; border-radius: 14px; background: #18181b; border: 1px solid rgba(52,211,153,0.24); color: #e4e4e7; font-size: 19px; font-weight: 500; }
.chip strong { color: #34d399; margin-right: 8px; }
</style></head><body>
<div class="canvas">
  <div class="dots"></div>
  <div class="glow glow-main"></div>
  <div class="scene-header">
    <div class="brand-mini"><img src="data:image/png;base64,${tileB64}" alt=""><span>theLead<span class="g">Router</span></span><span class="sub-pill">Ad Studio</span></div>
    <div style="font-size:21px;font-weight:600;color:#34d399">theleadrouter.com</div>
  </div>
  <div class="center">
    <div class="kicker"><span class="dot"></span>${escapeHtml(kicker)}</div>
    <h1 class="serif">${titleHtml}</h1>
    <p class="sub">${escapeHtml(subtitle)}</p>
    <div class="chips">${chipsHtml}</div>
  </div>
  <div class="bottom-bar"></div>
</div></body></html>`

  const rawCard = renderAnimatedSceneMp4({ html, outDir, name: `${name}-card`, durationSec: 3.1, fadeOut: true })
  const sfxWav = join(outDir, `${name}-sfx.wav`)
  buildIntroSfxWav(sfxWav, rawCard.durationSec)
  const finalMp4 = join(outDir, `${name}.mp4`)
  execFileSync(
    'ffmpeg',
    [
      '-y',
      '-i',
      rawCard.mp4,
      '-i',
      sfxWav,
      '-map',
      '0:v:0',
      '-map',
      '1:a:0',
      '-t',
      rawCard.durationSec.toFixed(3),
      '-c:v',
      'libx264',
      '-preset',
      'medium',
      '-crf',
      '18',
      '-pix_fmt',
      'yuv420p',
      '-r',
      '30',
      '-c:a',
      'aac',
      '-ar',
      '44100',
      '-ac',
      '2',
      '-b:a',
      '128k',
      finalMp4,
    ],
    { stdio: 'ignore' },
  )
  return { mp4: finalMp4, durationSec: probeDurationSec(finalMp4) }
}

export async function renderBrandedOutroMp4({
  outDir,
  sharedOutroMp3 = null,
  apiKey,
  voiceId = DEFAULT_VOICE_ID,
  dryRunVoiceFn = null,
  outroText = DEFAULT_OUTRO_TEXT,
}) {
  mkdirSync(outDir, { recursive: true })
  const { tileB64 } = loadBrandAssetsBase64()
  const outroMp3 = sharedOutroMp3 || join(outDir, 'outro-voice.mp3')
  if (!existsSync(outroMp3)) {
    mkdirSync(dirname(outroMp3), { recursive: true })
    if (dryRunVoiceFn) {
      dryRunVoiceFn(normalizeTtsPronunciation(outroText), outroMp3)
    } else {
      await synthElevenLabsWithTimestamps({
        apiKey,
        voiceId,
        text: outroText,
        outMp3Path: outroMp3,
        cacheJsonPath: `${outroMp3}.align.json`,
      })
    }
  }
  const outroVoiceDur = probeDurationSec(outroMp3)
  const targetDur = Math.max(4.8, Number((outroVoiceDur + 1.15).toFixed(3)))
  const html = `<!doctype html><html><head><meta charset="utf-8"><style>
${sharedBrandCss()}
.glow-main { top: 90px; left: 330px; width: 1260px; height: 920px; }
.center { position: relative; z-index: 2; width: 100%; height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; }
.logo { display: flex; align-items: center; gap: 20px; margin-bottom: 34px; animation: popUp 540ms ease-out 140ms both; }
.logo img { width: 76px; height: 76px; border-radius: 18px; box-shadow: 0 12px 36px rgba(16,185,129,0.34); }
.logo span { font-size: 50px; font-weight: 800; letter-spacing: -0.025em; }
.logo .g { color: #34d399; }
.logo .sub-pill {
  padding: 7px 18px; border-radius: 999px;
  background: rgba(16,185,129,0.16); border: 1.5px solid rgba(52,211,153,0.45);
  color: #6ee7b7; font-size: 20px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;
}
.hl { margin: 0; font-size: 92px; line-height: 1.06; animation: popUp 600ms ease-out 300ms both; }
.cta {
  margin-top: 40px; padding: 20px 48px; border-radius: 18px;
  background: linear-gradient(90deg, #059669, #10b981); color: #ffffff;
  font-size: 27px; font-weight: 700; box-shadow: 0 14px 40px rgba(16,185,129,0.34);
  animation: popUp 560ms ease-out 580ms both;
}
.closing { margin-top: 34px; font-size: 32px; color: #e4e4e7; animation: popUp 520ms ease-out 780ms both; }
.closing .g { color: #34d399; margin-left: 10px; }
</style></head><body>
<div class="canvas">
  <div class="dots"></div>
  <div class="glow glow-main"></div>
  <div class="center">
    <div class="logo"><img src="data:image/png;base64,${tileB64}" alt=""><span>theLead<span class="g">Router</span></span><span class="sub-pill">Ad Studio</span></div>
    <p class="hl serif">Install. Connect.<br><span class="em-grad">Scale side by side.</span></p>
    <div class="cta">github.com/jasonakatiff/theleadrouter-ad-studio</div>
    <p class="closing serif">For operators, by operators.<span class="g">We got you.</span></p>
  </div>
  <div class="bottom-bar"></div>
</div></body></html>`

  const rawCard = renderAnimatedSceneMp4({ html, outDir, name: 'outro-card', durationSec: 2.6, fadeOut: false })
  const sfxWav = join(outDir, 'outro-sfx.wav')
  buildOutroSfxWav(sfxWav, targetDur)
  const padSec = Math.max(0.4, targetDur - rawCard.durationSec + 0.5)
  const finalMp4 = join(outDir, 'outro-final.mp4')
  execFileSync(
    'ffmpeg',
    [
      '-y',
      '-i',
      rawCard.mp4,
      '-i',
      outroMp3,
      '-i',
      sfxWav,
      '-filter_complex',
      `[0:v]fps=30,tpad=stop_mode=clone:stop_duration=${padSec.toFixed(2)},fade=t=out:st=${(targetDur - 0.35).toFixed(2)}:d=0.35,format=yuv420p[v];[1:a]adelay=450|450,apad=whole_dur=${targetDur.toFixed(3)},atrim=0:${targetDur.toFixed(3)}[voice];[2:a]apad=whole_dur=${targetDur.toFixed(3)},atrim=0:${targetDur.toFixed(3)}[sfx];[voice][sfx]amix=inputs=2:normalize=0,atrim=0:${targetDur.toFixed(3)}[a]`,
      '-map',
      '[v]',
      '-map',
      '[a]',
      '-t',
      targetDur.toFixed(3),
      '-c:v',
      'libx264',
      '-preset',
      'medium',
      '-crf',
      '18',
      '-pix_fmt',
      'yuv420p',
      '-r',
      '30',
      '-c:a',
      'aac',
      '-ar',
      '44100',
      '-ac',
      '2',
      '-b:a',
      '128k',
      finalMp4,
    ],
    { stdio: 'ignore' },
  )
  return {
    mp4: finalMp4,
    durationSec: probeDurationSec(finalMp4),
    voiceDurationSec: outroVoiceDur,
    voiceDelaySec: 0.45,
    outroText,
  }
}

export function buildYouTubeThumbnailHtml({
  badge = 'AD STUDIO WALKTHROUGH',
  headline = 'How Ad Studio Works',
  highlight = '',
  subheadline = '',
  previewImagePath = null,
  chips = [],
} = {}) {
  const { tileB64 } = loadBrandAssetsBase64()
  const previewB64 =
    previewImagePath && existsSync(previewImagePath) ? readFileSync(previewImagePath).toString('base64') : null
  const previewMime = previewImagePath?.toLowerCase().endsWith('.png') ? 'image/png' : 'image/jpeg'
  const hasPreview = Boolean(previewB64)
  const safeChips = (Array.isArray(chips) ? chips : []).slice(0, 3)

  const rightVisual = hasPreview
    ? `<div class="preview-frame">
        <div class="preview-bar"><span class="d r"></span><span class="d y"></span><span class="d g"></span><span class="url">theLeadRouter Ad Studio</span></div>
        <img src="data:${previewMime};base64,${previewB64}" alt="Product screen" />
      </div>`
    : `<div class="metric-stack">
        ${safeChips
          .map(
            (label, i) => `<div class="metric-card">
              <div class="metric-idx">0${i + 1}</div>
              <div class="metric-label">${escapeHtml(label)}</div>
            </div>`,
          )
          .join('')}
      </div>`

  return `<!doctype html><html><head><meta charset="utf-8"><style>
${sharedBrandCss({ width: 1280, height: 720 })}
.glow-left { top: -120px; left: -120px; width: 760px; height: 760px; }
.glow-right { bottom: -160px; right: -80px; width: 620px; height: 620px; opacity: 0.7; }
.wrap {
  position: relative; z-index: 2; width: 100%; height: 100%;
  display: grid; grid-template-columns: ${hasPreview ? '1.08fr 0.92fr' : '1.15fr 0.85fr'};
  gap: 36px; padding: 50px 58px 56px; align-items: center;
}
.left { display: flex; flex-direction: column; align-items: flex-start; justify-content: space-between; height: 100%; }
.top-row { display: flex; align-items: center; gap: 14px; }
.brand-lock { display: flex; align-items: center; gap: 11px; }
.brand-lock img { width: 42px; height: 42px; border-radius: 10px; box-shadow: 0 6px 20px rgba(16,185,129,0.32); }
.brand-lock span { font-size: 25px; font-weight: 800; letter-spacing: -0.025em; }
.brand-lock .g { color: #34d399; }
.brand-lock .sub-pill {
  padding: 4px 11px; border-radius: 999px;
  background: rgba(16,185,129,0.16); border: 1px solid rgba(52,211,153,0.45);
  color: #6ee7b7; font-size: 12px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;
}
.pill {
  display: inline-flex; align-items: center; gap: 9px; padding: 10px 20px; border-radius: 999px;
  background: rgba(16,185,129,0.16); border: 2px solid rgba(52,211,153,0.55);
  color: #34d399; font-size: 16px; font-weight: 800; letter-spacing: 0.11em; text-transform: uppercase;
}
.pill .dot { width: 9px; height: 9px; border-radius: 999px; background: #10b981; box-shadow: 0 0 12px #10b981; }
.copy { margin: auto 0; padding: 16px 0; }
h1 {
  margin: 0; font-size: 76px; line-height: 1.03; letter-spacing: -0.018em; color: #ffffff;
  text-shadow: 0 8px 30px rgba(0,0,0,0.45);
}
.hl-accent { display: block; margin-top: 6px; }
.sub {
  margin: 20px 0 0; font-size: 25px; line-height: 1.32; color: #d4d4d8; font-weight: 500;
  max-width: 600px;
}
.footer-tag {
  display: inline-flex; align-items: center; gap: 10px; font-size: 19px; font-weight: 700;
  color: #a1a1aa; letter-spacing: 0.01em;
}
.footer-tag .em { color: #34d399; }
.right { display: flex; align-items: center; justify-content: center; height: 100%; padding-bottom: 34px; }
.preview-frame {
  width: 100%; border-radius: 20px; overflow: hidden;
  background: #18181b; border: 2px solid rgba(52,211,153,0.45);
  box-shadow: 0 28px 70px rgba(0,0,0,0.65), 0 0 44px rgba(16,185,129,0.18);
  transform: perspective(1200px) rotateY(-5deg) rotateX(1.5deg);
}
.preview-bar {
  height: 34px; padding: 0 14px; background: #111114; border-bottom: 1px solid rgba(255,255,255,0.08);
  display: flex; align-items: center; gap: 7px;
}
.preview-bar .d { width: 10px; height: 10px; border-radius: 50%; background: #3f3f46; }
.preview-bar .d.g { background: #10b981; }
.preview-bar .url { margin-left: 8px; font-size: 13px; color: #a1a1aa; font-weight: 600; }
.preview-frame img { display: block; width: 100%; height: 340px; object-fit: cover; object-position: top left; }
.metric-stack { width: 100%; display: flex; flex-direction: column; gap: 18px; }
.metric-card {
  display: flex; align-items: center; gap: 18px; padding: 22px 24px; border-radius: 18px;
  background: linear-gradient(135deg, rgba(24,24,27,0.96), rgba(16,185,129,0.1));
  border: 1.5px solid rgba(52,211,153,0.38);
  box-shadow: 0 18px 40px rgba(0,0,0,0.45);
}
.metric-idx {
  width: 46px; height: 46px; border-radius: 12px; flex-shrink: 0;
  display: flex; align-items: center; justify-content: center;
  background: rgba(16,185,129,0.18); border: 1.5px solid rgba(52,211,153,0.5);
  color: #34d399; font-size: 20px; font-weight: 800;
}
.metric-label { font-size: 25px; font-weight: 700; color: #f4f4f5; line-height: 1.2; }
</style></head><body>
<div class="canvas">
  <div class="dots"></div>
  <div class="glow glow-left"></div>
  <div class="glow glow-right"></div>
  <div class="wrap">
    <div class="left">
      <div class="top-row">
        <div class="brand-lock"><img src="data:image/png;base64,${tileB64}" alt="LR" /><span>theLead<span class="g">Router</span></span><span class="sub-pill">Ad Studio</span></div>
      </div>
      <div class="copy">
        <div class="pill" style="margin-bottom:20px"><span class="dot"></span>${escapeHtml(badge)}</div>
        <h1 class="serif">${escapeHtml(headline)}${highlight ? `<span class="hl-accent em-grad">${escapeHtml(highlight)}</span>` : ''}</h1>
        ${subheadline ? `<p class="sub">${escapeHtml(subheadline)}</p>` : ''}
      </div>
      <div class="footer-tag"><span class="em">theleadrouter.com</span> · Operators Guide</div>
    </div>
    <div class="right">${rightVisual}</div>
  </div>
  <div class="bottom-bar"></div>
</div></body></html>`
}

export function renderYouTubeThumbnailJpg({
  badge,
  headline,
  highlight,
  subheadline,
  previewImagePath = null,
  chips = [],
  outJpgPath,
}) {
  mkdirSync(dirname(outJpgPath), { recursive: true })
  const htmlPath = `${outJpgPath}.html`
  const pngPath = `${outJpgPath}.png`
  const html = buildYouTubeThumbnailHtml({
    badge,
    headline,
    highlight,
    subheadline,
    previewImagePath,
    chips,
  })
  writeFileSync(htmlPath, html, 'utf8')
  const sess = `thumb-${Date.now()}-${Math.floor(Math.random() * 9999)}`
  try {
    execFileSync('agent-browser', ['--session', sess, 'set', 'viewport', '1280', '720', '1'], { stdio: 'ignore' })
    execFileSync('agent-browser', ['--session', sess, 'open', `file://${resolve(htmlPath)}`], { stdio: 'ignore' })
    execFileSync('agent-browser', ['--session', sess, 'wait', '250'], { stdio: 'ignore' })
    execFileSync('agent-browser', ['--session', sess, 'screenshot', pngPath], { stdio: 'ignore' })
  } finally {
    try {
      execFileSync('agent-browser', ['--session', sess, 'close'], { stdio: 'ignore' })
    } catch {}
  }
  execFileSync('ffmpeg', ['-y', '-i', pngPath, '-vf', 'scale=1280:720', '-q:v', '2', outJpgPath], { stdio: 'ignore' })
  return outJpgPath
}

export function concatClipsMp4(clipPaths, outMp4) {
  const args = ['-y']
  for (const p of clipPaths) args.push('-i', p)
  const streams = clipPaths.map((_, i) => `[${i}:v:0][${i}:a:0]`).join('')
  args.push(
    '-filter_complex',
    `${streams}concat=n=${clipPaths.length}:v=1:a=1[v][a]`,
    '-map',
    '[v]',
    '-map',
    '[a]',
    '-c:v',
    'libx264',
    '-preset',
    'medium',
    '-crf',
    '19',
    '-pix_fmt',
    'yuv420p',
    '-r',
    '30',
    '-movflags',
    '+faststart',
    '-c:a',
    'aac',
    '-ar',
    '44100',
    '-ac',
    '2',
    '-b:a',
    '128k',
    outMp4,
  )
  execFileSync('ffmpeg', args, { stdio: 'ignore' })
  return { mp4: outMp4, durationSec: probeDurationSec(outMp4) }
}
