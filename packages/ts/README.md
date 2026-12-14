# TypeScript Contract & UI Packages

Canonical TypeScript workspace packages (`@adstudio/contracts` and `@adstudio/ui`) live in `frontend/packages/` so the Railway `Frontend` service build (`frontend/Dockerfile.railway` with `/frontend` Docker build context) includes them directly without cross-context copies.

Both `frontend/packages/` and `packages/ts/` are sealed database-free package directories enforced by `scripts/gates/check_boundaries.py`: packages in these directories never import `frontend/src` application modules or `backend/` server modules.
