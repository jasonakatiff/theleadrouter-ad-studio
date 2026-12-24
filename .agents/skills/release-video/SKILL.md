---
name: release-video
description: Create, record, visually verify, and publish branded theLeadRouter Ad Studio walkthrough videos and 9:16 Shorts using Mike Mills (ElevenLabs v4), Screen Studio auto-zoom, animated Emerald motion frames, 1280x720 thumbnails, and R2 + in-app catalog publishing. Use when creating or refreshing welcome or feature walkthrough videos for Ad Studio.
---

# Ad Studio Video Walkthrough Production & Publishing Workflow

Use this skill whenever creating a new walkthrough video or refreshing an existing walkthrough after UI changes in `jasonakatiff/theleadrouter-ad-studio`.

## Locked Production Standards (DO NOT deviate)

| Setting | Standard |
|---|---|
| **Voice** | **Mike Mills — eLearning & Training** (`FGr8QGkaG37Ub1YI8tEG`) on ElevenLabs **`eleven_v4`** (`stability: 0.5, similarity_boost: 0.8`). |
| **Voice Key** | Pass `ELEVENLABS_API_KEY` in child-process environment memory only. Never write secrets to `.env*` files or print secret values. |
| **R2 Media Hosting** | `https://videos.theleadrouter.com/ad-studio/<video-id>/v<n>/` (`R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`, `R2_PUBLIC_BASE_URL`). |
| **Self-Hosted Player CORS Rule** | Never put `crossOrigin="anonymous"` on `<video>` in Ad Studio (self-hosted domains vary). Always commit WebVTT captions to `frontend/public/videos/<video-id>.vtt` (`localCaptionsPath: "/videos/<video-id>.vtt"`) so `<track>` loads same-origin everywhere while R2 hosts `video.mp4`, `poster.jpg`, `thumb-1280x720.jpg`, and `captions.vtt`. |
| **Pronunciation Guard** | Always pass spoken narration through `normalizeTtsPronunciation()` (`route`/`routes` → `rout`/`routs`, `DID`/`DIDs` → `D-I-D`/`D-I-Ds`, `Akatiff` → `Ack-a-tiff` in spoken TTS only; keep captions and storyboards spelled normally). |
| **Motion & Backdrop Palette** | Unified Emerald (`#34d399` / `#10b981` / `#059669`) on `#09090b` dark zinc + 36px dot grid + `DM Serif Display` (400) + `DM Sans` + `scripts/videos/assets/lr-tile.png` (`theLeadRouter` + `Ad Studio` pill). **NEVER** use `#22c55e` or `#16a34a`. Record Ad Studio UI in dark theme (`breadwinner:appearance = "dark"`). |
| **Thumbnails (16:9)** | Auto-generated high-contrast 1280×720 branded thumbnails via `scripts/videos/generate-thumbnails.mjs` or `record-walkthrough.mjs` (left-weighted 2-line hook, episode badge, right-side framed UI screenshot, bottom-right safe zone). |
| **Public Hygiene Gate** | All storyboards, seeders, captions, and catalog entries must pass `python3 scripts/check_public_hygiene.py` (`findings: []`) and `CUSTOMER_COPY_DENYLIST` (zero personal home paths, zero internal emails, zero hosted deployment domains). |
| **Mandatory Watch-QC + Content-Reality Gate** | Always **pre-verify every live UI route via `agent-browser` screenshots BEFORE recording**, use a real isolated localhost `test_delivery_*` PostgreSQL database seeded via `scripts/videos/seed_demo_workspace.py` (never frontend API stubs), and visually inspect `video.mp4`, `contact-sheet.jpg`, and `thumb-1280x720.jpg`. Zero empty/all-zero tables, zero disabled narrated controls, zero connection error banners. |

---

## Step 1: Seed an Isolated Local Demo Workspace

Start an isolated local `test_delivery_video_demo` PostgreSQL database, run `backend/startup.py` (`bootstrap_database`), and populate rich synthetic ad, creative tag, queue, and performance pattern data:

```bash
python3 scripts/videos/seed_demo_workspace.py
```

Start FastAPI and Vite on free localhost ports (`DEV_API_PROXY_TARGET=http://127.0.0.1:<backend_port>`), record exact PIDs, and tear down those exact PIDs when finished.

---

## Step 2: Author & Validate the Storyboard

Create or update `scripts/videos/storyboards/<video-id>.json`, then validate without secrets:

```bash
node scripts/videos/record-walkthrough.mjs \
  --storyboard scripts/videos/storyboards/<video-id>.json \
  --validate-only
```

Every beat must specify:
- `route`: real React Router path starting with `/` (prefer database-backed routes; avoid `/overview` unless live ad-network OAuth tokens are configured)
- `assertHeading` or `assertSelector`
- Optional `setupStep` (`"welcome"`, `"providers"`, `"brand"`, or `"create"`) when recording `/setup`
- Scoped `actions` (`focus`, `findTextClick`, `scroll`, `wait`, or `click` scoped to `main ...`, `[data-testid=...]`, or `[aria-label=...]`)
- Spoken `narration` (front-load the core operator workflow and positioning in the opening 15 seconds)

---

## Step 3: Pre-Verify Live Screens & Record with Mike Mills (`eleven_v4`)

1. Open every storyboard route in `agent-browser` at `1280x800 @ 2x` in dark mode and inspect screenshots before running ElevenLabs synthesis.
2. Record and compose with branded Emerald intro + Screen Studio walkthrough + branded Emerald outro:

```bash
node scripts/videos/record-walkthrough.mjs \
  --storyboard scripts/videos/storyboards/<video-id>.json \
  --base-url http://127.0.0.1:<frontend_port> \
  --out-dir /tmp/ad-studio-videos/<video-id>
```

3. Inspect `video.mp4` (audio + video streams), `contact-sheet.jpg`, `thumb-1280x720.jpg`, and `captions.vtt`. Fix and re-record if any card is clipped, empty, or out of sync.

---

## Step 4: Publish to Cloudflare R2 & Update In-App Catalog

```bash
node scripts/videos/publish-video.mjs \
  --storyboard scripts/videos/storyboards/<video-id>.json \
  --manifest /tmp/ad-studio-videos/<video-id>/recording-manifest.json
```

This uploads versioned assets to `https://videos.theleadrouter.com/ad-studio/<video-id>/v<n>/`, writes `frontend/src/content/videos/<video-id>.json`, and writes same-origin captions to `frontend/public/videos/<video-id>.vtt`.

Finish by running `python3 scripts/check_public_hygiene.py`, `npm run test:unit`, and `npm run build` in `frontend/`.
