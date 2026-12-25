---
name: release-video
description: Create, record, visually verify, and publish branded Ad Studio walkthrough and feature-release videos using Mike Mills (ElevenLabs v4), Screen Studio auto-zoom, animated Ad Studio Cobalt Blue motion frames, 1280x720 thumbnails, R2 hosting, and the in-app floating What's New popup + release notes timeline.
---

# Ad Studio Feature Release Video & Popup Workflow

Use this skill whenever shipping a new feature release (to record its short release video and surface the floating bottom-right What's New popup) or refreshing an existing walkthrough after UI changes in `jasonakatiff/theleadrouter-ad-studio`.

## Locked Production Standards (DO NOT deviate)

| Setting | Standard |
|---|---|
| **Voice** | **Mike Mills — eLearning & Training** (`FGr8QGkaG37Ub1YI8tEG`) on ElevenLabs **`eleven_v4`** (`stability: 0.5, similarity_boost: 0.8`). |
| **Voice Key** | Pass `ELEVENLABS_API_KEY` in child-process environment memory only (from 1Password `op://iSCALE/AI Tokens/ELEVEN_LABS_API_TOKEN` with `OP_SERVICE_ACCOUNT_TOKEN` unset). Never write secrets to `.env*` files or print secret values. |
| **R2 Media Hosting** | `https://videos.theleadrouter.com/ad-studio/<video-id>/v<n>/` (`R2 - LR Video` in 1Password: `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`, `R2_PUBLIC_BASE_URL`). |
| **YouTube Channel** | Dedicated **Ad Studio** YouTube channel (`Youtube - Ad Studio` in 1Password: `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`, `YOUTUBE_PLAYLIST_MAP`). When present in child-process env, `publish-video.mjs` uploads MP4 + 1280×720 thumbnail + English captions + playlists automatically and writes `youtubeVideoId` / `youtubeUrl`. |
| **Self-Hosted Player CORS Rule** | Never put `crossOrigin="anonymous"` on `<video>` in Ad Studio (self-hosted domains vary). Always commit WebVTT captions to `frontend/public/videos/<video-id>.vtt` (`localCaptionsPath: "/videos/<video-id>.vtt"`) so `<track>` loads same-origin everywhere while R2 hosts `video.mp4`, `poster.jpg`, `thumb-1280x720.jpg`, and `captions.vtt`. |
| **Pronunciation Guard** | Always pass spoken narration through `normalizeTtsPronunciation()` (`route`/`routes` → `rout`/`routs`, `DID`/`DIDs` → `D-I-D`/`D-I-Ds`, `Akatiff` → `Ack-a-tiff` in spoken TTS only; keep captions and storyboards spelled normally). |
| **Motion & Backdrop Palette** | **Ad Studio Cobalt Blue & Slate** (`#295AD4` / `#3067EF` / `#9AB7FF` on `#171A20` slate + `#1E222A` panel + `#363D48` border + 36px dot grid + `DM Sans` bold + crisp light `lr.` Ad Studio lockup). **NEVER** use Lead Router's Emerald green (`#34d399` / `#10b981` / `#059669`) or `DM Serif Display` in Ad Studio videos. Record Ad Studio UI in dark theme (`breadwinner:appearance = "dark"`). |
| **Thumbnails (16:9)** | Auto-generated high-contrast 1280×720 branded thumbnails via `scripts/videos/generate-thumbnails.mjs` or `record-walkthrough.mjs` (left-weighted 2-line hook, episode/release badge, right-side framed UI screenshot, bottom-right safe zone). |
| **Public Hygiene Gate** | All storyboards, release entries, seeders, captions, and catalog entries must pass `python3 scripts/check_public_hygiene.py` (`findings: []`), `node scripts/videos/create-release.mjs --validate-all`, and `CUSTOMER_COPY_DENYLIST` (zero personal home paths, zero internal emails, zero hosted deployment domains). |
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

For a new feature release, create `scripts/videos/storyboards/release-<slug>.json` with `"series": "feature"` (target 30–60 seconds so it feels crisp inside the corner popup), then validate without secrets:

```bash
node scripts/videos/record-walkthrough.mjs \
  --storyboard scripts/videos/storyboards/release-<slug>.json \
  --validate-only
```

Every beat must specify:
- `route`: real React Router path starting with `/` (prefer database-backed routes; avoid `/overview` unless live ad-network OAuth tokens are configured)
- `assertHeading` or `assertSelector`
- Optional `setupStep` (`"welcome"`, `"providers"`, `"brand"`, or `"create"`) when recording `/setup`
- Scoped `actions` (`focus`, `findTextClick`, `scroll`, `wait`, or `click` scoped to `main ...`, `[data-testid=...]`, or `[aria-label=...]`)
- Spoken `narration` (front-load the new feature and operator benefit in the first 15 seconds)

---

## Step 3: Pre-Verify Live Screens & Record with Mike Mills (`eleven_v4`)

1. Open every storyboard route in `agent-browser` at `1280x800 @ 2x` in dark mode and inspect screenshots before running ElevenLabs synthesis.
2. Record and compose with branded Ad Studio Cobalt Blue intro + Screen Studio walkthrough + branded Ad Studio outro:

```bash
node scripts/videos/record-walkthrough.mjs \
  --storyboard scripts/videos/storyboards/release-<slug>.json \
  --base-url http://127.0.0.1:<frontend_port> \
  --out-dir /tmp/ad-studio-videos/release-<slug>
```

3. Inspect `video.mp4` (audio + video streams), `contact-sheet.jpg`, `thumb-1280x720.jpg`, and `captions.vtt`. Fix and re-record if any card is clipped, empty, or out of sync.

---

## Step 4: Publish Video to Cloudflare R2, YouTube & In-App Video Catalog

```bash
node scripts/videos/publish-video.mjs \
  --storyboard scripts/videos/storyboards/release-<slug>.json \
  --manifest /tmp/ad-studio-videos/release-<slug>/recording-manifest.json
```

This uploads versioned assets to `https://videos.theleadrouter.com/ad-studio/release-<slug>/v<n>/`, uploads to the dedicated **Ad Studio** YouTube channel automatically whenever `YOUTUBE_CLIENT_ID` / `YOUTUBE_CLIENT_SECRET` / `YOUTUBE_REFRESH_TOKEN` are set (routing into `YOUTUBE_PLAYLIST_MAP` playlists and retiring any previous version per Policy #1), writes `frontend/src/content/videos/release-<slug>.json`, and writes same-origin captions to `frontend/public/videos/release-<slug>.vtt`. The app discovers new video JSON files automatically.

To bootstrap a brand-new Ad Studio YouTube channel (verify identity, create standard playlists, and publish any existing catalog videos missing a `youtubeVideoId`), run:

```bash
node scripts/videos/bootstrap-youtube-channel.mjs --create-playlists --publish-all
```

---

## Step 5: Wire Into the Floating Release Popup & What's New Page

Create the matching release entry JSON under `frontend/src/content/releases/<YYYY-MM-DD>-<slug>.json`:

```bash
node scripts/videos/create-release.mjs \
  --id <YYYY-MM-DD>-<slug> \
  --date <YYYY-MM-DD> \
  --category new \
  --title "<Short feature headline>" \
  --description "<1-2 sentence summary shown in the bottom-right popup>" \
  --detail "<First bullet shown when expanded on What's New>" \
  --detail "<Second bullet shown when expanded on What's New>" \
  --video-id release-<slug> \
  --primary-label "Open <Feature>" \
  --primary-href "/<feature-route>"
```

That single JSON file automatically:
1. Surfaces the floating bottom-right release popup (`New: <title>`, playable video preview with duration badge, `+N more since your last update` stepper, `Release notes` link, and `Watch video` CTA) for every user who has not seen this release ID yet.
2. Displays the `New` pill badge on **What's New** in the sidebar until the user dismisses the popup or visits `/whats-new`.
3. Adds the full release card with embedded chaptered video to `/whats-new` (filterable under **With video** and its category).

Finish by running:

```bash
node scripts/videos/create-release.mjs --validate-all
node --test scripts/videos/release-schema.test.mjs
python3 scripts/check_public_hygiene.py
cd frontend && npm run test:unit && npm run build
```
