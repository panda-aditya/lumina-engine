# Security Policy

Lumina Engine is a single-user, local-first valuation tool. It doesn't have user accounts, doesn't store personal data, and doesn't expose a public multi-tenant service by default — but it does handle API keys and pull live financial data, so a few things are worth stating explicitly.

## Handling of API keys
- Alpha Vantage and FRED API keys are configured **server-side only**, via `backend/.env` (gitignored, never committed). The API does not accept keys in requests: a per-request key could poison the shared data cache for every user.
- Keys never reach logs or error responses. `requests` exceptions include the full URL, query string included, so every vendor failure is logged through `http_utils.describe_error()`, and a logging filter redacts `apikey=`/`api_key=`/`token=` parameters. Unexpected errors return a generic 502 message; details stay in the (redacted) server log.
- The frontend never receives, stores, or transmits these keys. `GET /api/config` exposes only booleans (`alpha_vantage_configured`, `fred_configured`), never the key values.
- SEC EDGAR requires no key, only a descriptive `User-Agent` string (your app name + contact email), which SEC's own guidelines request — this isn't a secret.
- **⚠️ Found and fixed during packaging:** the local `backend/.env.example` — the file specifically meant to be committed publicly as a template — contained real, working Alpha Vantage and FRED API keys (it appears `.env` was copied to `.env.example` directly at some point, rather than a blank template being created). It's been replaced with genuine placeholders in this repository. **Treat both keys as exposed and regenerate them from each provider's dashboard before relying on this project again** — even though this specific copy never reached a public GitHub push, the file was one `git add .` away from publishing them. The real `SEC_USER_AGENT` also contained a personal email address, which was likewise replaced with a placeholder; low-stakes compared to the keys (it's not a credential), but worth deciding deliberately whether to publish a real contact email before it goes on GitHub. Neither the frontend source nor any built artifact referenced these values, so there's no separate client-side-bundle exposure — this was contained to the two backend `.env*` files.

## Before you push to GitHub
- Confirm `backend/.env` and `frontend/.env.local` are not tracked: `git status` should never list them. The root `.gitignore` in this repo already excludes both.
- If you ever type a real key into a `.env` file and it *is* committed at some point in your local history, treat that key as compromised and regenerate it from the provider's dashboard — removing a file in a later commit does not remove it from git history.
- Before your first push, a quick manual check is worth the thirty seconds: `git log --all --full-history -- "**/.env"` should return nothing once you've committed.

## Reporting a vulnerability
This is a portfolio project without a dedicated security team, but if you find something concerning (e.g. a way to make the backend leak configured key values, or a request that bypasses the CORS restriction), please open a GitHub issue or reach out directly at **[your email]** rather than a public issue if it's sensitive.

## Scope notes
- Free-tier API keys for Alpha Vantage/FRED are low-value credentials (rate-limited, no billing access), but should still be treated as private and rotated if ever exposed.
- The backend's CORS policy is an explicit allowlist (`FRONTEND_ORIGINS`, `localhost:3000` by default). Set it deliberately, not to `*`, before any public deployment.
- Each request runs a few thousand vectorized DCF scenarios (`n_trials` ≤ 20,000), which is cheap locally. Add rate limiting before exposing the API publicly.
- Dependencies are audited in CI (`pip-audit`, `npm audit --omit=dev`).
- The data store (`backend/data/`, gitignored) holds only public data fetched from SEC, Alpha Vantage and FRED. It never stores API keys.
