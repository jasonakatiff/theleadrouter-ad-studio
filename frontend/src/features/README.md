# Frontend Feature Slices (`frontend/src/features/`)

Each subfolder `frontend/src/features/<slice>/` owns a capability's UI, hooks, client state, and colocated tests. Code outside a slice imports only `features/<slice>` (`index.ts`) or `features/<slice>/client` (`client.ts`).
