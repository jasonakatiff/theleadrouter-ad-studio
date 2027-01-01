## [2026-12-31]

### Fixed
- Preserve Meta `app_id`, `app_secret`, budget lane, and write counts when `DeliveryProvider` creates Page-token Graph API clients during queued publishing.
- Accept Meta SDK `Mapping` (`IGUser`) objects during Page Instagram discovery and keep `is_page_backed` intact when the same ID also appears on ad-account edges.
- Avoid caching incomplete Instagram discovery lists on transient errors, raise retryable `PostingError` on transient PBIA lookup failures during creative creation, skip PBIA resolution when the Page already has a real linked Instagram account or when the ad set excludes Instagram placements, retry with `use_page_actor_override` if Meta rejects an auto-resolved PBIA ID, recover from concurrent PBIA creation races, cross-invalidate discovery/PBIA caches, and keep `Refresh Instagram` one-shot instead of sticky.

Issue: #101
Tests: 330 passing, 0 failing
