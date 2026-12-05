# Lumina Engine

**A quantitative valuation engine for public equities — cohort-based growth modeling, CAPM-derived discount rates, and Monte Carlo-simulated DCF, wrapped in a real-time interactive dashboard.**

![CI](https://github.com/panda-aditya/lumina-engine/actions/workflows/ci.yml/badge.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)

## Overview

Traditional valuation shortcuts break down for two very different kinds of companies: growth-stage names whose GAAP earnings are suppressed by front-loaded customer acquisition spend, and richly-priced compounders whose current multiple already prices in years of growth a naive model can't see. Lumina Engine addresses both by building the valuation bottom-up: it pulls a company's own historical financials from SEC EDGAR, projects revenue with a cohort-decay engine anchored to that company's *own* growth history (not a generic industry constant), discounts the result at a CAPM-derived cost of capital, and runs 5,000 Monte Carlo trials to produce a distribution rather than one confident-looking number.

Where the model and the market disagree, it doesn't stop at an "overvalued/undervalued" verdict — it solves backward to show the perpetual growth rate the market's current price actually implies, so the disagreement itself becomes something you can reason about rather than just trust or dismiss.

Built as a full-stack quantitative finance portfolio project: a working, end-to-end demonstration of corporate valuation, cohort/retention modeling, and applied Monte Carlo simulation, from raw regulatory filings to an interactive product.

## Key Features

- **Ticker in, valuation out** — automatic ticker → CIK resolution via SEC's own mapping file; no manual lookups
- **Three independent live data sources** — SEC EDGAR (financials), Alpha Vantage (price, shares, beta), FRED (10-Year Treasury risk-free rate). Each falls back to clearly labeled demo data on failure, and a **consistency guard** ensures a real source is never silently blended with a mismatched demo source
- **CAPM-derived WACC** — the discount rate is computed live from the risk-free rate and the company's own beta, not a hardcoded assumption
- **Historically-anchored growth engine** — revenue is projected from each company's own SEC-reported growth history, so a hyper-growth SaaS name and a mega-cap compounder get genuinely different, defensible trajectories instead of one generic assumption
- **Adaptive projection horizon** — extends the explicit forecast window from 5 to 10 years for companies with a genuine high-growth history, instead of compressing a long runway into a too-short window
- **Triangulated terminal value** — Gordon growth and exit-multiple methods computed independently and shown side by side, plus the company's own current trading multiple as a third reference point
- **Reverse DCF ("expectations investing")** — solves backward from the live market price for the perpetual growth rate it implies
- **Real-time Monte Carlo** — 5,000 trials, fully vectorized, ~18ms per recalculation, so dashboard sliders feel instant
- **Interactive dashboard** — debounced live sliders with an optimistic client-side preview, a step-by-step calculation breakdown, a revenue trajectory chart, and a WACC/terminal-growth sensitivity heatmap
- **23 automated regression tests**, CI-enforced on every push — several written specifically to pin down real bugs found during development (see [Design Decisions](#design-decisions))

## Demo

![Dashboard overview: valuation headline, assumption sliders and key metrics](docs/screenshots/dashboard-overview.png)

**Market Expectations (reverse DCF).** The growth rate the current price implies, next to the company's own historical growth.

![Market Expectations panel](docs/screenshots/market-expectations.png)

**Monte Carlo distribution.** P10 to P90 value per share from 5,000 trials, against the current price.

![Monte Carlo fan chart](docs/screenshots/fan-chart.png)

**Revenue trajectory and sensitivity.** Projected revenue anchored to historical CAGR, and value per share across WACC and terminal growth.

![Revenue trajectory chart](docs/screenshots/revenue-trajectory.png)
![WACC and terminal growth sensitivity heatmap](docs/screenshots/sensitivity-heatmap.png)

## Architecture

```mermaid
flowchart LR
    UI["Dashboard: sliders + ticker input"] -- "debounced POST, 300ms" --> API["FastAPI: /api/valuation/{ticker}"]
    UI --> Preview["Optimistic client-side preview"]
    API --> Cache["In-memory cache"]
    API --> SEC["SEC EDGAR: XBRL facts + CIK map"]
    API --> AV["Alpha Vantage: GLOBAL_QUOTE + OVERVIEW"]
    API --> FRED["FRED: DGS10 risk-free rate"]
    SEC --> Guard["Consistency guard: live vs demo"]
    AV --> Guard
    FRED --> Guard
    Guard --> Engine["Cohort decay -> revenue projection -> DCF"]
    Engine --> MC["Monte Carlo: 5,000 vectorized trials"]
    MC --> API
    API -- "JSON response" --> UI
```

Full data-flow and math-pipeline detail: [docs/architecture.md](docs/architecture.md).

## Tech Stack

| Category | Choices |
|---|---|
| Backend | Python 3.11+, FastAPI, Pydantic, NumPy, Pandas, Uvicorn, python-dotenv |
| Frontend | Next.js (App Router), React, TypeScript, Tailwind CSS, Recharts, Framer Motion, SWR |
| External APIs | SEC EDGAR (XBRL company facts, ticker–CIK map), Alpha Vantage (`GLOBAL_QUOTE`, `OVERVIEW`), FRED (`DGS10`) |
| Testing / CI | Pytest, ESLint, GitHub Actions |

## Project Structure

```
lumina-engine/
├── backend/
│   ├── api_clients.py       # SEC EDGAR, Alpha Vantage, FRED, ticker→CIK clients
│   ├── financial_models.py  # CAPM / WACC
│   ├── valuation_engine.py  # Cohort decay, revenue projection, DCF
│   ├── monte_carlo.py       # Vectorized 5,000-trial simulator
│   ├── main.py               # FastAPI app, endpoints, response assembly
│   ├── test_valuation.py    # Pytest suite (23 tests)
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── app/                  # Next.js App Router pages, layout, theme bootstrap
│   ├── components/           # Dashboard, ControlPanel, FanChart, MetricsGrid,
│   │                          # CalculationStepper, RevenueTrajectoryChart,
│   │                          # SensitivityHeatmap, MarketExpectations, Hero, Theme*
│   ├── lib/                   # API client, optimistic preview math
│   ├── hooks/                  # useDebouncedValue, useAnimatedNumber
│   ├── types.ts                # Mirrors backend Pydantic models
│   └── package.json
├── docs/                       # Architecture, setup, usage, API, troubleshooting
├── .github/workflows/ci.yml    # Backend tests + frontend build/lint on every push
├── LICENSE
└── README.md
```

Backend is intentionally flat (no `src/` nesting) — it's a small, single-package service where the modules import each other directly.

## Installation

### Prerequisites
- Python 3.11+
- Node.js 20+
- (Optional, for live data) free API keys: [Alpha Vantage](https://www.alphavantage.co/support/#api-key), [FRED](https://fred.stlouisfed.org/docs/api/api_key.html) — SEC EDGAR needs no key

### Clone
```bash
git clone https://github.com/panda-aditya/lumina-engine.git
cd lumina-engine
```

### Backend
```bash
cd backend
python -m venv venv
# Windows:
.\venv\Scripts\Activate.ps1
# macOS/Linux:
source venv/bin/activate

pip install -r requirements.txt
cp .env.example .env   # then fill in your keys — see Configuration below
```

### Frontend
```bash
cd frontend
npm install
```

Full walkthrough with troubleshooting: [docs/setup.md](docs/setup.md).

## Configuration

API keys live **server-side only**, in `backend/.env` (gitignored) — the frontend never sees or stores them.

| Variable | Required? | Notes |
|---|---|---|
| `ALPHA_VANTAGE_API_KEY` | No — falls back to demo data | Free tier: 25 calls/day, daily-close prices (not real-time intraday) |
| `FRED_API_KEY` | No — falls back to demo data | Free, no meaningful rate limit in normal use |
| `SEC_USER_AGENT` | Recommended | SEC EDGAR requests a real contact string, e.g. `Lumina-Engine you@example.com` |

`GET /api/config` reports whether keys are configured (booleans only, never the values) — this is what the dashboard's "Backend data sources" indicator reads.

## Running the Project

**Backend** (from `backend/`, venv active):
```bash
uvicorn main:app --reload --port 8000
```
Health check: http://localhost:8000/api/health · Interactive docs: http://localhost:8000/docs

**Frontend** (from `frontend/`, backend already running):
```bash
npm run dev
```
Dashboard: http://localhost:3000

**Tests:**
```bash
cd backend
pytest test_valuation.py -v
```

**Production build:**
```bash
cd frontend
npm run build
npm run lint
```

## Usage

1. Enter a ticker (e.g. `DDOG`, `MSFT`, `AAPL`).
2. Check the data-source badge — live vs. demo, and *why* if demo (no key, rate limit, stale response, etc.).
3. Drag the FCF margin, gross churn, and terminal growth sliders — an instant client-side estimate appears, confirmed by a real backend recalculation ~300ms later.
4. Read the **Market Expectations** panel first — it shows the growth rate the market's current price already implies, next to the company's real historical growth, which is more actionable than a single over/undervalued percentage.
5. Use the calculation stepper, revenue trajectory chart, and sensitivity heatmap to see how the headline number was built and how sensitive it is to assumptions.

Full guide: [docs/usage.md](docs/usage.md).

## API Documentation

Full request/response examples: [docs/api.md](docs/api.md). Live interactive docs at `/docs` once the server is running — treat that as the source of truth for the exact current schema.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness check |
| GET | `/api/config` | Reports whether server-side API keys are configured (booleans only) |
| POST | `/api/valuation/{ticker}` | Runs the full valuation pipeline for a ticker |

## Testing

```bash
cd backend
pytest test_valuation.py -v
```

23 tests, covering: cohort-decay math, CAPM/WACC arithmetic and monotonicity, vectorized-vs-loop Monte Carlo agreement (bit-for-bit), the Gordon-growth/exit-multiple cross-check, the cross-source data-consistency guard, granular demo-mode diagnostics, historical-CAGR growth differentiation across companies, the FCF-margin floor logic, the adaptive projection horizon, and a round-trip check on the reverse-DCF solver.

**Known gap:** no automated frontend test suite yet — CI currently enforces build + lint only. See [Future Improvements](#future-improvements).

## Results / Performance

- Monte Carlo: 5,000 vectorized trials in ~18ms per recalculation — real-time slider interactivity
- 23/23 backend tests passing; clean production build and ESLint pass
- Verified via live integration testing (both servers running together) for CORS, response shape, and end-to-end data flow

## Design Decisions

- **Historical-CAGR-anchored growth, not a generic constant.** Early iterations applied one SaaS-shaped growth assumption to every company — it worked for growth-stage SaaS names but badly mispriced mega-caps (unrealistic implied growth) and, once made conservative enough for mega-caps, undervalued genuine hyper-growth names. The fix: derive each company's trajectory from its own SEC-reported revenue history.
- **Margin as a floor, not a fixed target.** The FCF-margin assumption never forces an already-profitable company's margin *down* toward a generic target — it only ramps *up* from the company's real current margin, unless a slider is deliberately dragged below it.
- **Cross-source consistency guard.** If one data source succeeds live and another falls back to demo, the backend forces both into a matched demo scenario rather than risk blending real and synthetic data at different scales.
- **Two terminal-value methods, not one.** Gordon growth is elegant but highly sensitive to the WACC/growth spread; an independent exit-multiple cross-check, plus the company's real trading multiple, makes that sensitivity visible instead of hidden behind one confident number.
- **Reverse DCF over a single verdict.** A 5-year-explicit DCF structurally implies a modest terminal multiple that will always look conservative against a richly-priced growth stock. Rather than force the model to match the market, it solves backward for the market's implied growth assumption and presents that as the decision-relevant output.
- **Vectorized Monte Carlo.** A naive per-trial loop was too slow for real-time sliders; the cohort summation has a closed-form (geometric-series) equivalent, verified bit-for-bit against the loop-based version, letting all 5,000 trials run as NumPy array operations (~18ms).

## Limitations

- SaaS-specific KPIs (NRR, gross churn, CAC) aren't available from any free structured API — they're calibrated inputs, not live-fetched, for any ticker.
- Built for standard operating companies with a straightforward revenue/margin structure; not designed for banks, REITs, or insurers, which need book-value/FFO/embedded-value frameworks this tool doesn't implement.
- Doesn't model share buybacks — a real gap for heavy-buyback companies, where a pure revenue-driven DCF will structurally understate shareholder value creation.
- Alpha Vantage's free tier returns the latest daily close, not real-time intraday data — the dashboard surfaces the as-of date explicitly rather than implying real-time pricing.
- Free-tier rate limits (25 calls/day on Alpha Vantage) can trigger demo mode mid-session; the app reports the specific reason rather than a generic flag.
- The reverse-DCF/adaptive-horizon approach narrows but doesn't necessarily eliminate the valuation gap for extreme-multiple growth stocks — that residual gap is left visible and interpretable rather than forced to zero.

## Future Improvements

- **Local NLP extraction** of NRR/churn from unstructured 10-K MD&A text (hardware-accelerated, run locally), replacing manual KPI entry.
- **Cross-sectional peer analysis** — regress a company's metrics against a live basket of public comps (e.g. EV/NTM Revenue vs. Rule of 40) rather than one fixed exit multiple.
- **Institutional-grade data feeds** — upgrade from Alpha Vantage's free daily-close data to real intraday/tick data.
- **Backtesting and Bayesian recalibration** — check whether the model's P10–P90 band actually contains realized outcomes at the expected rate, and recalibrate if not.
- Automated frontend test coverage (component/integration tests).

## Contributing

Started as a solo project, but issues and pull requests are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE).

## Author

**Aditya Panda**
[LinkedIn](#) · [Portfolio](#) · [Email](#)
*(replace these placeholder links with your real profiles before publishing)*
