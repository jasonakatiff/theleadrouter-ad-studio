# Browser, API and workflow hardening

Started 2026-12-13. Scope is the public Ad Studio source and local test services.

## Outcome and acceptance

Protect workspace data and keep installation and creative downloads working for owners.

- Apply a same-origin script policy before loading the theme or app in the built HTML.
  Limit API connections to the configured backend and retain named provider origins.
  Preserve React refresh in development. Restrict base URLs, embedded objects and form targets.
- Both Nginx builds deny framing of the app and prevent storage of its HTML.
  Retain immutable caching for versioned assets and preserve API and upload routing.
  Preserve the original port through backend redirects.
- Give API v1 and v2 a no-store default, preserving explicit endpoint policies.
  Suppress referrers on OAuth callbacks. Leave health and static media caching alone.
- Pin actions in the four workflows to the commits behind their existing tags.
  Disable checkout credential persistence. Retain read-only repository permissions.

## Phase 0 and verification

1. Run `python -m pytest tests/security/test_response_privacy.py` in backend
   with local PostgreSQL and test-only settings. Cover API responses, errors,
   callback redirects, explicit cache headers and non-API paths.
2. Run `npm run test:unit -- src/__tests__/browserPolicy.test.js` in frontend.
   Check the HTML policy, ordering and the two Nginx entry points.
3. Check all workflow action references and checkout options before and after edits.
4. Run the backend suite, frontend unit tests, coverage and build, then check
   browser startup and the installation journey using simulated providers.

## Local results

- The initial privacy tests failed on nine cases and the original browser policy
  failed all three initial checks. A redirect also lost its port during setup.
  The revised response, browser and port checks passed.
- PostgreSQL 15 with Python 3.12 passed 689 tests, plus one existing unexpected
  pass. All 131 frontend tests passed in both unit and coverage runs with three
  workers. The frontend built with a relative API path and with a separate API host.
- Nginx 1.31.10 served both configurations locally with temporary paths and ports.
  HTML, asset caching, SPA routing and the new container response assertions passed.
  Five installation and telemetry tests passed in Chrome with simulated AI and
  a real test database. The development browser suite passed 41 tests and skipped
  34 fixture-dependent cases. The two suites used separate configurations.
- All 17 action references are pinned. YAML checks confirmed read-only contents
  and credential persistence disabled for all seven checkouts. Public content
  checks passed. Test databases were dropped and all local listeners stopped.
- Docker was offline. Image startup and hosted checks remain unverified.
  No customer installation or live provider was used.

## Release

Rebuild the affected images to apply the changes. No schema, role or secret changes.
No publish, deployment or customer installation is in scope. Hosted CI remains separate.

## Unresolved questions

None.
