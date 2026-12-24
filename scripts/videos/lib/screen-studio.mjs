import { execFileSync } from 'node:child_process'
import { writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { deflateSync } from 'node:zlib'

export const VIEWPORT_WIDTH = 1280
export const VIEWPORT_HEIGHT = 800
export const VIEWPORT_SCALE = 2
export const OUT_WIDTH = 1920
export const OUT_HEIGHT = 1080
export const OUT_FPS = 30
export const WINDOW_WIDTH = 1568
export const WINDOW_HEIGHT = 980
export const WINDOW_RADIUS = 20

const clamp = (v, min, max) => Math.max(min, Math.min(max, v))
const num = (v) => Number(v.toFixed(5))

/**
 * Inert click-ripple overlay injected during Screen Studio recording.
 * Invisible to accessibility trees (`aria-hidden="true"`, `pointer-events: none`).
 */
export const SCREEN_STUDIO_RIPPLE_INIT_JS = `(() => {
  if (window.__lrScreenStudioReady) return true;
  window.__lrScreenStudioReady = true;
  const style = document.createElement('style');
  style.setAttribute('data-lr-screen-studio', '1');
  style.textContent = \`
    @keyframes lr-click-ripple {
      0% { transform: translate(-50%, -50%) scale(0.35); opacity: 0.92; }
      100% { transform: translate(-50%, -50%) scale(2.15); opacity: 0; }
    }
    .lr-click-ripple-ring {
      position: fixed;
      width: 34px;
      height: 34px;
      border-radius: 9999px;
      border: 2.5px solid rgba(154, 183, 255, 0.95);
      background: rgba(41, 90, 212, 0.28);
      box-shadow: 0 0 0 1px rgba(255, 255, 255, 0.75);
      pointer-events: none;
      z-index: 2147483647;
      animation: lr-click-ripple 480ms cubic-bezier(0.22, 1, 0.36, 1) forwards;
    }
  \`;
  document.head.appendChild(style);
  const spawn = (ev) => {
    const ring = document.createElement('div');
    ring.className = 'lr-click-ripple-ring';
    ring.setAttribute('aria-hidden', 'true');
    ring.style.left = ev.clientX + 'px';
    ring.style.top = ev.clientY + 'px';
    document.body.appendChild(ring);
    window.setTimeout(() => ring.remove(), 520);
  };
  window.addEventListener('pointerdown', spawn, { capture: true, passive: true });
  return true;
})()`

/**
 * Build a safe browser-side expression returning `{ x, y, width, height, matchedText }`
 * in CSS viewport pixels for a CSS selector or visible text inside `main`, or `null`.
 */
export function buildTargetBoxEvalJs({ selector = null, text = null, offsetX = 0, offsetY = 0 } = {}) {
  const selJson = JSON.stringify(selector ?? null)
  const textJson = JSON.stringify(text ?? null)
  const ox = Number.isFinite(Number(offsetX)) ? Math.round(Number(offsetX)) : 0
  const oy = Number.isFinite(Number(offsetY)) ? Math.round(Number(offsetY)) : 0
  return `(() => {
    const sel = ${selJson};
    const txt = ${textJson};
    const ox = ${ox};
    const oy = ${oy};
    const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
    const isVisible = (node) => {
      if (!node || !(node instanceof Element)) return false;
      const cs = window.getComputedStyle(node);
      if (cs.display === 'none' || cs.visibility === 'hidden' || Number(cs.opacity) === 0) return false;
      const r = node.getBoundingClientRect();
      return r.width > 4 && r.height > 4 && r.bottom > 4 && r.top < window.innerHeight - 4 && r.right > 4 && r.left < window.innerWidth - 4;
    };
    const measureTightRect = (node, needle) => {
      const elRect = node.getBoundingClientRect();
      const tag = (node.tagName || '').toLowerCase();
      const isInteractiveBox = tag === 'button' || tag === 'input' || tag === 'select' || tag === 'textarea' || node.getAttribute('role') === 'tab';
      if (isInteractiveBox) return elRect;
      try {
        const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
        let tn = walker.nextNode();
        let bestRect = null;
        while (tn) {
          const raw = tn.nodeValue || '';
          const t = norm(raw);
          if (t && (!needle || t.includes(needle))) {
            const range = document.createRange();
            if (needle) {
              const lowerRaw = raw.toLowerCase();
              const idx = lowerRaw.indexOf(needle);
              if (idx !== -1) {
                range.setStart(tn, idx);
                range.setEnd(tn, Math.min(raw.length, idx + needle.length));
              } else {
                range.selectNodeContents(tn);
              }
            } else {
              range.selectNodeContents(tn);
            }
            const rr = range.getBoundingClientRect();
            if (rr.width > 4 && rr.height > 4) {
              bestRect = rr;
              break;
            }
          }
          tn = walker.nextNode();
        }
        if (bestRect && bestRect.width < elRect.width * 0.85) {
          return bestRect;
        }
      } catch {}
      return elRect;
    };

    let el = null;
    const needle = txt ? norm(txt) : '';
    if (sel) {
      try {
        const matches = Array.from(document.querySelectorAll(sel));
        el = matches.find((m) => isVisible(m)) || null;
      } catch {}
    }
    if (!el && needle) {
      const root = document.querySelector('main') || document.body;
      const all = Array.from(root.querySelectorAll('h1,h2,h3,h4,h5,button,a,[role="tab"],th,td,dt,dd,li,label,p,span,strong,em,b,code,small,div'));
      const scored = [];
      for (const node of all) {
        if (!isVisible(node)) continue;
        const t = norm(node.textContent);
        if (!t || !t.includes(needle)) continue;
        const hasMatchingChild = Array.from(node.children).some((ch) => isVisible(ch) && norm(ch.textContent).includes(needle));
        if (hasMatchingChild) continue;
        const r = node.getBoundingClientRect();
        const tier = t === needle ? 0 : t.startsWith(needle) ? 1 : 2;
        scored.push({ node, tier, top: r.top, area: r.width * r.height });
      }
      scored.sort((a, b) => a.tier - b.tier || a.top - b.top || a.area - b.area);
      el = scored[0]?.node || null;
    }
    if (!el) return null;
    const r = measureTightRect(el, needle || null);
    if (r.width <= 0 || r.height <= 0) return null;
    return JSON.stringify({
      x: Math.round(r.left + r.width / 2 + ox),
      y: Math.round(r.top + r.height / 2 + oy),
      width: Math.round(r.width),
      height: Math.round(r.height),
      matchedText: norm(el.textContent).slice(0, 80),
    });
  })()`
}

export function normalizeCameraEvents(
  rawEvents,
  {
    totalDurationSec,
    viewportWidth = VIEWPORT_WIDTH,
    viewportHeight = VIEWPORT_HEIGHT,
    defaultZoom = 1.52,
    easeInSec = 0.55,
    holdSec = 3.0,
    easeOutSec = 0.65,
    panSec = 0.45,
    mergeGapSec = 0.6,
  } = {},
) {
  const safeTotal = Math.max(0.5, Number(totalDurationSec ?? 0))
  const cleaned = (rawEvents ?? [])
    .filter((e) => e && Number.isFinite(Number(e.timeSec)) && Number.isFinite(Number(e.x)) && Number.isFinite(Number(e.y)))
    .map((e) => {
      const eIn = clamp(Number(e.easeInSec ?? easeInSec), 0.15, 1.5)
      const eOut = clamp(Number(e.easeOutSec ?? easeOutSec), 0.15, 1.5)
      const hold = clamp(Number(e.holdSec ?? holdSec), 0.4, 30)
      const zoom = clamp(Number(e.zoom ?? defaultZoom), 1.05, 2.25)
      const peakStart = clamp(Number(e.timeSec), 0, Math.max(0, safeTotal - 0.3))
      const startSec = clamp(peakStart - eIn * 0.65, 0, Math.max(0, safeTotal - 0.5))
      const maxZoomInEnd = Math.max(startSec + 0.1, safeTotal - eOut - 0.15)
      const zoomInEndSec = clamp(startSec + eIn, startSec + 0.1, maxZoomInEnd)
      const maxHoldEnd = Math.max(zoomInEndSec + 0.1, safeTotal - eOut)
      const holdEndSec = clamp(Math.max(zoomInEndSec + 0.25, peakStart + hold), zoomInEndSec + 0.1, maxHoldEnd)
      const endSec = clamp(holdEndSec + eOut, holdEndSec + 0.1, safeTotal)
      return {
        startSec,
        zoomInEndSec,
        holdEndSec,
        endSec,
        easeOutSec: eOut,
        target: {
          atSec: zoomInEndSec,
          normX: clamp(Number(e.x) / viewportWidth, 0.05, 0.95),
          normY: clamp(Number(e.y) / viewportHeight, 0.05, 0.95),
          zoom,
        },
      }
    })
    .filter((s) => s.endSec - s.startSec >= 0.5)
    .sort((a, b) => a.startSec - b.startSec)

  if (cleaned.length === 0) return []

  const segments = []
  for (const item of cleaned) {
    const prev = segments[segments.length - 1]
    if (prev && item.startSec <= prev.holdEndSec + mergeGapSec) {
      const panStart = Math.max(prev.targets[prev.targets.length - 1].endPanSec, item.startSec)
      const panEnd = Math.min(safeTotal - item.easeOutSec, panStart + panSec)
      prev.targets.push({
        startPanSec: panStart,
        endPanSec: Math.max(panStart + 0.08, panEnd),
        normX: item.target.normX,
        normY: item.target.normY,
        zoom: item.target.zoom,
      })
      prev.holdEndSec = Math.max(prev.holdEndSec, item.holdEndSec)
      prev.endSec = clamp(prev.holdEndSec + item.easeOutSec, prev.holdEndSec + 0.1, safeTotal)
    } else {
      segments.push({
        startSec: item.startSec,
        zoomInEndSec: item.zoomInEndSec,
        holdEndSec: item.holdEndSec,
        endSec: item.endSec,
        targets: [
          {
            startPanSec: item.startSec,
            endPanSec: item.zoomInEndSec,
            normX: item.target.normX,
            normY: item.target.normY,
            zoom: item.target.zoom,
          },
        ],
      })
    }
  }

  return segments
}

function ffmpegSmoothstep(frameVar, f0, f1) {
  const span = Math.max(1, f1 - f0)
  const u = `clip((${frameVar}-${f0})/${span},0,1)`
  return `(${u}*${u}*(3-2*${u}))`
}

function buildChainedFieldExpr(targets, field, fps) {
  let expr = String(num(targets[0][field]))
  for (let i = 1; i < targets.length; i++) {
    const prevVal = num(targets[i - 1][field])
    const currVal = num(targets[i][field])
    const delta = num(currVal - prevVal)
    if (Math.abs(delta) < 0.0001) continue
    const f0 = Math.round(targets[i].startPanSec * fps)
    const f1 = Math.max(f0 + 1, Math.round(targets[i].endPanSec * fps))
    expr = `(${expr}+(${delta})*${ffmpegSmoothstep('in', f0, f1)})`
  }
  return expr
}

export function buildZoompanExpressions(segments, { fps = OUT_FPS } = {}) {
  if (!segments || segments.length === 0) {
    return {
      z: '1',
      x: '(iw-iw/zoom)/2',
      y: '(ih-ih/zoom)/2',
    }
  }

  const zTerms = []
  const cxTerms = []
  const cyTerms = []

  for (const seg of segments) {
    const fStart = Math.round(seg.startSec * fps)
    const fInEnd = Math.max(fStart + 1, Math.round(seg.zoomInEndSec * fps))
    const fHoldEnd = Math.max(fInEnd, Math.round(seg.holdEndSec * fps))
    const fEnd = Math.max(fHoldEnd + 1, Math.round(seg.endSec * fps))

    const active = `between(in,${fStart},${fEnd})`
    const envIn = ffmpegSmoothstep('in', fStart, fInEnd)
    const envOut = `(1-${ffmpegSmoothstep('in', fHoldEnd, fEnd)})`
    const env = `if(lt(in,${fInEnd}),${envIn},if(gt(in,${fHoldEnd}),${envOut},1))`

    const zTarget = buildChainedFieldExpr(seg.targets, 'zoom', fps)
    const cxTarget = buildChainedFieldExpr(seg.targets, 'normX', fps)
    const cyTarget = buildChainedFieldExpr(seg.targets, 'normY', fps)

    zTerms.push(`(${active}*((${zTarget})-1)*${env})`)
    cxTerms.push(`(${active}*((${cxTarget})-0.5)*${env})`)
    cyTerms.push(`(${active}*((${cyTarget})-0.5)*${env})`)
  }

  const zExpr = `1+${zTerms.join('+')}`
  const cxExpr = `(0.5+${cxTerms.join('+')})`
  const cyExpr = `(0.5+${cyTerms.join('+')})`

  return {
    z: zExpr,
    x: `clip(iw*${cxExpr}-iw/zoom/2,0,iw-iw/zoom)`,
    y: `clip(ih*${cyExpr}-ih/zoom/2,0,ih-ih/zoom)`,
  }
}

const CRC_TABLE = (() => {
  const table = new Uint32Array(256)
  for (let i = 0; i < 256; i++) {
    let c = i
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
    table[i] = c >>> 0
  }
  return table
})()

function crc32(buf) {
  let c = 0xffffffff
  for (let i = 0; i < buf.length; i++) {
    c = CRC_TABLE[(c ^ buf[i]) & 0xff] ^ (c >>> 8)
  }
  return (c ^ 0xffffffff) >>> 0
}

function pngChunk(type, data) {
  const len = Buffer.alloc(4)
  len.writeUInt32BE(data.length, 0)
  const typeBuf = Buffer.from(type, 'ascii')
  const crcBuf = Buffer.alloc(4)
  crcBuf.writeUInt32BE(crc32(Buffer.concat([typeBuf, data])), 0)
  return Buffer.concat([len, typeBuf, data, crcBuf])
}

function encodePng({ width, height, channels, pixels }) {
  const sig = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10])
  const ihdr = Buffer.alloc(13)
  ihdr.writeUInt32BE(width, 0)
  ihdr.writeUInt32BE(height, 4)
  ihdr[8] = 8
  ihdr[9] = channels === 4 ? 6 : channels === 3 ? 2 : 0
  const stride = width * channels
  const raw = Buffer.alloc(height * (stride + 1))
  for (let y = 0; y < height; y++) {
    const row = y * (stride + 1)
    raw[row] = 0
    pixels.copy(raw, row + 1, y * stride, (y + 1) * stride)
  }
  return Buffer.concat([
    sig,
    pngChunk('IHDR', ihdr),
    pngChunk('IDAT', deflateSync(raw, { level: 3 })),
    pngChunk('IEND', Buffer.alloc(0)),
  ])
}

function roundedRectSdf(px, py, cx, cy, halfW, halfH, r) {
  const qx = Math.abs(px - cx) - (halfW - r)
  const qy = Math.abs(py - cy) - (halfH - r)
  const outDist = Math.hypot(Math.max(qx, 0), Math.max(qy, 0))
  const inDist = Math.min(Math.max(qx, qy), 0)
  return outDist + inDist - r
}

export function generateScreenStudioBackdropPng({
  width = OUT_WIDTH,
  height = OUT_HEIGHT,
  winWidth = WINDOW_WIDTH,
  winHeight = WINDOW_HEIGHT,
  radius = WINDOW_RADIUS,
} = {}) {
  const pixels = Buffer.alloc(width * height * 3)
  const winCx = width / 2
  const winCy = height / 2
  const halfW = winWidth / 2
  const halfH = winHeight / 2
  const shadowCy = winCy + 18
  const shadowBlur = 38

  for (let y = 0; y < height; y++) {
    const ny = y / (height - 1)
    for (let x = 0; x < width; x++) {
      const nx = x / (width - 1)
      const diag = nx * 0.65 + ny * 0.35

      let r = 21 + diag * 5
      let g = 24 + diag * 6
      let b = 31 + diag * 9

      const d1 = Math.hypot((nx - 0.14) * 1.45, ny - 0.12)
      const glow1 = Math.max(0, 1 - d1 * 1.35) ** 2
      r += glow1 * 22
      g += glow1 * 48
      b += glow1 * 116

      const d2 = Math.hypot((nx - 0.86) * 1.35, ny - 0.86)
      const glow2 = Math.max(0, 1 - d2 * 1.35) ** 2
      r += glow2 * 28
      g += glow2 * 60
      b += glow2 * 144

      const gx = (x % 36) - 18
      const gy = (y % 36) - 18
      const dotDist = Math.hypot(gx, gy)
      if (dotDist < 1.8) {
        const dotAlpha = clamp(1 - dotDist / 1.8, 0, 1) * 0.07
        r += dotAlpha * (232 - r)
        g += dotAlpha * (236 - g)
        b += dotAlpha * (243 - b)
      }

      const sd = roundedRectSdf(x, y, winCx, shadowCy, halfW + 4, halfH + 4, radius + 4)
      if (sd < shadowBlur) {
        const shadowFactor = sd <= 0 ? 1 : Math.exp(-(sd * sd) / (2 * (shadowBlur * 0.42) ** 2))
        const darken = 1 - shadowFactor * 0.68
        r *= darken
        g *= darken
        b *= darken
      }

      const wd = roundedRectSdf(x, y, winCx, winCy, halfW, halfH, radius)
      if (wd > -0.5 && wd < 1.8) {
        const rim = 1 - Math.abs(wd - 0.6) / 1.2
        r += rim * 42
        g += rim * 76
        b += rim * 155
      }

      if (height >= 400 && y >= height - 6) {
        r = 41
        g = 90
        b = 212
      }

      const idx = (y * width + x) * 3
      pixels[idx] = clamp(Math.round(r), 0, 255)
      pixels[idx + 1] = clamp(Math.round(g), 0, 255)
      pixels[idx + 2] = clamp(Math.round(b), 0, 255)
    }
  }

  return encodePng({ width, height, channels: 3, pixels })
}

export function generateRoundedWindowMaskPng({
  width = WINDOW_WIDTH,
  height = WINDOW_HEIGHT,
  radius = WINDOW_RADIUS,
} = {}) {
  const pixels = Buffer.alloc(width * height)
  const cx = (width - 1) / 2
  const cy = (height - 1) / 2
  const halfW = width / 2
  const halfH = height / 2

  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const d = roundedRectSdf(x, y, cx, cy, halfW, halfH, radius)
      const alpha = clamp(0.5 - d / 1.5, 0, 1)
      pixels[y * width + x] = Math.round(alpha * 255)
    }
  }

  return encodePng({ width, height, channels: 1, pixels })
}

export function buildScreenStudioFilterGraph({
  style = 'screen-studio',
  segments = [],
  padSec = 0.6,
  fps = OUT_FPS,
} = {}) {
  const safePad = Math.max(0, Number(padSec)).toFixed(2)

  if (style === 'flat') {
    return `[0:v]fps=${fps},scale=1280:800:force_original_aspect_ratio=decrease,pad=1280:800:(ow-iw)/2:(oh-ih)/2,tpad=stop_mode=clone:stop_duration=${safePad},format=yuv420p[vout]`
  }

  const expr = buildZoompanExpressions(segments, { fps })
  const winW = style === 'zoom-only' ? VIEWPORT_WIDTH : WINDOW_WIDTH
  const winH = style === 'zoom-only' ? VIEWPORT_HEIGHT : WINDOW_HEIGHT
  const zp = `zoompan=z='${expr.z}':x='${expr.x}':y='${expr.y}':d=1:s=${winW}x${winH}:fps=${fps}`

  if (style === 'zoom-only') {
    return `[0:v]fps=${fps},tpad=stop_mode=clone:stop_duration=${safePad},${zp},format=yuv420p[vout]`
  }

  return [
    `[0:v]fps=${fps},tpad=stop_mode=clone:stop_duration=${safePad},${zp},format=rgba[zoomed];`,
    `[3:v]format=gray[mask];`,
    `[zoomed][mask]alphamerge[rounded];`,
    `[2:v][rounded]overlay=(W-w)/2:(H-h)/2:shortest=1,format=yuv420p[vout]`,
  ].join('\n')
}

export function renderScreenStudioVideo({
  rawVideoPath,
  audioPath,
  outDir,
  outVideoPath,
  cameraEvents = [],
  totalDurationSec,
  targetDurationSec = null,
  padSec = 0.6,
  style = 'screen-studio',
  filterFileName = 'screen-studio-filter.txt',
}) {
  const effectiveDuration = targetDurationSec
    ? Math.max(0.5, Number(targetDurationSec))
    : Math.max(0.5, Number(totalDurationSec ?? 0))
  const segments = normalizeCameraEvents(cameraEvents, { totalDurationSec: effectiveDuration })
  const filterText = buildScreenStudioFilterGraph({ style, segments, padSec, fps: OUT_FPS })
  const filterScriptPath = join(outDir, filterFileName)
  writeFileSync(filterScriptPath, `${filterText}\n`, 'utf8')

  const inputs = ['-i', resolve(rawVideoPath), '-i', resolve(audioPath)]
  if (style === 'screen-studio') {
    const backdropPath = join(outDir, 'screen-studio-backdrop.png')
    const maskPath = join(outDir, 'screen-studio-window-mask.png')
    writeFileSync(backdropPath, generateScreenStudioBackdropPng())
    writeFileSync(maskPath, generateRoundedWindowMaskPng())
    inputs.push(
      '-framerate',
      String(OUT_FPS),
      '-loop',
      '1',
      '-i',
      resolve(backdropPath),
      '-framerate',
      String(OUT_FPS),
      '-loop',
      '1',
      '-i',
      resolve(maskPath),
    )
  }

  const durationArgs = targetDurationSec ? ['-t', Number(targetDurationSec).toFixed(3)] : ['-shortest']

  execFileSync(
    'ffmpeg',
    [
      '-y',
      ...inputs,
      '-filter_complex_script',
      resolve(filterScriptPath),
      '-map',
      '[vout]',
      '-map',
      '1:a:0',
      '-c:v',
      'libx264',
      '-preset',
      'medium',
      '-crf',
      '20',
      '-pix_fmt',
      'yuv420p',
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
      ...durationArgs,
      resolve(outVideoPath),
    ],
    { stdio: 'ignore' },
  )

  return { segments, filterScriptPath }
}

export function concatRenderedBeats({ beatVideoPaths, outVideoPath }) {
  if (!beatVideoPaths || beatVideoPaths.length === 0) {
    throw new Error('concatRenderedBeats requires at least one beat clip')
  }
  if (beatVideoPaths.length === 1) {
    execFileSync(
      'ffmpeg',
      ['-y', '-i', resolve(beatVideoPaths[0]), '-c', 'copy', '-movflags', '+faststart', resolve(outVideoPath)],
      { stdio: 'ignore' },
    )
    return
  }
  const inputs = []
  const streamRefs = []
  for (let i = 0; i < beatVideoPaths.length; i++) {
    inputs.push('-i', resolve(beatVideoPaths[i]))
    streamRefs.push(`[${i}:v:0][${i}:a:0]`)
  }
  const filter = `${streamRefs.join('')}concat=n=${beatVideoPaths.length}:v=1:a=1[v][a]`
  execFileSync(
    'ffmpeg',
    [
      '-y',
      ...inputs,
      '-filter_complex',
      filter,
      '-map',
      '[v]',
      '-map',
      '[a]',
      '-c:v',
      'libx264',
      '-preset',
      'medium',
      '-crf',
      '20',
      '-pix_fmt',
      'yuv420p',
      '-r',
      String(OUT_FPS),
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
      resolve(outVideoPath),
    ],
    { stdio: 'ignore' },
  )
}
