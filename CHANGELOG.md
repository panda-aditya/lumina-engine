# Changelog

All notable changes to Lumina Engine are documented here. Pre-1.0 development (below) is grouped by milestone rather than tagged releases, since this repository is being published from a working local project rather than a tagged git history. Going forward, use [Semantic Versioning](https://semver.org/) with real git tags for new changes.

## [Unreleased]
- GitHub-ready repository structure, documentation, and CI (this package) — audited the working project, verified it end-to-end (23/23 backend tests, clean frontend build + lint), and removed a superseded reference file, a stale/incorrect frontend README, five unused default Next.js icons, and a duplicate `.gitignore`
- Fixed: `pytest` emitted a `StarletteDeprecationWarning` on every run (Starlette's `TestClient` now prefers `httpx2` over plain `httpx`, since `httpx` itself has had no release since 2024). Added `httpx2` to `requirements.txt`; verified warning-free from a clean install
- **Found and fixed during packaging, not a code issue:** `backend/.env.example` — meant to be committed publicly — contained real Alpha Vantage/FRED keys and a personal email, left over from `.env` apparently being copied verbatim at some point. Replaced with genuine placeholders; see `SECURITY.md`

## Milestone: Market Expectations & Reverse DCF
- Added a reverse-DCF solver (`implied_terminal_growth`): computes the perpetual growth rate the current market price implies, surfaced prominently in the UI (`MarketExpectations.tsx`) alongside the company's real historical growth
- Added an adaptive 5–10 year explicit projection horizon for companies with genuinely high historical growth
- Fixed: the FCF margin ramp assumption was forcing already-profitable companies' margins to *decline* toward a generic target — now floored at the company's real current margin
- Fixed: anomaly detection for inconsistent early SEC XBRL data now truncates a full run of consecutive bad years (the previous pointwise check only caught the last bad point before a jump back to good data)

## Milestone: General-Market Growth Engine
- Replaced a fixed SaaS-style growth constant with a growth engine anchored to each company's own historical SEC-reported revenue CAGR — makes the tool usable across sectors, not just SaaS
- Fixed: the growth engine previously implied unrealistic 50%+ five-year CAGRs for mega-cap companies (no deceleration toward terminal growth, retention compounding indefinitely, and a miscalibrated new-logo bookings heuristic)
- Added `RevenueTrajectoryChart.tsx` (historical vs. projected) and `SensitivityHeatmap.tsx` (WACC × terminal-growth grid)
- Added the company's real current trading multiple (`current_market_ev_revenue_multiple`) as a third valuation reference point alongside the Gordon-growth and exit-multiple cross-checks

## Milestone: Backend-Only Configuration
- Moved Alpha Vantage/FRED API keys entirely server-side (`.env`, `python-dotenv`); added `GET /api/config` to report configuration status without exposing key values
- Replaced a generic "demo mode" flag with granular diagnostic reasons (`market_data_reason`, `financials_reason`: missing key, rate limit, invalid response, request failure)
- Added a cross-source data-consistency guard: a real data source is never silently blended with a mismatched demo source (fixes a bug where real financials + demo market data produced a wildly-wrong valuation)
- Added automatic ticker → CIK resolution via SEC's ticker mapping file; `cik` became an optional manual override
- Rebranded to **Lumina Engine**; added a light/dark theme toggle with `localStorage` persistence

## Milestone: Accuracy & Data Freshness
- Added an exit-multiple terminal-value cross-check alongside Gordon growth
- Fixed: Alpha Vantage price staleness was invisible — added `price_as_of_date` to the response and UI, with an explanation that the free tier reflects daily close, not intraday, pricing
- Fixed: `GLOBAL_QUOTE`/`OVERVIEW` field confusion that caused the live share price to read from a moving-average field instead of the actual quote

## Milestone: Frontend v1
- Scaffolded the Next.js dashboard: `ControlPanel`, `FanChart`, `MetricsGrid`, `CalculationStepper`, debounced live sliders with an optimistic client-side preview (`lib/preview.ts`)
- Iterated through several visual directions (dark quant-terminal → dark luxury → light data-dense, informed by reference fintech products) before settling on the current dual light/dark theme system

## Milestone: Backend v1 (FastAPI)
- Modularized the original notebook into `api_clients.py`, `financial_models.py`, `valuation_engine.py`, `monte_carlo.py`, `main.py`
- Added CAPM-derived WACC (replacing a hardcoded discount rate) and a vectorized Monte Carlo simulator (~18ms for 5,000 trials)
- Initial pytest suite

## Milestone: Original Notebook
- SaaS MRR Trajectory & Valuation Modeler: cohort decay model, 5-year DCF, Monte Carlo terminal-value simulation, built in Jupyter/Colab
- Fixed: cohort chart rendering artifact (zero-padding vs. NaN-padding for unstarted cohorts)
- Fixed: dead SEC CIK-lookup URL replaced with the current tool
