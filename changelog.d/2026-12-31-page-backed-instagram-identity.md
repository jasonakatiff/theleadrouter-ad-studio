## [2026-12-31]

### Fixed
- Discover Meta Page-Backed Instagram Accounts (`/{page_id}/page_backed_instagram_accounts`) using a Page Access Token so Facebook Pages without a standalone Instagram Business account show up as selectable Page-backed Instagram identities.
- Automatically resolve (or create) the selected Facebook Page's Page-Backed Instagram Account during ad creative creation when Instagram is left on `Use Facebook Page (default)`, matching Meta Ads Manager's native `instagram_user_id` creative payload instead of sending `use_page_actor_override` alone.
- Eliminate guaranteed Graph API 400 (`#190`) user-token calls on page Instagram edges, cache `instagram_accounts:v3` lookups cleanly so switching Pages does not exhaust rate limits (429), and prevent re-selecting the active Facebook Page from locking the Instagram dropdown in a loading state.

Issue: #19
Tests: 306 passing, 0 failing
