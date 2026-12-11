# Lumina Engine

**A free-cash-flow valuation engine for US public companies: SEC filings in, a per-share value range and the market's implied expectations out, in an interactive dashboard.**

![CI](https://github.com/panda-aditya/lumina-engine/actions/workflows/ci.yml/badge.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)

> **For education and research only, not investment advice.** Valuations are model estimates from public data and can be wrong or out of date.

## Overview

Lumina Engine values a company from its own filings. It reads the company's annual history from SEC EDGAR (revenue, operating cash flow, capex, stock-based compensation, the balance sheet and the diluted share count), builds a free-cash-flow DCF from it, discounts at a CAPM-based WACC, and bridges enterprise value to equity value per share. Every default is company-specific and tested against outcomes. Growth is what companies of the same size, recent growth and **market valuation** actually did next year (a base rate, from every US SEC filer since 2009), not the company's recent growth taken at face value. The margin is its actual free-cash-flow margin.

One number is never the whole answer, so the engine also:
- runs 5,000 Monte Carlo scenarios over growth, margin, beta and terminal growth, with growth and margin spreads calibrated on how far similar companies' outcomes actually spread, to give a P10–P90 range;
- solves backward from the share price for the **revenue growth** (a year, for 10 years) and the **FCF margin** the market is pricing in, and shows each next to the model's assumption and the company's record, so a disagreement with the market becomes something you can reason about. The headline says it in one line, for Apple in December 2026: "The price implies revenue growth of about 15.1% a year for 10 years; the model assumes 3.4%".

A [point-in-time backtest](docs/base-rates.md) measures the forecasts against what actually happened, and a [calibration check](docs/calibration.md) against what the market paid: across 1,500 company-years, total model value came to 1.02 times total market value. Market sentiment enters the same way: a signal changes the valuation only if it improves that measurement out of sample. The market's own valuation of the company did, so it sets the default growth; insider trades and the market regime (credit spreads, VIX, yield curve) didn't, so the regime is shown for context only. [Results](docs/sentiment.md).

**Live demo:** <https://panda-aditya.github.io/lumina-engine/>: ten companies, revalued each weekday from that day's closing prices ([how it's deployed](docs/deployment.md)). To value any other US company, run it locally ([Installation](#installation)).

## Key features

- **Ticker in, valuation out.** Ticker → CIK resolution via SEC's own mapping file.
- **Filings parsed correctly.** XBRL facts are keyed by the period they describe, restatements win, tag fallbacks are chosen per year, and a missing value stays missing instead of becoming zero. Golden-file tests check the parser against the 10-K figures of Apple, Microsoft, Datadog, Walmart and NVIDIA.
- **Real free cash flow.** Operating cash flow − capex − stock-based compensation (SBC can be toggled), with the current margin revenue-weighted over three years.
- **Long-run cash flow tied to growth.** Today's free cash flow is net of what the company spends to grow. Growing at 2.5% forever needs less of that spending than growing at today's pace, so the terminal value adds back the part it no longer needs (the value-driver formula, with the return on new capital from the company's own record). Without this, the model valued the heaviest reinvestors at a median of zero against the market. [Calibration](docs/calibration.md).
- **Full equity bridge.** Enterprise value + cash and marketable securities − debt − minority interest, ÷ diluted shares from the latest 10-K/10-Q, with a cross-check for stock splits.
- **Base-rate defaults.** Default growth, the margin for companies that aren't FCF-positive, and both Monte Carlo spreads come from what similar companies went on to do (`base_rates.py`, fitted by `python -m jobs.base_rates`). Out-of-sample, default growth beats zero growth at every horizon, and the P10–P90 band holds 74–77% of 1- to 4-year outcomes. [Results](docs/base-rates.md).
- **Market signals.** The market's valuation (public float ÷ revenue, from the 10-K cover page) moves default growth, because companies the market values richly did grow faster. It lowered growth error at every horizon, in the main backtest and in a fresh 150-company holdout. The discount rate uses the market's own equity risk premium: Damodaran's monthly implied premium, nowcast to today from credit spreads, the 10-year yield and the VIX (within 0.16 points of the next published value on average, against 0.67 for a fixed 5.5%). A **Market Signals** panel shows both effects, toggles them off ("inform only"), and shows the credit spread, VIX and yield curve against their history since 2009, for context. Short interest, disagreement measures and a 12-month return model were tested too, and aren't used: none cleared both the rolling-origin test and the backtest. [Results](docs/sentiment.md).
- **Company-specific discount rate.** Live 10-year Treasury yield, the company's beta (measured from five years of monthly returns, adjusted toward 1 as Blume's beta is: 0.67 × measured + 0.33) and its actual market-value debt weight.
- **Reverse DCF.** The revenue growth and the FCF margin the price implies over 10 years, compared like for like with the model's own and the company's record.
- **Never below zero.** When the projected cash flows, net of debt, are worth less than nothing, the value per share is $0 and a data note says why.
- **One vectorized DCF.** The base case, 5,000 Monte Carlo scenarios, the sensitivity grid and the reverse-DCF solvers all run through the same function.
- **Point-in-time data store.** Ingestion jobs (cron or a built-in daily scheduler) load SEC filings, quotes and Treasury yields into SQLite, each stamped with the date it became public, so a backtest can see exactly what was known on any past date. Requests read the store and make no vendor calls: about 5 ms each.
- **Measured against outcomes.** A backtest replays the model's forecasts for 300 companies from 2018 on, using only what had been filed by each forecast's date. The sample includes companies since acquired or delisted. Each forecast is scored against what happened next and against naive baselines. Results: [baseline](docs/evaluation-baseline.md), [base rates](docs/base-rates.md).
- **Honest about its data.** A failed refresh keeps serving the stored data and says so. Demo data is used only when nothing was ever stored, is clearly flagged, and is never mixed with live data. A **Data notes** card lists anything unusual found in the filings.
- **Interactive dashboard.** Sliders start at the company's defaults; moves show an instant estimate from the backend's sensitivities, confirmed ~300 ms later.
- **Free to run and to host.** Every data source has a free tier, and SEC and FRED need no key. A GitHub Actions workflow publishes a static version to GitHub Pages. On a shared backend without a market-data key, visitors can use their own free key, kept in their browser tab and never stored by the server.
- **Tested.** 291 backend tests and 14 frontend unit tests, enforced in CI with type checking, linting, dependency audits and a browser smoke test of the static site. The backend tests include:
  - golden files and a reference-loop DCF;
  - a regression test for every audit finding;
  - point-in-time store round trips;
  - a check that no backtest forecast can see a later filing or a later base rate.

## Demo

**Try it live:** <https://panda-aditya.github.io/lumina-engine/>. Pick any of the ten companies; each is revalued every weekday from that day's closing prices. The screenshots below show Apple on 10 December 2026.

![The dashboard: Apple's value per share, the P10–P90 range from 5,000 Monte Carlo trials, and the distribution against the share price](docs/screenshots/dashboard-overview.png)

**What the price implies.** The reverse DCF solves for the revenue growth and the FCF margin the share price needs, and sets each next to the model's assumption and the company's record.

![Reverse DCF: the growth and margin the price implies, next to the model's assumptions](docs/screenshots/market-expectations.png)

**Revenue** from the filings, flowing into the model's forward projection.

![Reported revenue and the model's projection](docs/screenshots/revenue-trajectory.png)

**Sensitivity** of the value per share to the discount rate and terminal growth. The glass plane is the share price.

![Value per share across WACC and terminal growth, with the price as a plane](docs/screenshots/sensitivity-heatmap.png)

## Architecture

```mermaid
flowchart LR
    subgraph Jobs["Ingestion: cron or the built-in scheduler"]
        SEC["SEC EDGAR"]
        AV["Alpha Vantage"]
        FRED["FRED"]
    end
    Jobs -. "public float, regime series" .-> Store
    Jobs --> Store[("Point-in-time store")]
    UI["Dashboard: ticker + sliders"] -- "POST, debounced 300 ms" --> API["FastAPI: /api/valuation/{ticker}"]
    UI --> Preview["Instant preview from the response's sensitivities"]
    API --> Data["data_service"]
    Data --> Store
    Data --> Service["valuation_service"]
    Service --> Engine["Vectorized annual FCF DCF"]
    Engine --> MC["Monte Carlo"]
    Engine --> Reverse["Reverse DCF + sensitivities"]
    Service -- "JSON response" --> UI
```

Data flow, the math step by step, and module responsibilities: [docs/architecture.md](docs/architecture.md).

## Tech stack

| Category | Choices |
|---|---|
| Backend | Python 3.11+, FastAPI, Pydantic v2, NumPy, SQLite, Uvicorn, requests, python-dotenv |
| Frontend | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS, Recharts, SWR, Framer Motion |
| External APIs | SEC EDGAR (`companyfacts`, XBRL frames, ticker→CIK map, Form 4 datasets), Alpha Vantage (`TIME_SERIES_MONTHLY_ADJUSTED` for the price and beta, `GLOBAL_QUOTE`; `OVERVIEW` on paid plans), FRED public CSV (`DGS10`, `BAA10Y`, `VIXCLS`, `T10Y2Y`), Damodaran's implied ERP spreadsheet; for research only, FINRA short interest and the GDELT news API |
| Quality | pytest, ruff, mypy, pip-audit, Vitest, ESLint, npm audit, Playwright smoke test, GitHub Actions |
| Hosting | GitHub Pages (static export), or the full app anywhere Python and Node run |

## Project structure

```
lumina-engine/
├── backend/
│   ├── main.py                 # FastAPI app: CORS, routers, scheduler lifecycle
│   ├── api/                    # Endpoints: status.py, valuation.py; shared state in deps.py
│   ├── settings.py             # Configuration from the environment / .env
│   ├── schemas.py              # Pydantic request/response models
│   ├── data_service.py         # Request-path data: store first, write-through, demo fallback
│   ├── providers/              # SEC, Alpha Vantage, FRED, Damodaran: rate limits, retries, typed errors
│   ├── store/                  # Point-in-time SQLite store (schema + repository)
│   ├── jobs/                   # Ingestion jobs + CLI (python -m jobs.ingest), daily scheduler,
│   │                           #   base-rate fitting (python -m jobs.base_rates),
│   │                           #   free sentiment data (python -m jobs.sentiment_data)
│   ├── evaluation/             # Evaluation universe, point-in-time backtest, signal, return and calibration tests, results
│   ├── universe.txt            # Tickers the ingestion job keeps fresh
│   ├── base_rates.py           # Base-rate tables: default growth, margin and spreads
│   ├── base_rates.json         # The fitted tables, one per as-of year
│   ├── sentiment.py            # Market regime readings (context only)
│   ├── erp.py, erp_nowcast.json # The market's equity risk premium and its fitted nowcast
│   ├── valuation_service.py    # Pure orchestration: data + assumptions -> response
│   ├── valuation_engine.py     # Anchors, FCF, vectorized DCF, reverse DCF, sensitivities
│   ├── monte_carlo.py          # Scenario sampling over the same DCF
│   ├── financial_models.py     # CAPM, cost of debt, WACC
│   ├── sec_parser.py           # companyfacts JSON -> FinancialHistory
│   ├── models.py, demo_data.py # MarketSnapshot; the flagged demo company
│   ├── cache.py                # Bounded TTL cache with single-flight loading
│   ├── http_utils.py           # API-key redaction for errors and logs
│   ├── scripts/                # Golden-file fixtures; static-site snapshots; lock.sh (lockfiles)
│   ├── tests/                  # pytest suite + recorded SEC fixtures
│   ├── requirements.txt        # runtime (ranges); requirements.lock pins them with hashes
│   └── requirements-dev.txt    # + test, lint and audit tools; requirements-dev.lock
├── frontend/
│   ├── app/                    # Next.js App Router page, layout, design tokens
│   ├── components/             # Dashboard, Hero, DistributionField, PinChart (3D), ControlPanel, MarketSignals, ...
│   ├── lib/                    # API client, instant preview, number formatting, 3D pin charts (pins/) (+ tests)
│   ├── scripts/smoke.mjs       # Browser smoke test of the static site
│   ├── hooks/                  # useDebouncedValue, useAnimatedNumber
│   └── types.ts                # Mirrors backend/schemas.py
├── docs/                       # Architecture, setup, usage, API, deployment, results, roadmap
└── .github/workflows/          # ci.yml: checks on every push; pages.yml: the GitHub Pages site
```

## Installation

**Prerequisites:** Python 3.11+, Node.js 22+ (20.19+ also works). One optional free API key, for live prices: [Alpha Vantage](https://www.alphavantage.co/support/#api-key). SEC EDGAR and FRED need no key.

```bash
git clone https://github.com/panda-aditya/lumina-engine.git
cd lumina-engine
```

Backend:
```bash
cd backend
python -m venv venv
source venv/bin/activate        # Windows: .\venv\Scripts\Activate.ps1
pip install --require-hashes -r requirements-dev.lock   # pinned versions; production: requirements.lock
cp .env.example .env            # then fill in your keys
```

Frontend:
```bash
cd frontend
npm install
```

Step-by-step walkthrough: [docs/setup.md](docs/setup.md).

## Configuration

API keys live **server-side**, in `backend/.env` (gitignored). The frontend never sees them. The one exception is a visitor's own Alpha Vantage key, sent in the `X-Alpha-Vantage-Key` header when the server has none; it's used for that request only and never stored or logged ([details](docs/deployment.md#visitors-own-keys)).

| Variable | Required? | Notes |
|---|---|---|
| `ALPHA_VANTAGE_API_KEY` | No, falls back to demo data | Free tier: 25 calls/day, daily-close prices |
| `FRED_API_KEY` | No | Without it, FRED's public CSV is used (no key needed) |
| `SEC_USER_AGENT` | Recommended | SEC asks for a real contact string, e.g. `Lumina-Engine you@example.com` |
| `FRONTEND_ORIGINS` | No | Comma-separated CORS allowlist; default `http://localhost:3000` |
| `LUMINA_SCHEDULER` | No | `on` runs the daily ingestion job inside the API process; default `off` |
| `LUMINA_DB_PATH` | No | The SQLite store; default `backend/data/lumina.db` |

More options (ingestion time, request-time refreshes, the Alpha Vantage daily budget, the universe file) are documented in `backend/.env.example`.

`GET /api/config` reports whether keys are configured (booleans only).

## Running

Fill the data store (from `backend/`, venv active). Optional: the API also fetches any data it doesn't have on first use.
```bash
python -m jobs.ingest
```

Backend:
```bash
uvicorn main:app --reload --port 8000
```
Health check: http://localhost:8000/api/health · Store status: http://localhost:8000/api/data/status · API docs: http://localhost:8000/docs

To keep the store fresh, set `LUMINA_SCHEDULER=on`, or run `python -m jobs.ingest` daily from cron.

Frontend (from `frontend/`):
```bash
npm run dev
```
Dashboard: http://localhost:3000

## Usage

1. Enter a ticker (e.g. `DDOG`, `MSFT`, `WMT`) and press Enter.
2. Check the data-source badge: live or demo, and why if demo.
3. Read **What the Market Is Pricing In**: the growth and margin today's price implies, next to the company's own.
4. Read **Market Signals**: how the market's valuation moved the default growth, the equity risk premium in use, and today's market regime. Switch to **Inform only** to see the defaults without them.
5. Move the sliders (near-term growth, target FCF margin, terminal growth, SBC treatment). Each starts at the company's own default; **Reset** returns to it.
6. Use the valuation pipeline, revenue trajectory, Monte Carlo range and sensitivity heatmap to see how the number was built and how fragile it is.

Full guide: [docs/usage.md](docs/usage.md).

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness check |
| GET | `/api/config` | Whether server-side keys are configured |
| GET | `/api/data/status` | What the data store holds; recent ingestion runs |
| POST | `/api/valuation/{ticker}` | Runs the valuation; optional `X-Alpha-Vantage-Key` header |

Request and response reference: [docs/api.md](docs/api.md).

## Testing

```bash
cd backend
pytest
ruff check . && ruff format --check .
mypy .
```
```bash
cd frontend
npm test
npm run lint
```
The static-site smoke test (as CI runs it) is in [docs/deployment.md](docs/deployment.md#building-it-locally).

The backend tests need no network or keys: SEC data comes from recorded `companyfacts` fixtures. They cover:
- parser golden values against 10-K figures;
- the DCF against a plain reference loop;
- the equity bridge, solvers, sensitivities and Monte Carlo calibration;
- the terminal value's release of growth spending (against the value-driver formula), the adjusted beta, the floor at zero, and the market calibration check's helpers;
- providers (retries, quotas, typed failures), the store (exact round trips, as-of reads), ingestion jobs and the request path's data policy;
- the evaluation universe rule and the backtest, including a check that rewriting every filing made after a date changes no forecast made before it;
- base-rate fitting (the parser's tag rules on SEC frames, no table seeing later outcomes) and the committed tables;
- market signals: the public float as the parser and the backtest panel each find it, floats filed with a scaling mistake, the market growth lines, "inform" mode, regime readings, the insider-trade aggregation;
- the equity risk premium: reading Damodaran's spreadsheet, the nowcast, its fitted coefficients, and its effect on WACC and value;
- the signal tests: short-interest and news-tone downloads, the rolling-origin and spread comparisons (a real signal passes, noise doesn't), the SEC-based return and the walk-forward return model;
- a visitor's key: passed for one request, rejected if malformed without being echoed, never logged or stored;
- key redaction, and the full HTTP path for five companies, including a check that store-backed requests make no vendor calls and stay under 50 ms.

## Design decisions

- **Free cash flow, not an operating-margin proxy.** Valuation needs the cash a business generates after reinvestment, so the model uses CFO − capex − SBC from the cash-flow statement. Companies that don't report it get an after-tax operating-income proxy, flagged in the response.
- **Stock-based compensation is a cost by default.** The model divides by today's share count, so leaving SBC out would count the dilution nowhere. It's a toggle, because analysts disagree.
- **Defaults come from base rates, not extrapolation.** Recent growth mean-reverts strongly, so default growth is the median next-year growth of companies of the same size, recent growth and market valuation, fading to terminal growth. The default margin is today's margin. A company that isn't FCF-positive gets the median margin similar companies had five years later. The model doesn't assume a company will become more profitable than its peers did; the reverse DCF shows how much the price assumes instead.
- **Real filings are never mixed with demo data.** If only one of financials and market data is live, both switch to the demo company.
- **Reverse DCF compares like with like.** It solves for near-term growth and target margin, the same quantities as the sliders and the company's history, rather than a perpetual growth rate that would look low for every growth company. It solves over at least 10 years, so a price that assumes long growth isn't read as growth that must all happen in five, and reports the growth as an average a year next to the model's over the same years.
- **Growth spending is released in the terminal value.** Holding today's FCF margin forever charges a fast grower's investment to a future in which it grows at 2.5%. The terminal margin adds back reinvestment × (1 − terminal growth ÷ the growth it funded). The [calibration check](docs/calibration.md) showed the bias this removes and that the model is about level with the market on average, so terminal growth stays at 2.5%.
- **One DCF implementation.** A single vectorized function serves the base case, Monte Carlo, the grid and the solvers, so they can't drift apart, and a request is fast enough for live sliders.
- **Sentiment has to earn its place.** Each market signal was tested on every US filer, 2017–2024, against the base rates without it, then in the app's backtest and a fresh holdout. Only the market multiple passed, so it is the only one that changes a number; the regime readings are labelled context. The public float comes from the 10-K, so it is point-in-time and needs no price history; one filed with a scaling mistake is set aside.
- **Vendors are called by jobs, not requests.** Requests read a store that ingestion keeps fresh. That keeps requests fast and within the free Alpha Vantage quota, and stops one failed call from affecting other users. Every stored record is stamped with the date it became public, so the evaluation harness (roadmap Phase 2) can backtest without look-ahead.

## Limitations

- Built for operating companies; not designed for banks, insurers or REITs.
- No explicit buyback or dilution forecast: today's diluted share count is held flat.
- Operating leases aren't in the equity bridge yet (finance leases are, where tagged with debt), and the exit-multiple cross-check uses a generic 6× EV/Revenue.
- Alpha Vantage's free tier gives the latest daily close, not intraday prices, and allows 25 calls a day: one per ticker, plus one a day for the S&P 500 series that beta is measured against (about 20 tickers); larger universes refresh oldest-first over several days. Beta is the slope of the company's monthly returns on the S&P 500's (SPY) over the last five years, adjusted toward 1 for the discount rate. A company with under three years of monthly prices, or a key whose plan lacks the monthly series, gets 1.0 (noted in the app).
- The forecasts are measured, and the [backtest](docs/base-rates.md) shows what's left:
  - growth is under-forecast by about 3 points a year at 3–5 years, because paths fade to 2.5% terminal growth while 2019–2025 nominal growth ran higher;
  - the P10–P90 band holds 68% of 5-year outcomes, against 80%;
  - base-rate defaults mark down genuine outliers: a company growing 78% defaults to about 18%. The default is the typical case, and the slider sets any other view.

  The market multiple narrows this a little (a company the market values richly gets a higher default); no other free signal tested helped. See [docs/sentiment.md](docs/sentiment.md).
- The public float is measured once a year, at the end of the second fiscal quarter, so the market multiple can be up to 18 months old. It understates market value for companies with large insider or parent holdings.
- The GitHub Pages site serves a fixed list of tickers, refreshed each weekday; its sliders are estimated in the browser from the backend's sensitivities rather than recomputed.

## Roadmap

[docs/audit-and-sentiment-roadmap.md](docs/audit-and-sentiment-roadmap.md). Done:
- Phase 0 (base model);
- Phase 1 (point-in-time data platform);
- Phase 2 (evaluation harness and [baseline](docs/evaluation-baseline.md));
- Phase 3 with free data sources;
- Phase 4 ([base-rate defaults](docs/base-rates.md) and [market sentiment](docs/sentiment.md));
- the deployment and type-checking parts of Phase 6.

Deferred: the return-prediction layer (Phase 5), which needs years of daily prices for hundreds of companies, and no free source can be scripted for that today.

## Contributing

Issues and pull requests are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE).

## Author

**Aditya Panda** · [GitHub](https://github.com/panda-aditya)
