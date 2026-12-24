# Static SPA on a CDN, separate origin from the API

The analyst workspace is a static single-page app (React 19, Vite, TanStack Router and Query, Tailwind v4, shadcn on Base UI, react-hook-form) built to plain files and served from a CDN, on a different origin from the FastAPI backend. There is no server-side rendering and no Node at runtime: the frontend scales and caches independently, and the API stays a pure JSON/SSE service.

## Considered Options

- **Serve the SPA from FastAPI** (same origin): simpler cookies and no CORS, but couples frontend releases to backend deploys.
- **SSR framework** (Next.js, Remix): adds a Node runtime to secure and operate, with no SEO need for an authenticated internal tool.

## Consequences

- One build artifact for every environment: API base URL and OIDC settings come from a `config.json` fetched at startup, never baked in at build time.
- The API keeps an explicit CORS allowlist of SPA origins.
- Auth is a public OIDC client using Authorization Code + PKCE, with bearer tokens to the API rather than session cookies (affects the Identity, RBAC & audit log epic).
- Air-gapped installs have no public CDN, so the same static build must also be servable from inside the cluster (for example an nginx container), handled in the Production deployment epic.
