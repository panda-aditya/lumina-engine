# Architecture

## Request flow

```mermaid
flowchart LR
    subgraph Jobs["Ingestion (python -m jobs.ingest, cron or LUMINA_SCHEDULER)"]
        SEC["SEC EDGAR: ticker map + companyfacts"]
        AV["Alpha Vantage: monthly adjusted prices (price, beta), GLOBAL_QUOTE (+ OVERVIEW on paid plans)"]
        FRED["FRED public CSV: DGS10 + regime series"]
    end
    Jobs --> Store[("Point-in-time store (SQLite)")]
    UI["Dashboard: ticker + sliders"] -- "POST, debounced 300 ms" --> API["FastAPI: /api/valuation/{ticker}"]
    UI --> Preview["Instant preview from the last response's sensitivities"]
    API --> DS["data_service: store first"]
    DS --> Store
    DS -. "only for data never stored" .-> Jobs
    DS --> Parser["sec_parser: annual periods, FCF items, balance sheet, shares"]
    Parser --> Service["valuation_service"]
    Service --> Engine["valuation_engine: vectorized annual DCF"]
    Engine --> MC["Monte Carlo: same DCF, 5,000 scenarios"]
    Engine --> Reverse["Reverse DCF + sensitivities"]
    Service --> Signals["Market signals: float / revenue, regime readings"]
    Service -- "JSON response" --> UI
```

1. The dashboard sends `POST /api/valuation/{ticker}` with the current assumptions and `sentiment_mode`, 300 ms after the last slider move. The ticker itself is committed on Enter, not per keystroke. If the server has no market-data key and the visitor gave one, it goes in the `X-Alpha-Vantage-Key` header.
2. The backend resolves the CIK from the stored copy of SEC's `company_tickers.json` unless the request passes `cik`.
3. **Data loading** (`data_service.py`). Financials, market data and the risk-free rate are read from the point-in-time store (next section), so a request normally makes no vendor call. Data the store has never held (a ticker nobody has looked up yet) is fetched once and stored. Stale data is refreshed in the request only when `refresh_on_request` is on: the default without the scheduler. A failed refresh keeps serving the stored data and adds a data note; demo data is used only when nothing was ever stored. Failed attempts are retried after 30 s at the earliest, and parsed filings are cached in memory, so a warm request takes about 5 ms. The regime series are read from the store in parallel. A visitor's key builds a one-off market-data provider for that request; it is never stored, cached or logged.
4. **Parsing** (`sec_parser.py`). XBRL facts are keyed by *period end date*, not by the filing's fiscal year. Only ~365-day durations from 10-K filings count as annual, and the latest-filed value (a restatement) wins. Tag fallbacks are chosen per period; a missing tag stays missing (`None`), never zero. The parser also reads:
   - operating cash flow, capex (plus capitalized software) and stock-based compensation;
   - the latest balance sheet: cash and marketable securities, debt, minority interest;
   - the latest diluted share count, with a cover-page cross-check for stock splits;
   - the public float reported with the latest 10-K (`dei:EntityPublicFloat`, at most 400 days before the fiscal year end).
5. **Consistency guard** (`valuation_service.reconcile_sources`). If exactly one of financials and market data fell back to demo, both switch to the matched demo company. Real filings are never mixed with a fictional price or share count.
6. **Company defaults** (`valuation_service.model_defaults`, from `valuation_engine.py` and `base_rates.py`):
   - free cash flow = operating cash flow − capex − SBC; the current margin is revenue-weighted over the last 3 fiscal years;
   - the growth anchor (the company's recent growth) is the recency-weighted average of YoY growth, each older year getting half the weight of the next;
   - near-term growth defaults to the base rate: the median next-year growth of companies of the same size and growth anchor, and, in `apply` mode with a public float, the same market multiple (log of float ÷ revenue); both versions are reported in `market_signals`. A float above $10 trillion, or above 300 times the largest revenue in the history, is taken as a scaling mistake in the filing (`base_rates.believable_float`): it isn't used, and a data note says why;
   - the target margin defaults to the current margin, or, for a company that isn't FCF-positive, to the median margin five years later of companies of its size and margin;
   - the forecast is 5, 7 or 10 years depending on the growth anchor.
7. **Discount rate** (`financial_models.py`, `erp.py`). CAPM cost of equity: FRED risk-free rate, beta and the equity risk premium. The beta is measured from five years of monthly returns against the S&P 500's (Alpha Vantage), then adjusted toward the market's 1.0, as Blume found betas drift (0.67 × measured + 0.33, `valuation_service.adjusted_beta`), and bounded to [0.3, 3.0]. In `apply` mode the premium is Damodaran's latest published implied premium for the S&P 500, moved by the changes in credit spread, 10-year yield and VIX since it was published (`erp_nowcast.json`), within 2–9%; in `inform` mode, or with no premium stored (or one more than 100 days old), it is 5.5%. Pre-tax cost of debt = risk-free rate + 1.5%; debt weight = debt / (debt + market cap), capped at 60%.
8. **DCF** (`valuation_engine.run_dcf`). Revenue grows at `near_term_growth` in year 1, fading linearly to terminal growth. The FCF margin moves linearly to the target. Cash flows are discounted mid-year, and a Gordon terminal value is added. Enterprise value + cash − debt − minority interest = equity value, ÷ diluted shares, floored at 0 with a data note. The function is vectorized over scenarios: the base case, Monte Carlo, sensitivity grid and solvers all call the same code.
   - **The terminal value releases growth spending** (`valuation_engine.terminal_release`). Today's FCF margin is net of what the company spends to grow: the reinvestment, after-tax operating margin (operating income × 79%) minus FCF margin, both revenue-weighted over three years. That spending funded the revenue growth of those years. Growing at terminal growth needs only part of it, so the terminal margin adds back reinvestment × (1 − terminal growth ÷ that growth), clipped to [0, reinvestment]. This is the value-driver formula, NOPAT × (1 − g ÷ return on new capital), with the return on new capital implied by the company's own record. A company with no operating profit, no revenue growth or no reinvestment gets nothing added. The explicit forecast years are unchanged.
9. **Monte Carlo** (`monte_carlo.py`). 5,000 scenarios, each varying:
   - near-term growth (σ from base rates: how far similar companies' next-year growth spread, given size, growth anchor and the company's own growth volatility);
   - target margin (σ from base rates on size, margin and margin volatility, + ¼ of any distance between a user-set target and the default);
   - beta (σ 0.15);
   - terminal growth (σ 0.5 point, centred, clipped only to stay 1 point below WACC).
10. **Reverse DCF.** Solved over the forecast or 10 years, whichever is longer, so that a price assuming long growth isn't read as growth that must all happen in five. Bisection finds the near-term growth that reproduces the price; the response reports it, and the average revenue growth a year over the window on that path, next to the base case's average over the same window. A closed-form solve (value is linear in margin) finds the implied target margin.
11. **Sensitivities.** Central finite differences of value per share with respect to each slider, and to the equity risk premium; the frontend uses them for its instant preview (including switching `sentiment_mode`).
12. **Market signals** (`valuation_service.market_signals`, `sentiment.py`). The public float, float ÷ revenue, growth with and without the market multiple, the equity risk premium (published, nowcast, constant, which one is used), and each regime series' latest value with its percentile since 2009. The regime readings are context: they don't feed the model.

A warm request (data in the store) takes about 5 ms.

## Data store and ingestion

`store/` is a SQLite database (`backend/data/lumina.db` by default). Every record carries the date it became public, so a backtest can ask "what was known on date D?" without leaking later information:

| Table | Holds | Point-in-time key |
|---|---|---|
| `sec_facts` | The XBRL facts the parser reads, one row per fact per filing; a restatement adds a row | `filed` (filing date) |
| `companies` | Name, when the facts were last fetched, latest filing date | |
| `tickers` | SEC's ticker → CIK map | |
| `market_snapshots` | Price, trading day, market cap, shares, beta; every fetch is kept | `fetched_at` |
| `macro_observations` | FRED series (`DGS10`; `BAA10Y`, `VIXCLS`, `T10Y2Y` for the regime readings and the ERP nowcast) and Damodaran's implied ERP (`ERP_IMPLIED`, monthly) | `available_at` = date + publication lag |
| `provider_calls` | Alpha Vantage calls per day, so the 25-call budget survives restarts | |
| `ingestion_runs` | Each job's start, end, status, counts and first errors | |

`Repository.company_facts(cik, as_of=date)` rebuilds a `companyfacts` document from facts filed on or before that date, which the parser reads exactly like the original. A test checks that the round trip is exact for all five golden-file companies.

`jobs/ingest.py` runs four jobs, each recorded in `ingestion_runs`:
- `ticker_map`, daily;
- `sec`: companyfacts for every universe ticker and every company already stored;
- `market`: Alpha Vantage quotes, refreshed oldest-first until the daily budget is used;
- `macro`: incremental FRED observations, from FRED's API with a key or its public CSV without one, and Damodaran's implied ERP spreadsheet when the stored one is out of date.

Anything fetched recently is skipped. The tickers come from `universe.txt` plus every ticker already in the store. Run it from cron (`python -m jobs.ingest`), or set `LUMINA_SCHEDULER=on` to run it inside the API process daily at `LUMINA_INGEST_AT_UTC` and once at startup.

`providers/` is the one interface to vendors. Each provider:
- rate-limits its own calls (SEC: 10/s; FRED: 2/s; Damodaran: 1/s; Alpha Vantage: 1/s plus the daily budget);
- retries connection errors, 429s and 5xx responses with exponential backoff, honouring `Retry-After`;
- raises `ProviderError` with a stable reason (`no_api_key`, `rate_limited`, `not_found`, `invalid_response`, `request_failed`; Alpha Vantage adds `premium_endpoint`) and a redacted message.

Providers never fall back to demo data: that decision belongs to `data_service.py`.

## Evaluation

`evaluation/` checks the model's forecasts against what later happened, using the store's as-of view, so a forecast can only see what was filed by its date:
- `universe.py` draws the fixed evaluation universe from SEC data alone: 300 US non-financial operating companies with at least $1B of 2018 revenue, including those since acquired or delisted. It is committed as `evaluation/universe_2018.csv`. A holdout of 150 more, drawn by the same rule with another seed and excluding the 300, is `evaluation/universe_2018_holdout.csv`; it is for confirming a change once, not for tuning.
- `backtest.py` stores those companies' filings in a separate database (`backend/data/evaluation.db`). For each fiscal year from 2018 on, it rebuilds what was public on the day that year's 10-K was filed and makes the forecast the app would have made then. It scores that forecast against the next five years as first published, alongside naive baselines.

- `calibration.py` checks the model against market values rather than outcomes: the app's default valuation of each company six months after each fiscal year, against its public float that day, with and without the terminal value's release of growth spending. It writes `evaluation/results/calibration.json` ([calibration.md](calibration.md)).

`MonteCarloSimulator.draw` gives the backtest the app's own scenario draws, so the intervals it scores are the ones the app shows. Each growth forecast is also scored without the market multiple (`base_rate_only`). Results are in `evaluation/results/` (holdout: `evaluation/results/holdout/`), [evaluation-baseline.md](evaluation-baseline.md) (before base rates), [base-rates.md](base-rates.md) and [sentiment.md](sentiment.md).

Three more modules test signals across every US filer rather than the universe:
- `erp.py` fits and tests the ERP nowcast against Damodaran's history and writes `erp_nowcast.json`;
- `signals.py` runs rolling-origin tests of short interest and news tone (growth) and of disagreement measures (the growth spread), writing `evaluation/results/signals.json`;
- `returns.py` is the Phase 5 test: a walk-forward model of 12-month returns measured from SEC public float and shares outstanding, writing `evaluation/results/returns.json`.

## Base rates

`jobs/base_rates.py` downloads SEC XBRL frames (each filer's annual revenue and cash flows since 2009) and fits `base_rates.json`. That file holds one table per as-of fiscal year, each fitted only on outcomes known by then. Each table holds, by size bucket:
- a median line for next year's growth against the growth anchor, and a second with the market multiple added (from the `dei:EntityPublicFloat` frames, by the app's rule for floats filed with a scaling mistake, checked against the history up to each origin);
- a median line for the margin five years later against today's;
- the spread of each.

`base_rates.py` loads the tables. The app uses the latest; the backtest gives a forecast from fiscal year *t* the table as of *t − 1*. The tables are committed and refitted about once a year, so requests never depend on the job having run.

## Market sentiment

`jobs/sentiment_data.py` fetches the free research data: the public float and shares-outstanding frames, SEC's quarterly Form 4 datasets (aggregated to per-company monthly purchase and sale totals), the FRED regime series, FINRA short interest and GDELT news tone. Two market signals feed the model: the public float (through the base-rate market line) and the implied equity risk premium (`erp.py`, from the ingestion's Damodaran data). `sentiment.py` turns regime values into readings for display. Why only these two: [sentiment.md](sentiment.md).

## Static site

`scripts/build_snapshots.py` runs the same data path and model for a list of tickers, in both `sentiment_mode`s, and writes `frontend/public/snapshots/{TICKER}.json` plus an `index.json`. With `NEXT_PUBLIC_STATIC_SNAPSHOTS=1`, the frontend is exported as a static site (`output: "export"` with a base path). `lib/api.ts` reads a snapshot instead of calling the API, and slider moves stay as instant previews. `.github/workflows/pages.yml` builds and publishes it ([deployment.md](deployment.md)).

## Module responsibilities

| Module | Responsibility |
|---|---|
| `settings.py` | Configuration from the environment / `.env` |
| `http_utils.py` | Redacts API keys from exception text and log records |
| `providers/` | SEC, Alpha Vantage, FRED and Damodaran clients: rate limiting, retries, typed failures |
| `store/` | Point-in-time SQLite store: schema migrations and the repository |
| `jobs/ingest.py`, `jobs/scheduler.py` | Ingestion jobs and CLI; the optional in-process daily scheduler |
| `data_service.py` | The request path's data policy: store first, write-through, refresh rules, demo fallback |
| `sec_parser.py` | `companyfacts` JSON → `FinancialHistory` (annual series, balance sheet, shares, warnings) |
| `models.py`, `demo_data.py` | `MarketSnapshot`; the flagged demo company |
| `cache.py` | Bounded, thread-safe TTL cache with per-value TTLs and single-flight loading |
| `financial_models.py` | CAPM, cost of debt, market debt weight, WACC (scalar and vectorized) |
| `erp.py`, `erp_nowcast.json` | The equity risk premium: the published implied premium moved to today by the fitted nowcast |
| `valuation_engine.py` | Growth/margin anchors, FCF profile, the vectorized DCF, exit-multiple cross-check, reverse-DCF solvers, sensitivities |
| `base_rates.py`, `base_rates.json` | Base-rate tables (default growth, margin for companies that aren't FCF-positive, Monte Carlo spreads), one per as-of year |
| `jobs/base_rates.py` | Fits `base_rates.json` from SEC XBRL frames ([results](base-rates.md)) |
| `jobs/sentiment_data.py` | Fetches and caches the public float, shares outstanding, insider trades, FRED regime series, short interest and news tone ([results](sentiment.md)) |
| `sentiment.py` | Regime series metadata, percentiles and readings; the `sentiment_mode` values |
| `monte_carlo.py` | Scenario sampling over the same `run_dcf` |
| `valuation_service.py` | Pure orchestration: data + assumptions → `ValuationResponse` (no I/O; used directly by tests) |
| `schemas.py` | Pydantic request/response models (mirrored in `frontend/types.ts`) |
| `main.py` | FastAPI app: CORS, routers, scheduler lifecycle |
| `api/` | Endpoints: `status.py` (health, config, data status), `valuation.py` (valuation, the visitor-key header, error mapping); `deps.py` holds the settings, data service and scheduler they share |
| `scripts/record_sec_fixtures.py` | Records trimmed `companyfacts` fixtures for the golden-file tests |
| `scripts/build_snapshots.py` | Precomputes valuations for the static GitHub Pages site |
| `evaluation/universe.py` | The fixed evaluation universe: 300 US non-financial companies sampled by a rule set on 2018 data, and a 150-company holdout |
| `evaluation/backtest.py` | Point-in-time backtest of the model's revenue-growth and FCF-margin forecasts, with baselines and calibration ([results](evaluation-baseline.md)) |
| `evaluation/erp.py`, `evaluation/signals.py`, `evaluation/returns.py` | Tests of the ERP nowcast, of short interest, news tone and spread inputs, and of a 12-month return model ([results](sentiment.md)) |
| `evaluation/calibration.py` | Model value against market value across the evaluation companies ([results](calibration.md)) |
| `scripts/lock.sh` | Regenerates the hash-pinned `requirements.lock` and `requirements-dev.lock` |

## Frontend state management

- `app/page.tsx` owns the committed ticker, the assumptions (including `sentiment_mode`) and the visitor's key. `null` growth or margin means "company default". The visitor's key is kept in `sessionStorage`, so it lasts until the tab closes.
- The backend call is debounced 300 ms and fetched with SWR (`keepPreviousData`), so the UI doesn't flash a loading state while dragging. A previous ticker's response is never shown as the current ticker's.
- `lib/preview.ts` estimates the effect of a slider move from the last response's `sensitivities`, measured from that response's own `assumptions`, so the baseline can't go stale. Estimates are marked "~" until the backend confirms. Switching `sentiment_mode` swaps the default growth between `market_signals`' two values, so it previews without a round trip.
- In static mode (`STATIC_MODE` in `lib/api.ts`), the fetcher reads the snapshot for the mode, and estimates stay estimates.
- `lib/format.ts` holds shared number formatting. `hooks/useDebouncedValue.ts` and `hooks/useAnimatedNumber.ts` back the debounce and the number tweening.
- The page has the look of [adityapanda.dev](https://adityapanda.dev), so the write-up and the engine read as one site. Its tokens are in `app/globals.css`: near-black ground, bone ink, hairline panels, Instrument Sans with Geist Mono, and one accent (`#ff5a24`) used only for a heading's full stop, the section numbers, the chip with the value-vs-price figure, the median and the price, and the central sensitivity cell. There is no green and red; direction is in the words and the sign. Dark only.
- Layout (`components/Dashboard.tsx`): the site's header (`SiteHeader`, linking home, to the write-up and to GitHub), the headline (`Hero`: "Apple is worth $139.", the reverse DCF as the lede, the company picker), the distribution as a field of pins (`DistributionField`: a split normal fitted to P10, P50 and P90, so it is drawn from percentiles, not the trials themselves), then numbered sections beside a sticky assumptions aside: 01 Value, 02 What the price implies, 03 Market signals, 04 Revenue, 05 From revenue to value, 06 Distribution, 07 Sensitivity, and a "Next company" link in static mode.
- 3D charts (`components/PinChart.tsx`, `lib/pins/`): the distribution, revenue, percentile bands and sensitivity grid are fields of pins drawn with three.js in adityapanda.dev's style. `lib/pins/shapes.ts` turns a response into pin heights, colours, accent pins, labels and what the cursor reads (pure functions, tested in `shapes.test.ts`); `lib/pins/engine.ts` draws them (instanced boxes, a key light with shadows, the cursor as a light with ripples, drag to turn) and moves the pins to new heights when the numbers change, drawing only while the chart is on screen and something moves. three.js loads on demand; without WebGL the flat SVG and Recharts versions show, and they are the first paint. Sensitivity colours (`cellColour`): lightness for value across the grid's own range, steel blue below the price and ember orange at or above it.
