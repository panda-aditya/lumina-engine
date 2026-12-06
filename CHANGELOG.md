# Changelog

All notable changes to Lumina Engine are documented here. Pre-1.0 development (below) is grouped by milestone rather than tagged releases, since this repository is being published from a working local project rather than a tagged git history. Going forward, use [Semantic Versioning](https://semver.org/) with real git tags for new changes.

## [Unreleased]

### Phase 4, first part: base-rate defaults ([results](docs/base-rates.md))

- **Default near-term growth is now a base rate**: the median next-year growth of US companies of the same size and recent growth, fitted on SEC filings since 2009 (`base_rates.py`). It replaces the company's recent growth taken at face value, which in the backtest did worse than assuming no growth. The recent growth (growth anchor) is still shown everywhere it was.
- **Companies that aren't FCF-positive** default to the median margin five years later for companies of their size and margin, instead of a generic 15%. The data note says so.
- **Monte Carlo spreads come from the same base rates.** Growth: from size, recent growth and the company's own growth volatility. Margin: from size, today's margin and its volatility, widened for a user-set target far from the default.
- **`python -m jobs.base_rates --fetch`** fits the tables from SEC XBRL frames into the committed `base_rates.json`: one table per as-of year (2017–2025), each fitted only on outcomes known by then. The backtest gives each forecast the table it would have had.
- **Backtest, chosen on one half of the universe and confirmed once on the other** (`--half dev|confirm`):
  - revenue-growth error at 1 / 3 / 5 years fell from 15.5 / 10.7 / 7.4 to 13.4 / 8.3 / 6.0 points, now below zero growth at every horizon (13.9 / 9.5 / 7.9);
  - P10–P90 coverage is 75% / 77% / 67% (was 64% / 61% / 54%);
  - 5-year margin bias for companies that aren't FCF-positive fell from +16.8 to +3.0 points.
- **Values change**, most for fast growers. On the test suite's recorded filings with synthetic prices, value per share moved:
  - NVIDIA, 78% recent growth, default growth now 18%: 438 → 62;
  - Datadog: 33.0 → 21.7;
  - Microsoft: 221 → 164;
  - Apple: 119.26 → 106.77 (the golden test's numbers are updated);
  - Walmart: 28.0 → 26.8.
- API:
  - `near_term_growth_source` reports `base_rate` (was `company_history`);
  - target-margin sources are `current` or `base_rate` (was `generic_default`);
  - `metrics.growth_volatility` is now the company's own growth volatility, and the Monte Carlo spread is in `monte_carlo.growth_sd`.
- Backend tests: 184 → 199.

### Phase 2: evaluation harness ([baseline](docs/evaluation-baseline.md))

- **Evaluation universe** (`evaluation/universe.py`). 300 US non-financial operating companies with at least $1B of 2018 revenue, drawn from SEC data with a fixed seed by a rule set before any backtest. It includes the 108 since acquired or delisted. The universe is committed as `evaluation/universe_2018.csv`, with its selection log.
- **Point-in-time backtest** (`python -m evaluation.backtest`). For each company and fiscal year from 2018 on:
  - it rebuilds what was public on the day that year's 10-K was filed, from the store's as-of view;
  - it makes the app's default forecast, with the app's own Monte Carlo draws;
  - it scores revenue growth and FCF margin 1–5 years out against each year as first published.

  Baselines: last year's growth, the historical CAGR, the anchor without its fade, zero growth, and last year's margin. Metrics: mean and median error, bias, P10–P90 coverage and interval score, broken down by growth, origin year, listing status and margin default. A test rewrites every filing made after a date and checks that no earlier forecast changes. Results are byte-for-byte reproducible and committed in `evaluation/results/`.
- **Baseline results** ([docs/evaluation-baseline.md](docs/evaluation-baseline.md)):
  - 1-year revenue-growth error is 15.5 points, against 13.9 for zero growth; the model is the most accurate method tested only at 4–5 years;
  - fast growers are over-forecast by 34 points;
  - the P10–P90 band holds 64% of 1-year outcomes, not 80%;
  - the held 3-year FCF margin beats last year's margin, but the generic 15% target biases forecasts for companies that aren't FCF-positive.

  These set the bar for the sentiment channels.
- `MonteCarloSimulator.draw` returns a run's scenario draws (the same draws, in the same order), so the backtest scores the app's own distribution. App output is unchanged.
- SEC provider: `frame()` (XBRL frames) and `submissions()` (filer metadata).
- Parser: `revenue_first_filed()`, with the earliest filing across all revenue tags.
- Parser fix, found by the backtest: `RegulatedAndUnregulatedOperatingRevenue` is now a primary revenue tag. Utilities that report total revenue only under it, such as Xcel Energy since 2019, were valued on years-old revenue.
- Backend tests: 157 → 184.

### Phase 1: point-in-time data platform

- **Point-in-time store** (`store/`, SQLite). It holds:
  - SEC facts, one row per fact per filing, stamped with the filing date, so a restatement adds a row instead of overwriting;
  - market snapshots, every fetch kept;
  - FRED observations, with the date each became public;
  - the ticker map, Alpha Vantage call counts, and a log of ingestion runs.

  `company_facts(cik, as_of=date)` rebuilds what was public on any date; a test checks the round trip is exact for all five golden-file companies.
- **Provider layer** (`providers/`). SEC, Alpha Vantage and FRED clients with:
  - per-provider rate limits;
  - retries with exponential backoff that honour `Retry-After`;
  - typed failures (`ProviderError` with a stable reason) and redacted messages.

  Alpha Vantage calls count against a daily budget that persists across restarts.
- **Ingestion jobs** (`python -m jobs.ingest`): ticker map, SEC filings, market quotes (oldest-first within the daily budget) and the 10-year yield. Recent data is skipped. Each run is recorded. An optional in-process daily scheduler (`LUMINA_SCHEDULER=on`) runs the jobs at 22:30 UTC and at startup. `universe.txt` lists the tickers to keep fresh; tickers and companies users look up are added automatically.
- **Store-backed request path** (`data_service.py`):
  - requests read from the store and make no vendor calls for data it holds, at about 5 ms each;
  - data never stored is fetched once (write-through);
  - stale data is refreshed in the request only without the scheduler (`LUMINA_REFRESH_ON_REQUEST`);
  - a failed refresh serves the stored data with a data note, instead of switching to demo data;
  - vendors without a key are never called.
- `GET /api/data/status`: store counts, recent ingestion runs, today's Alpha Vantage calls, the next scheduled run.
- Configuration moved to `settings.py`. `api_clients.py` replaced by `providers/`, `models.py` and `demo_data.py`.
- Backend tests: 96 → 157. They now cover providers, the store, ingestion jobs and the data policy, plus an end-to-end check that store-backed requests make no vendor calls and keep p50 latency under 50 ms.

### Phase 0: base model fixes ([audit](docs/audit-and-sentiment-roadmap.md))

**Data layer**
- New `sec_parser.py`. XBRL facts are keyed by period end date: only ~365-day 10-K durations count as annual, and the latest-filed value wins. Before, the parser keyed by the filing's fiscal year, so comparative and Q4 rows could overwrite annual revenue (C1).
- Tag fallbacks are chosen per period, and a missing tag stays missing instead of becoming 0, which had doubled some companies' margins (C2).
- The parser reads operating cash flow, capex (plus capitalized software), stock-based compensation, cash and marketable securities, debt, minority interest and the diluted share count, with a cover-page cross-check for stock splits (M1, M7).
- Golden-file tests against the 10-K figures of Apple, Microsoft, Datadog, Walmart and NVIDIA, from recorded `companyfacts` fixtures (`scripts/record_sec_fixtures.py`).

**Model**
- Replaced the monthly MRR/cohort engine with one vectorized annual free-cash-flow DCF, shared by the base case, Monte Carlo, the sensitivity grid and the solvers. The unused cohort-decay code is gone (C9), and revenue conventions are consistent (C10).
- Free cash flow = operating cash flow − capex − SBC (toggle), instead of a pre-tax operating-margin proxy (M1).
- Enterprise value is bridged to equity value: + cash and investments − debt − minority interest (C3). The market EV/Revenue multiple now uses a real enterprise value.
- The target-margin slider defaults to the current margin and moves the value in both directions; it is no longer a hidden floor (C4).
- Churn/NRR/CAC inputs replaced with general levers: near-term growth, target FCF margin, terminal growth (C5, M4).
- Growth anchor: recency-weighted YoY growth instead of an endpoint CAGR (M2, partly; the base-rate fade is Phase 2).
- WACC uses the company's market-value debt weight (capped at 60%), a cost of debt of risk-free + 1.5%, and beta clipped to [0.3, 3.0] (M3, partly).
- Reverse DCF solves for market-implied near-term growth and target margin, compared with the company's own growth and margin (C6).
- The headline value and the margin of safety use the same number (C7).
- Monte Carlo varies near-term growth and target margin by the company's own historical volatility, plus beta and terminal growth; terminal-growth draws are centred, removing the upward bias (C8, M5).
- Backend sensitivities drive the frontend's instant preview, replacing hard-coded elasticities.

**Security**
- Next.js 16.5.0: clears 1 critical, 4 high and 1 moderate advisory (S1).
- API keys are redacted from logs and error text (S2).
- Per-request API keys removed from the request model; demo fallbacks are cached for 30 s only (S3).
- Unexpected errors return a generic 502; details are logged with keys redacted (S4).
- Ticker and CIK input validation; CORS origins configurable via `FRONTEND_ORIGINS`.

**Engineering**
- `main.py` split into `schemas.py`, `valuation_service.py` (pure, testable), `cache.py` and `http_utils.py`.
- Per-source bounded TTL caches with single-flight loading; external data loaded in parallel. Warm requests take ~5 ms (previously ~190 ms).
- SEC requests use `SEC_USER_AGENT` everywhere, including the ticker map.
- pandas removed. Test and lint tools moved to `requirements-dev.txt`.
- Backend: 96 tests replace the previous 23; `ruff` lint and format.
- Frontend:
  - Vitest unit tests for the preview and formatting helpers;
  - backend error messages are shown instead of a generic failure;
  - a ticker is committed on Enter;
  - a "Data notes" card lists data caveats;
  - an unused hook was removed.
- CI runs on every branch and pull request: ruff, pytest, `pip-audit`, Vitest, ESLint, the production build and `npm audit`.
- Docs rewritten to match the code.

### Repository packaging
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
