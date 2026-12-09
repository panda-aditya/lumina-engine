# Lumina Engine — Project Audit & Market-Sentiment Roadmap

*December 2026*

This document has two parts:

1. **Audit** — what is wrong or weak in the current codebase today, with evidence, ranked by severity.
2. **Roadmap** — how to extend the prediction model so that it is driven by market sentiment as well as SEC filings, in an order that keeps every step measurable.

The short version: the current model has several correctness bugs that would distort any signal layered on top of it, so they get fixed first. Sentiment is then added through three economically justified channels (discount rate, growth prior, uncertainty) plus a separate, backtested return-prediction layer, rather than as a fudge factor on the headline value.

---

## Status

**Phase 0 is done** (see [CHANGELOG.md](../CHANGELOG.md)). Findings C1–C10, S1–S4, M1, M4, M5 and M7 are fixed, each with a regression test, and the backend engineering items in §1.4 are addressed. M2 is done (the recency-weighted growth anchor in Phase 0, the size-bucket base rate in Phase 4's first part). M3 is done: market-value debt weights are in, and the ERP follows the market's implied premium (channel A). M6 is still open; M8 is closed by Phase 2. S5 (request-cost limits) matters only once the API is deployed publicly; the GitHub Pages site has no API.

**Phase 1 is done.** The modules:
- `providers/`: one interface for SEC, Alpha Vantage and FRED, with rate limits, retries and typed failures;
- `store/`: a point-in-time SQLite store, with SEC facts keyed by filing date, market snapshots by fetch time and macro series by publication date;
- `jobs/`: the ingestion CLI and an optional in-process daily scheduler;
- `data_service.py`: requests read the store.

Exit criteria:
- The ingestion job populates the universe.
- Requests for stored data make no vendor calls; a test asserts this.
- Warm p50 latency is about 5 ms, against a 50 ms target.

Where Phase 1 differs from the plan:
- The backend keeps its flat layout (`providers/`, `store/`, `jobs/` beside the existing modules) rather than moving to `backend/lumina/`; the module split is the same.
- Data the store has never held is fetched once during the request that needs it (write-through), so any ticker still works without being in the universe; it is then refreshed by the daily job.
- Daily price *history* is not ingested yet. Only the latest quote is stored, because the free Alpha Vantage tier allows 25 calls a day. A price-history source is Decision 4 below, needed by Phase 5.
- Changed SEC filings are detected by refetching each company's `companyfacts` daily. EDGAR's submissions or daily-index feeds could limit refetches to companies that filed, which matters once the universe is in the hundreds.

Where Phase 0 differs from the plan below:
- The 3× truncation heuristic was kept, as a warning-raising backstop against inconsistent early XBRL data, rather than removed. With the parser fixed it no longer fires on any of the five golden-file companies.
- Demo fallbacks are cached for 30 seconds instead of never, so an outage doesn't send every request to a failing vendor.
- `mypy` and Playwright (Phase 6) came later, with Phases 3 and 4 (below).

**Phase 2 is done.** Results: [evaluation-baseline.md](evaluation-baseline.md). The modules are `evaluation/universe.py` (the fixed universe) and `evaluation/backtest.py` (the point-in-time backtest). The backtest scores the current model's revenue-growth and FCF-margin forecasts, and its Monte Carlo bands, on 300 companies (1,683 forecast origins, FY2018–FY2025). It uses EDGAR data only.

Exit criteria:
- Baseline numbers are published in `docs/`, and the raw observations are committed.
- Every later change is measured against them: CONTRIBUTING requires a re-run and the deltas in the PR.

What the baseline changes in this plan:
- M8 is closed.
- M2's base-rate fade is now a measured need. At 1–3 years, past growth doesn't beat zero growth, and fast growers are over-forecast by about 34 points. So channel B is compared against a base-rate-shrunk anchor, not only today's model.
- Channel C has a concrete target: the bands hold 64% of 1-year and 54% of 5-year outcomes, against 80%.
- The generic 15% target margin (for companies that aren't FCF-positive) is the main source of margin bias. Replacing it with an industry base rate is added to Phase 4.

Where Phase 2 differs from the plan:
- FCF-margin forecasts are scored too, not only revenue growth.
- Coverage is tested on revenue and margins only: testing value per share against later prices needs the price history planned for Phase 5.
- Universe membership uses SEC's 2018 frames, which include revenue reported later. As a result, 14 companies that listed or were spun off after 2018 are included, entering at their first 10-K. This is disclosed in the report.
- The backtest found one parser gap, now fixed: a utility revenue tag.

**Phase 4, first part: base rates, done.** Results: [base-rates.md](base-rates.md). The defaults no longer take a company's recent history at face value. Near-term growth is the median next-year growth of companies of the same size and recent growth. A company that isn't FCF-positive gets the median margin five years later of companies of its size and margin. Both Monte Carlo spreads come from the same base rates. `jobs/base_rates.py` fits the tables from SEC XBRL frames, one table per as-of year, and the backtest uses the table each forecast would have had. The modules are `base_rates.py`, `jobs/base_rates.py` and `base_rates.json`.

Exit criteria:
- An out-of-sample improvement, chosen on one half of the universe and confirmed once on the other. Revenue-growth error now beats zero growth at every horizon: 13.4 vs. 13.9 at 1 year, 6.0 vs. 7.9 at 5.
- Bands hold 73–77% of revenue outcomes at 1–4 years and 67% at 5, against 80% (was 54–64%). Margin bias for companies that aren't FCF-positive is +3.0 at 5 years (was +16.8).

What it changes in this plan:
- Channel B's growth prior is in place. A sentiment or consensus signal now has to beat this base rate, not the old anchor.
- Channel C's target moves: the band is close to calibrated up to 4 years without sentiment, so disagreement-scaling has to improve calibration from there. The 5-year shortfall comes from the fade to 2.5% terminal growth, which leaves growth under-forecast by about 3 points a year at 3–5 years. That fade target belongs to channel A (regime) and is open.
- M5 is mostly addressed: growth and margins are randomized with calibrated spreads. Growth–margin correlation and fade-length uncertainty are still open.

Where it differs from the plan:
- The margin base rate is conditioned on size and today's margin, not industry: SEC frames carry no industry code, and size and margin already remove the bias. An industry split can follow if a backtest shows it helps.
- The base-rate margin replaces only the generic 15% (companies that aren't FCF-positive). Applying it to every company was tested and didn't help.

**Phase 3 (free sources) and the rest of Phase 4: done.** Results: [sentiment.md](sentiment.md). The whole budget was free data (Decision 1). Every source needs no key:
- `jobs/sentiment_data.py` caches the public float and shares outstanding from SEC XBRL frames, SEC's quarterly Form 4 datasets (2009–2026), the FRED regime series from FRED's public CSV, FINRA short interest (from December 2017) and GDELT news tone;
- the daily ingestion stores the regime series point-in-time beside `DGS10`, and Damodaran's monthly implied ERP.

Channel B, the growth prior, uses the market's own valuation as `S_company`: log(public float ÷ revenue), from the 10-K cover page. It is point-in-time by construction and needs no price history. A float filed with a scaling mistake (above $10 trillion, or above 300 times the company's largest revenue) counts as missing. Each signal family was tested by ablation against the base-rate growth line, rolling origin 2017–2024 across every US filer:

| Signal | Next-year growth MAE, base rate alone → with it | Outcome |
|---|---|---|
| Market multiple | 14.17 → 13.98 (8 of 8 years) | `apply` |
| Insider net purchases (Form 4), on top | 13.98 → 13.95 (6 of 8), counter-intuitive sign | Not used |
| Credit spread, VIX, yield curve, on top | 14.05, 14.05, 13.99 | `inform` only |
| Market multiple for the 5-year margin | 7.23 → 7.27 | Not used |

The app's backtest confirmed the market multiple at every horizon:
- the main universe, 1 year: 13.42 → 13.22; 5 years: 6.04 → 5.86;
- a fresh 150-company holdout, drawn after the method was fixed: 12.61 → 12.48 and 5.67 → 5.55.

Exit criteria:
- Signals are stored point-in-time, with coverage: 87.0% of reference-class company-years have a usable public float; 93% have an insider trade.
- Each channel shows an out-of-sample improvement and is applied, or is `inform`-only or unused; each case is documented in [sentiment.md](sentiment.md).

What shipped in the app:
- `sentiment_mode` on the request: `apply` (default) or `inform`. There is no separate `off`, because `inform` already leaves the valuation as the fundamentals give it. The default is `apply`, not the `inform` Decision 2 recommended, because channel B passed its gate. A user-set growth rate always wins.
- `market_signals` on the response, in place of the planned `sentiment` block: the public float, float ÷ revenue, default growth with and without the multiple, and the regime readings with their percentile since 2009.
- A Market Signals panel, with the apply/inform toggle and the growth effect in points.

Where it differs from the plan:
- **Channel A (regime → ERP) was done after the rest, differently from the plan.** The planned mapping from the credit spread to Damodaran's implied premium tracked it worse (0.54 points of error) than carrying last month's value forward (0.21). What shipped: his latest published premium, moved by the changes in credit spread, 10-year yield and VIX since it was published (0.16 points; better in all 15 years tested). It is applied in `apply` mode and shown beside the constant 5.5% in `inform` mode. At today's premium (3.97%) values rise by 15–35% ([sentiment.md](sentiment.md#d-the-equity-risk-premium)).
- **Channel C (disagreement → Monte Carlo width) was tested and isn't used.** How unusual the market multiple is, insider trading activity and short interest (FINRA, reached through its API) were each added to the growth-spread fit. Only insider activity improved it in most years, by 0.3% (5 of 8 years, the fifth by 0.008 points); it hasn't been through the app's backtest and isn't used. The free data has no estimate dispersion. Filing tone was set aside: the Loughran–McDonald license doesn't fit an open project, and FinBERT needs every filer-year's 10-K text plus a model host. The bands hold 74–77% at 1–4 years without it.
- **Short interest** (channel B) made growth forecasts worse (better in 1 of 7 years). **News tone** (GDELT) has a download job and a test, but GDELT refused the most-reported companies' queries from the build environment and from an ordinary connection, so it was dropped untested.
- The panel shows the market multiple's effect in growth points, not as a dollar value bridge.
- There is no `GET /api/sentiment/{ticker}` history endpoint, and no sentiment-vs-price timeline: both need price history.
**Phase 5 was tested and isn't shipped.** No free, scriptable source has daily prices for hundreds of companies (Stooq checks for a browser; Alpha Vantage's free tier allows 25 calls a day), so the return comes from SEC data instead: the change in public float per share from one June 30 to the next, for December fiscal years (13,253 company-years, 2011–2024; it matches known price moves closely). A walk-forward logistic model on value, the previous year's return, growth, FCF margin, size, insider trades and short interest had no skill out of sample: mean IC 0.000 over 2014–2024 and a Brier score of 0.2506 against 0.25 for a coin flip. The app doesn't show a probability. Method and results: [sentiment.md](sentiment.md#phase-5-a-12-month-return-model).

**Phase 6 is done:**
- one vectorized engine (Phase 0);
- `ruff` and `mypy`, with the Pydantic plugin, clean on app code;
- CI on every branch and pull request;
- `pip-audit` and `npm audit`;
- Vitest, and a Playwright smoke test of the static site;
- `main.py` split: it builds the app; the endpoints are in `api/` (`status.py`, `valuation.py`, shared state in `deps.py`); schemas, services and data access were already separate modules;
- pinned, hash-checked Python lockfiles (`requirements.lock`, `requirements-dev.lock`, for Python 3.11 on, every platform), installed by CI and the Pages build; `scripts/lock.sh` regenerates them.

**Deployment.** `.github/workflows/pages.yml` publishes a static build to GitHub Pages: valuations precomputed by the backend for a fixed list of tickers, refreshed each weekday ([deployment.md](deployment.md)). On a shared backend with no market-data key, a visitor can supply their own in a request header. It is used for that request only and never stored. S5 (request-cost limits) still applies before the full API is exposed publicly; the Pages site has no API.

---

## How this audit was done

- Every tracked file was read: backend, frontend, docs, CI, config.
- Backend tests: **23/23 pass**. Frontend: `eslint` clean, `tsc --noEmit` clean.
- Model behaviour was probed numerically by running the **real FastAPI request path** (`POST /api/valuation/{ticker}`) with realistic mocked company data, so the numbers below come from the shipped code, not a re-implementation.
- SEC EDGAR, Alpha Vantage and FRED were not reachable from the audit environment. Data-layer findings are therefore demonstrated with synthetic payloads shaped like EDGAR's `companyfacts` JSON. They should be re-confirmed against live data as part of Phase 0.
- Git history was checked for committed secrets: **clean**. The only `.env*` file ever committed is `backend/.env.example`, with placeholders. SECURITY.md mentions that real keys once sat in a local copy of that file; if those keys have not been rotated yet, rotate them.

The existing test suite checks that the code agrees with itself (for example, vectorized vs. loop projection). It does not check that the outputs are financially correct, which is why everything below passes CI.

---

## Part 1 — Audit findings

Severity: **Critical** = produces materially wrong valuations or is a security exposure · **High** = misleading output or broken control · **Medium** = methodology weakness · **Low** = polish.

### 1.1 Correctness bugs in the model and data layer

| # | Sev. | Finding | Evidence | Fix |
|---|---|---|---|---|
| C1 | Critical | **SEC parser keys revenue by the filing's fiscal year (`fy`), not by the period the number describes.** Every 10-K restates the two prior years under the same `fy`, and some filers include 3-month Q4 figures with `form=10-K, fp=FY`. Whichever row comes last overwrites the annual value. This is the likely root cause of the "near-zero early years" that the 3× truncation heuristic was written to patch. (`backend/api_clients.py:102`) | Synthetic `companyfacts` with true 2024 revenue = 150 parses as **42** (a Q4 row won) or **120** (a comparative row won), depending only on row order. | Key by period `end` date, keep only ~365-day durations (or use the `frame` field, e.g. `CY2024`), de-duplicate by latest `filed`. Once the input is clean, remove the 3× truncation heuristic. |
| C2 | Critical | **Missing XBRL tags silently become 0.** Only `CostOfRevenue`, `SellingGeneralAndAdministrativeExpense` and `ResearchAndDevelopmentExpense` are read. Filers that use `CostOfGoodsAndServicesSold` (common among large-caps), or that report S&M and G&A separately (common in SaaS), get those costs as **0**, which inflates the operating margin up to the 60% clip. (`backend/api_clients.py:50-56`, `main.py:444-449`) | Same company, cost of revenue tagged vs. untagged: **$181.47 → $362.94 per share (2.00×)**. | Read `OperatingIncomeLoss` directly where available, add tag fallbacks, and treat "missing" as missing rather than zero. Better still, compute real FCF (see M1). |
| C3 | Critical | **No bridge from enterprise value to equity value.** `value_per_share = enterprise_value / shares`, with no cash, debt, leases or minority interest. For cash-rich or highly levered companies this is a direct error in the headline number. The "current market EV/Revenue" figure is actually market cap / revenue. (`valuation_engine.py:522`, `monte_carlo.py:133`, `main.py:590`) | By construction. | Equity = EV + cash & marketable securities − debt (− leases, − NCI), all from XBRL balance-sheet tags. Compute the real EV for the market multiple. |
| C4 | High | **FCF-margin slider is dead for any company whose current margin exceeds the slider value**, and the slider tops out at 45%. `compute_effective_target_margin` returns `max(slider, current)`, so dragging below the current margin does nothing. The README says the opposite ("unless a slider is deliberately dragged below it"). (`valuation_engine.py:138`, `ControlPanel.tsx:49`) | Company with a ~45% operating margin: slider at −10%, 10%, 25%, 45% gives **$272.20 every time**. The client-side preview moves the number anyway, then the backend snaps it back. | Use the current margin as the default starting position of the slider, not as a hidden floor. Widen the slider range to the company's actual margin. |
| C5 | High | **Retention multiplies growth, so for a shrinking company better retention makes it shrink faster.** `g_start = historical_CAGR × NRR`. With a negative CAGR, a higher NRR gives a more negative growth rate. (`valuation_engine.py:403`, `monte_carlo.py:75`) | Declining company: churn 2% → **$24.10**, churn 25% → **$24.74** (inverted). | Apply NRR additively (`g + (NRR − 1)`) or drop the coupling (see M4). |
| C6 | High | **Reverse-DCF panel compares a perpetual growth rate with a historical CAGR**, then colours the result green. These quantities are not comparable: a perpetual rate will almost always be far below a growth company's history, so nearly every growth stock reads as "a conservative implied bar". (`valuation_engine.py:183-259`, `MarketExpectations.tsx`) | High-growth probe: implied terminal growth **2.8%** vs. historical CAGR **49.4%** → green "Well below this company's own historical growth". | Solve for the *market-implied near-term revenue CAGR* (or the market-implied forecast period), holding terminal growth at a sane rate, and compare like with like. |
| C7 | High | **Headline value and margin of safety use different numbers.** The hero shows the base-case DCF, but `implied_margin_of_safety` is computed from the Monte Carlo P50. During a slider drag the preview recomputes margin of safety from the base case, so the figure jumps between two definitions. (`main.py:517`, `Hero.tsx`, `Dashboard.tsx`) | Base case **$133.32** vs. P50 **$134.86**; margin of safety shown **+3.7%** vs. +2.6% implied by the headline. | Pick one anchor (the base case, which is what's displayed) and use it everywhere. |
| C8 | Medium | **Monte Carlo clips terminal-growth draws at ≥ 0.5%** while the request and slider allow 0%, which biases the distribution upward at low growth. (`monte_carlo.py:215`) | Terminal growth 0%: base **$196.85** vs. P50 **$209.29** (+6%). | Clip to the same band the request validates, or centre the draws on a transformed scale. |
| C9 | Medium | **The "cohort decay" engine is dead code.** `CohortDecayModel` is built and passed into `MRRProjectionEngine`, but `project()` never calls it. The churn/expansion sliders only act through the NRR multiplier in C5. README, metadata and the "Cohort Decay" step in the UI describe something that does not run. | `grep` shows no call to `decay_curve` outside tests. | Delete it, or genuinely use it for SaaS names with disclosed NRR. Make README and UI match what runs. |
| C10 | Low | **Revenue conventions are inconsistent.** Starting MRR is the *trailing-year average* (`revenue / 12`), while each projected year's revenue is the *year-end run-rate × 12* (`arr_end="last"`). The two errors roughly offset by accident. (`valuation_engine.py:476`) | 40%-growth probe: Year-1 run-rate × 12 is 16.5% above the sum of the 12 projected months. | Model annual revenue directly (fiscal year over fiscal year). The monthly machinery adds nothing once the cohort model is gone. |

### 1.2 Methodology: what limits predictive quality

| # | Finding | Recommendation |
|---|---|---|
| M1 | **"FCF margin" is anchored to a pre-tax operating-margin proxy**: no tax, capex, D&A, working capital or stock-based compensation. Real FCF inputs exist in XBRL (`NetCashProvidedByUsedInOperatingActivities`, `PaymentsToAcquirePropertyPlantAndEquipment`, `ShareBasedCompensation`, `IncomeTaxExpenseBenefit`). | Compute historical FCF = CFO − CapEx (and decide explicitly whether SBC is treated as a cost; recommended yes). Ramp from *real* FCF margin. |
| M2 | **Growth anchor is a point-to-point CAGR over up to six years.** It is sensitive to endpoints, includes M&A step-changes, and ignores deceleration (a company that went 70% → 25% gets anchored near 45%). Base-rate evidence shows sales growth mean-reverts strongly (Chan, Karceski & Lakonishok, 2003). | Use recency-weighted YoY growth, fade toward a size-bucket base rate, and make fade speed a function of scale. This anchor is also where analyst consensus and sentiment will plug in (Part 2, channel B). |
| M3 | **Capital structure and ERP are constants for every company** (5% debt weight, 6% cost of debt, 5.5% ERP). | Market-value weights from XBRL debt + market cap; cost of debt from interest expense / debt or a rating spread; ERP driven by market regime (Part 2, channel A). |
| M4 | **SaaS-specific inputs drive a general-company model.** The churn/expansion sliders affect every ticker through the NRR multiplier; `cac`, `arpu_annual`, `new_logo_growth_rate_annual` and `gross_margin` only feed `cac_payback_months`, which the UI never shows (nor `rule_of_40`). | Replace with general levers: near-term growth, fade length, target FCF margin, terminal growth. Keep NRR only for companies that disclose it. |
| M5 | **Monte Carlo uncertainty sits mostly on the discount-rate side.** Historical growth and the margin path are held fixed, and the random inputs have no correlation. Spread decomposition for a high-growth name: beta alone **37%** of P50, terminal growth alone **31%**, NRR alone **21%**. Growth and margins, the dominant real-world uncertainties, contribute nothing directly. | Randomize near-term growth (σ from the company's own revenue-growth volatility, blended with base rates), fade length and the margin path, with a growth–margin correlation. Then check that intervals are calibrated (Part 2, §2.6). |
| M6 | **Exit-multiple cross-check uses 6× EV/Revenue for every company**, which is meaningless across different margin structures (a 6× revenue multiple means very different things for a 5%-margin retailer and a 40%-margin software company). | Use EV/FCF or EV/EBIT exit multiples, ideally a sector/peer median. |
| M7 | **Shares come from Alpha Vantage `SharesOutstanding`** (basic, timing unclear). No dilution or buyback modelling. | Use XBRL `WeightedAverageNumberOfDilutedSharesOutstanding` / `dei:EntityCommonStockSharesOutstanding`; model net share-count change from history. |
| M8 | **No validation against outcomes.** Nothing tests whether the model's forecasts or intervals are any good. | Build the evaluation harness (Part 2, Phase 2) *before* adding sentiment, so improvements are measured rather than asserted. |

### 1.3 Security & dependencies

| # | Sev. | Finding | Fix |
|---|---|---|---|
| S1 | Critical | `next@16.2.10` has open advisories: **1 critical, 4 high, 1 moderate** in production deps (incl. RCE in the image optimizer and SSRF in server actions). The app uses none of `next/image`, server actions or middleware, so practical exposure is limited, but the fix is a non-breaking bump. | `npm audit fix` → `next@16.5.0`. Add `npm audit --omit=dev` and `pip-audit` to CI. |
| S2 | High | **API keys are written to server logs** whenever a vendor call fails: `requests` exceptions include the full URL with `apikey=` / `api_key=`, and the clients log `exc` verbatim. Confirmed for Alpha Vantage and FRED. (`api_clients.py:249, 303, 370`) | Log a sanitized message (host + status only) or add a logging filter that redacts key parameters. |
| S3 | Medium | `ValuationRequest` accepts per-request `alpha_vantage_key` / `fred_api_key`, but the cache key is `ticker:cik`, so a request with a bad key can poison the cache for everyone for 5 minutes. Demo fallbacks are cached too. | Remove the per-request key overrides (the backend `.env` is the intended path), and never cache fallback results. |
| S4 | Low | `HTTPException(detail=f"Failed to fetch external data: {exc}")` would echo exception text (potentially including URLs) to clients. (`main.py:404`) | Return a generic message; log details server-side (redacted). |
| S5 | Low | No request-cost limit: `n_trials` up to 20,000 plus a 60-step reverse-DCF bisection and a 25-cell grid per call. Fine locally; a problem if ever deployed. | Rate-limit, or cap work when exposed beyond localhost. |

### 1.4 Backend engineering

- **`TickerCIKClient` ignores `SEC_USER_AGENT`**: it hardcodes `"Lumina-Engine contact@example.com"` (`main.py:80`). SEC may throttle placeholder agents.
- **Two copies of the projection/DCF math** (a pandas loop engine and a NumPy vectorized engine), kept in sync by a test. Keep one vectorized implementation and treat the scalar case as `n_trials = 1`.
- **Latency is ~190 ms per request**, not "~18 ms": the reverse-DCF bisection and the sensitivity grid re-run the pandas loop engine dozens of times. Still usable, but the README claim is wrong, and vectorizing those paths would restore real-time feel.
- **Vendor calls are sequential and synchronous** inside the request. Move them out of the request path entirely (Part 2, data platform). That also fixes the Alpha Vantage quota problem: 2 calls per ticker against a ~25/day free tier means about 12 tickers per day, and a debounced ticker box that resolves "M" or "MS" on the way to "MSFT" burns quota.
- **The cache is an unbounded module-level dict** with no stampede protection.
- **`main.py` is about 600 lines** mixing schemas, orchestration and endpoints. Split into `schemas`, `services`, `api`.
- **Python dependencies are unpinned** (`>=`), and test-only packages (`pytest`, `httpx`, `httpx2`) are mixed into runtime requirements. Add a lockfile plus `requirements-dev.txt`. (`httpx2` is the legitimate Pydantic-maintained fork; raise the floor from `>=0.1` to `>=2.0`.)

### 1.5 Frontend

- **Backend error details are discarded**: every failure shows "Failed to reach the valuation API", including a 404 for an unknown ticker (`app/page.tsx:84`). Surface `ApiError.message`.
- **Preview baseline mismatch**: the preview rescales `confirmed` relative to `debouncedAssumptions`, but with `keepPreviousData`, `confirmed` may still be the *previous* response. Once dragging stops, the stale value is shown *without* the "estimate" marker until the new response lands (`app/page.tsx:70`). Return the assumptions with the response (or key the preview on them).
- **Preview elasticities don't match the model**: a fixed 65% terminal-value share and a fixed −2.2 churn elasticity, while the backend's churn effect is tiny for mature companies and inverted for shrinking ones (C5). Return real sensitivities from the backend instead (cheap with a vectorized engine).
- Small items: `useLocalStorageState` is unused (docs say it backs persisted state); `multipleGapAccent` has two identical branches (`MetricsGrid.tsx:72`); "5,000 trials" and "5-year DCF value" are hardcoded labels even though trials and horizon vary; the heatmap highlights the *raw* slider value rather than the confirmed one.
- **No frontend tests.** Add Vitest for `lib/preview.ts` and the formatting helpers, and one Playwright smoke test against a mocked backend.

### 1.6 Docs, tests & CI accuracy

- Several docs claims don't match the code: cohort-decay modelling (C9); margin slider behaviour (C4); "closed-form geometric series" Monte Carlo (it's a month-by-month loop); "~18 ms per recalculation"; `docs/architecture.md` says results are cached by ticker *and assumptions* (only external data is cached, by ticker + CIK); `docs/api.md` shows lowercase `p10` (backend emits `P10`); the `main.py` title and module docstrings still say "SaaS MRR Valuation Modeler".
- CI runs only on pushes/PRs to `main`, on Python 3.11 only, with no linting/type-checking for Python (`ruff`, `mypy`) and no dependency audit.
- Tests to add for every finding above, plus **golden-file tests**: store real `companyfacts` JSON for 5–10 tickers as fixtures and assert parsed revenue, FCF, cash and debt against the 10-K figures.
- README "Author" section still has placeholder links.

---

## Part 2 — Roadmap: a sentiment-aware prediction model

### 2.1 Design principle: where sentiment belongs

Intrinsic value is about cash flows. Sentiment is about what other investors believe, and how that moves prices. Those are related but different things, so sentiment should enter the system **only through channels where the economics justify it**, and every channel's effect should be visible and switchable:

| Channel | Sentiment type | What it changes | Why it's legitimate |
|---|---|---|---|
| **A. Discount rate** | Market-wide (credit spreads, volatility, consumer/investor sentiment) | Equity risk premium → WACC | Risk appetite *is* the required return. Fear widens spreads and raises the return investors demand. |
| **B. Growth prior** | Company-level information (analyst revisions, filing/earnings-release tone, news tone, insider buying) | Near-term revenue growth (and optionally the margin path), shrunk toward fundamentals | These signals carry information about next year's fundamentals before it appears in a 10-K. Whether they do *for this model* is tested directly (§2.6). |
| **C. Uncertainty** | Disagreement (dispersion of news tone, short interest, estimate dispersion) | Width of the Monte Carlo distribution | More disagreement means a wider range of plausible outcomes, not a different centre. |
| **D. Prediction layer** (separate output) | All of the above + valuation gap + price momentum | Probability of outperforming over 3/6/12 months | Sentiment's documented predictive power is mostly about *price paths*, and it often reverses (Tetlock, 2007). That belongs in a separate, calibrated return signal, not inside "fair value". |

What we deliberately **won't** do: add a sentiment multiplier to the headline value. It would make the number unauditable, double-count information already in the price, and bake transient noise into "intrinsic" value.

### 2.2 Target architecture

```mermaid
flowchart LR
    subgraph Jobs["Scheduled ingestion jobs"]
        SEC["SEC EDGAR: companyfacts, Form 4, 8-K/10-K text"]
        FRED["FRED: rates, credit spreads, VIX, sentiment"]
        FINRA["FINRA: short interest"]
        NEWS["News feed"]
        PX["Daily prices"]
    end
    Jobs --> Store[("Point-in-time store: SQLite/DuckDB")]
    Store --> NLP["NLP scoring: Loughran-McDonald + FinBERT"]
    NLP --> Store
    Store --> Feat["Feature builder: as-of date aware"]
    Feat --> Val["Valuation engine: fundamentals + channels A/B/C"]
    Feat --> Pred["Prediction model: channel D"]
    Val --> API["FastAPI"]
    Pred --> API
    Store --> Eval["Backtest & calibration harness"]
    Eval -.->|"gates which channels are applied"| Val
    API --> UI["Dashboard: valuation + sentiment panel + model card"]
```

Key changes from today:

- **Vendors are called by scheduled jobs, never in the request path.** Requests read only from the store, which fixes latency, Alpha Vantage quota exhaustion and cache poisoning in one move.
- **Every record is stamped with the date it became public** (EDGAR `filed`, news `time_published`, FINRA publication date — not settlement date). Without this, any backtest leaks the future and will overstate how well sentiment works.
- **One provider interface** (rate limiting, retry with backoff, key redaction, typed result with `source`, `as_of`, `is_demo`, `reason`), so adding a source is a single file.

Proposed backend layout:

```
backend/lumina/
  providers/   sec.py  fred.py  finra.py  news.py  prices.py  alphavantage.py
  store/       schema.py  repository.py
  jobs/        ingest.py  schedule.py
  nlp/         lm_dictionary.py  finbert.py
  model/       fundamentals.py  valuation.py  monte_carlo.py  sentiment.py  prediction.py
  eval/        backtest.py  calibration.py  reports.py
  api/         schemas.py  routes.py
```

### 2.3 Signals and data sources

Free-tier limits change often, and third-party descriptions of them conflict. Every keyed source below should get a one-call test with a free key before we build on it.

| Signal | Captures | Source | Cost / key | Notes |
|---|---|---|---|---|
| High-yield credit spread (`BAMLH0A0HYM2`), BAA−10Y (`BAA10Y`), VIX (`VIXCLS`), UMich consumer sentiment (`UMCSENT`) | Market-wide risk appetite (channel A) | FRED | **Existing FRED key** | Zero new dependencies. Start here. |
| Insider open-market buys/sells | Management's private view (B, D) | SEC EDGAR Form 4 | Free, no key | Weight open-market purchases (code `P`); separate routine from opportunistic trades (Cohen, Malloy & Pomorski, 2012). |
| Filing tone and *change* in 10-K/10-Q text (MD&A, risk factors) | Management outlook; quiet disclosure changes (B, D) | SEC EDGAR | Free | Loughran–McDonald finance dictionary (general dictionaries misclassify finance text — Loughran & McDonald, 2011) + year-over-year similarity ("Lazy Prices", Cohen, Malloy & Nguyen, 2020). |
| Earnings-release tone (8-K Item 2.02, Ex. 99.1) | Quarterly news before the 10-Q (B, D) | SEC EDGAR | Free | FinBERT scoring, run locally on CPU. |
| Short interest, days-to-cover | Informed pessimism; disagreement (C, D) | FINRA | Free | Twice-monthly with a publication lag; stamp by *publication* date. |
| News headline sentiment | Media tone (B, C, D) | Alpha Vantage `NEWS_SENTIMENT` (existing key, shares the small daily quota) or a news feed + local FinBERT | Free tier limited; verify | Tetlock (2007): pessimism predicts short-term pressure, then reversal, which is why it belongs mainly in channel D. |
| Analyst consensus and revisions | Expected growth; revision momentum (B, D) | Finnhub / FMP / similar | Usually a paid tier for history | Probably the most valuable paid add-on, but decide only after Phase 2 shows the gap. |
| Price momentum, realized volatility | Trend; risk (C, D) | Daily price history | Decision needed (§3) | Required for the prediction layer, not for channels A–C. |
| Options implied volatility / skew | Forward-looking uncertainty (C) | Paid vendors only, for reliable data | Defer | Nice to have. |
| Social media (Reddit / StockTwits) | Retail attention | — | Defer | Noisy, API/ToS constraints. Revisit only if the free signals are working. |

### 2.4 How each channel works

**A. Market regime → ERP.** Replace the fixed 5.5% with
`ERP_t = ERP_base + λ · (HY_OAS_t − median_10y(HY_OAS))`, clipped to a stated band.
λ is fitted against Damodaran's published monthly implied-ERP history (freely available), so the mapping is anchored to an external benchmark, not tuned to make valuations look right. The UI shows "ERP 5.5% → 6.1% (credit spreads +140 bp above median)".

**B. Company sentiment → near-term growth prior.** Today's growth anchor (historical CAGR) becomes one input to a shrinkage blend:

```
g0 = w_h · g_history(recency-weighted)  +  w_c · g_consensus  +  w_s · κ · S_company
```

`S_company` is the composite company-sentiment z-score. κ converts one standard deviation of sentiment into growth points. The weights `w` and κ are **fitted by regressing realized next-year revenue growth on these inputs, point-in-time.** This test needs only EDGAR data (realized revenue) plus the sentiment history, no prices, so channel B can be validated on free data alone. If consensus isn't available, `w_c = 0`. The tilt is capped, and shown as "+2.1 pts growth from sentiment".

**C. Disagreement → Monte Carlo width.**
`σ_growth = σ_base(company growth volatility, size bucket) · (1 + γ · D_company)`, where `D` is a disagreement index (tone dispersion, short interest, estimate dispersion). γ is fitted so that the P10–P90 band actually contains about 80% of realized outcomes (§2.6).

**D. Prediction layer.**
- *Target:* probability of outperforming the market (and sector) over 3, 6 and 12 months.
- *Features:* DCF margin of safety, the expectations gap (market-implied growth from the fixed reverse DCF in C6, minus history/consensus), sentiment components and their *changes*, 12-1 month momentum, short interest, insider activity, revisions.
- *Model:* regularized logistic regression first (interpretable; coefficients shown in the UI). Move to gradient boosting (e.g. LightGBM) only if it wins out-of-sample.
- *Output:* a calibrated probability, the top contributing features, and a model card stating the training window, universe, out-of-sample performance and known limits.
- *Expectation setting:* cross-sectional predictive power for these kinds of signals is typically modest. The goal is a calibrated, honest tilt, not a crystal ball. The UI should say so.

The request gains a `sentiment_mode: "off" | "inform" | "apply"` field. In `inform` mode the signals are shown but don't move the valuation. In `apply` mode, channels that have passed the backtest gate change the inputs. The UI shows a "fundamentals-only vs. with sentiment" value bridge, attributing each dollar to channel A, B or C.

### 2.5 API and UI additions

- `ValuationResponse.sentiment`: `{ composite, components: [{name, value, z, as_of, source}], channels: {erp_adjustment, growth_tilt, dispersion_multiplier}, mode }`
- `ValuationResponse.prediction`: `{ horizon, prob_outperform, calibration_note, top_drivers }`
- `GET /api/sentiment/{ticker}` (history for charting) and `GET /api/model-card`.
- UI: a **Sentiment panel** (composite score, component bars, freshness badges), a **value bridge** (fundamentals → +A → +B → +C), a **sentiment-vs-price timeline**, and a **model card** page.

### 2.6 How we'll know it works

No channel moves the headline valuation unless it beats the baseline out-of-sample. Each one gets a specific test:

| Component | Test | Metric | Baseline |
|---|---|---|---|
| Fixed fundamentals (Phase 0) | Golden-file parsing tests | Exact match to 10-K figures | — |
| Growth prior (B) | Walk-forward forecast of next-FY revenue growth | MAE / RMSE | Today's model ([baseline](evaluation-baseline.md)) and a base-rate-shrunk anchor |
| MC width (C) | Coverage of realized revenue (and later price) by P10–P90 | Coverage ≈ 80%; interval score | Today's Monte Carlo (64% coverage at 1 year, [baseline](evaluation-baseline.md)) |
| ERP mapping (A) | Fit to Damodaran's implied-ERP series | Tracking error | Constant 5.5% |
| Prediction (D) | Monthly walk-forward with purge/embargo | Rank IC, top-minus-bottom spread, Brier score, reliability curve | Momentum-only and value-only models |
| Every sentiment family | Ablation: add/remove each family | Change in the metrics above | — |

Survivorship bias: the universe should be fixed by date if possible; at minimum, disclose it in the model card.

---

## Part 3 — Phased plan

Sizes are relative (S ≈ days, M ≈ 1–2 weeks, L ≈ several weeks for one developer).

| Phase | Scope | Size | Exit criteria |
|---|---|---|---|
| **0. Make the base model right** | S1 (Next.js), S2 (log redaction), S3; C1–C10; M1 (real FCF), C3 (EV→equity bridge), M7 (diluted shares); docs corrected to match code | M | A regression test per finding; golden-file tests on 5–10 real tickers; README/docs claims verified |
| **1. Data platform** | Provider interface, point-in-time store, scheduled ingestion, request path reads only from the store | M | Nightly job populates the universe; no vendor calls during requests; p50 latency < 50 ms |
| **2. Evaluation harness** | Point-in-time backtest of revenue-growth forecasts using EDGAR only; Monte Carlo coverage test; baseline report for the *current* model | M | Baseline numbers published in `docs/`; every later change is measured against them |
| **3. Sentiment ingestion (free sources first)** | FRED regime series (**done**); Form 4 (**done**); SEC public float (**done**, added); FINRA short interest (**done**); Damodaran implied ERP (**done**, added); filing tone (Loughran–McDonald + FinBERT; set aside, license and cost); news via GDELT (job **done**; download blocked by its rate limit from the build environment) | L | Signals stored point-in-time with coverage stats per ticker |
| **4. Channels A–C + UI** | ERP from the market's implied premium (**done**), growth prior (from a base rate and the market multiple; **done**), disagreement-scaled Monte Carlo (tested, not used); a base rate in place of the generic 15% margin (**done**, by size and margin); sentiment panel (**done**); value bridge; `sentiment_mode` (**done**) | M | Each channel either shows an out-of-sample improvement (→ `apply`) or stays `inform`-only, documented either way |
| **5. Prediction layer (D)** (tested on an SEC-based return; no skill, not shipped) | Price history source; feature store; logistic baseline → gradient boosting if justified; calibration; model card | L | Walk-forward report, reliability plot, model card in the UI |
| **6. Hardening (rolling)** | Split `main.py` (**done**); one vectorized engine (**done**); `ruff` + `mypy` (**done**); CI on all branches (**done**); `pip-audit` / `npm audit` (**done**); Vitest + Playwright (**done**); pinned lockfiles (**done**) | M | CI enforces all of the above |

Phase 0 comes first because every sentiment channel is measured *relative to* the fundamentals. With C1–C3 in place, any measured sentiment effect would mostly be fitting errors in the parser and the equity bridge.

---

## Part 4 — Decisions needed

1. **Data budget.** Free-only to start, or one paid vendor? *Recommendation:* free sources through Phase 4. Free sources do two things poorly: analyst consensus/revision history, and clean long price history. Phase 2 will show whether either is worth paying for.
2. **Should sentiment ever move the headline value?** *Recommendation:* default `inform`; a channel switches to `apply` only after passing its backtest gate, and the user can always toggle it.
3. **Universe** for training and cross-sectional normalization. *Recommendation:* a fixed list of ~300 US non-financial operating companies (matching the model's stated scope), set before any backtest is run.
4. **Price history source** (needed for Phase 5 only): a paid vendor vs. a free CSV source. Avoid unofficial scraping libraries for anything that must be reproducible.

---

## References

- Chan, L., Karceski, J., & Lakonishok, J. (2003). The Level and Persistence of Growth Rates. *Journal of Finance*.
- Cohen, L., Malloy, C., & Nguyen, Q. (2020). Lazy Prices. *Journal of Finance*.
- Cohen, L., Malloy, C., & Pomorski, L. (2012). Decoding Inside Information. *Journal of Finance*.
- Loughran, T., & McDonald, B. (2011). When Is a Liability Not a Liability? Textual Analysis, Dictionaries, and 10-Ks. *Journal of Finance*.
- Tetlock, P. (2007). Giving Content to Investor Sentiment: The Role of Media in the Stock Market. *Journal of Finance*.
- Araci, D. (2019). FinBERT: Financial Sentiment Analysis with Pre-trained Language Models. arXiv:1908.10063.
- Damodaran, A. Implied equity risk premium history (updated monthly), pages.stern.nyu.edu/~adamodar.
- FINRA, Equity Short Interest data catalog: finra.org/finra-data/browse-catalog/equity-short-interest.
- Alpha Vantage API documentation (`NEWS_SENTIMENT`): alphavantage.co/documentation.
