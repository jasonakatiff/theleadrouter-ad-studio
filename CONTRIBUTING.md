# Contributing to theLeadRouter — Ad Studio

Thanks for your interest in contributing! Ad Studio uses a standard fork-and-pull-request workflow so anyone can contribute without special repository permissions.

## How to Contribute

1. **Fork the repository** on GitHub (`jasonakatiff/theleadrouter-ad-studio`).
2. **Clone your fork** and create a focused branch off `main`:
   ```bash
   git clone https://github.com/<your-username>/theleadrouter-ad-studio.git
   cd theleadrouter-ad-studio
   git checkout -b feat/short-description
   ```
3. **Make your changes** along with unit or integration tests covering the behavior.
4. **Add a changelog fragment** for code changes (see [Changelog Fragments](#changelog-fragments) below).
5. **Run the local checks** before pushing.
6. **Push to your fork and open a Pull Request** targeting `main`.

> **First-time contributors:** GitHub Actions pauses CI on first-time fork PRs until a maintainer clicks **Approve and run**. Once approved, all test, security, and engineering checks run automatically.

## Local Development Setup

Follow the [local development guide](docs/deployment/local-development.md) to configure your local environment, then run:

```bash
./setup.sh --check   # Verify prerequisites and environment variables
./setup.sh           # Install dependencies and initialize a local PostgreSQL database
```

- Always use a dedicated local PostgreSQL database for development and testing.
- Never commit `.env`, `.env.local`, API keys, OAuth tokens, or private account data.

## Changelog Fragments

`CHANGELOG.md` is frozen to avoid merge conflicts across concurrent PRs. For any code change, add a new file at `changelog.d/<YYYY-MM-DD>-<short-slug>.md`:

```markdown
## [YYYY-MM-DD]

### Fixed
- Short, plain-English summary of what changed and why.

Issue: #<issue-or-pr-number>
Tests: <X> passing, 0 failing
```

See [changelog.d/README.md](changelog.d/README.md) for details.

## Checks to Run Before Opening a PR

All pull requests must pass CI (`backend-tests`, `frontend-tests`, `deployment-images`, `installation`, `engineering-gates`, `public-hygiene`, `security-scan`, and CodeQL).

Run the fast local checks from the repo root:

```bash
# Engineering gates (changelog fragment, file-size cap, slice boundaries, RLS, public hygiene)
python3 scripts/gates/run_all.py

# Frontend unit tests and production build
cd frontend
npm ci
npm run test:unit
npm run build
```

For backend changes, run `pytest` from `backend/` against an isolated local PostgreSQL database whose name starts with `test_delivery_` (see `.github/workflows/test.yml` for the exact environment variables):

```bash
cd backend
DATABASE_URL="postgresql://localhost:5432/test_delivery_local" \
SECRET_KEY="test-secret-key" \
GEMINI_API_KEY="test-key" \
FAL_AI_API_KEY="test-key" \
pytest tests/ -v
```

## Guidelines

- **Keep PRs focused:** One feature or bug fix per PR makes review faster and safer.
- **Respect slice boundaries and file limits:** Keep modules under 1,000 lines and avoid cross-slice database foreign keys (`scripts/gates/run_all.py` checks these automatically).
- **Use real tests, not stubs in shipped code:** Add tests for new behavior and bug fixes; never ship mocked or placeholder handlers in production code paths.
- **Public repository hygiene:** Never include private URLs, personal emails, ad account IDs, or credentials in code, tests, fixtures, or docs (`python3 scripts/check_public_hygiene.py`).

## Security Reports

If you discover a security vulnerability, please do not open a public GitHub issue. Email **jason@jasonakatiff.com** with reproduction details so it can be addressed before public disclosure.
