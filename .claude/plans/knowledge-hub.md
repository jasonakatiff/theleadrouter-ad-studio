# Knowledge Hub in Ad Studio

Status: built and verified locally, not committed (2026-12-19)

## Goal
Signed-in users read theLeadRouter Blog & Labs playbooks inside Ad Studio, and the
login screen shows the newest playbooks. New articles appear without an Ad Studio release.

## Contract
Source: `GET https://theleadrouter.com/blog/feed.json` (leadrouter-marketing PR
`feat/blog-feed-json`). Shape: `{ version: 1, posts: [...], categories: [...] }`,
posts newest first, absolute https `url` and `imageUrl`.

Ad Studio: `GET /api/v1/help/knowledge-hub` (public, like the rest of `/help`).
Response `{ data: { available, posts, categories, sourceUrl } }`.

## Rules
1. Feed URL comes from `KNOWLEDGE_HUB_FEED_URL`; default is the theLeadRouter feed; an empty
   value disables the hub (`available: false`, no outbound request).
2. Backend fetches server-side with a 5 s timeout and caches 15 minutes in process.
3. Fetch failure: serve the last good copy; with no copy, `available: false`, HTTP 200.
4. Only posts whose `url` is https are kept; a non-https `imageUrl` becomes `null`.
   Text fields are trimmed to fixed limits; at most 60 posts; categories without posts dropped.
5. Frontend: sidebar item "Knowledge Hub" → `/knowledge-hub`, topic filter chips, cards open
   the article in a new tab (`rel="noopener noreferrer"`). Login aside shows the newest 2 posts
   and renders nothing when the hub is unavailable.

## Phase 0 tests
- Backend `tests/unit/test_knowledge_hub.py`: normalization (https filter, image null,
  sort, limits, unused categories), disabled URL makes no request, cache reuse inside TTL,
  stale copy on failure, `available: false` with no copy, route is public and returns contract.
- Frontend `src/__tests__/knowledge-hub.test.jsx`: page renders cards, filter narrows
  cards, unavailable state message, login teaser shows 2 newest and hides when unavailable.

## Verification
Run marketing locally, point `KNOWLEDGE_HUB_FEED_URL` at it, load the page and login in
agent-browser. Live theleadrouter.com verification only after the marketing PR deploys.
