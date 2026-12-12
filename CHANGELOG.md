# Changelog

All notable changes to Lumina Engine are documented here. Pre-1.0 development (below) is grouped by milestone rather than tagged releases, since this repository is being published from a working local project rather than a tagged git history. Going forward, use [Semantic Versioning](https://semver.org/) with real git tags for new changes.

## [Unreleased]

### Custom domain: lumina.adityapanda.dev

The live site moves from `panda-aditya.github.io/lumina-engine/` to <https://lumina.adityapanda.dev/>. The workflow already takes the base path from `actions/configure-pages`, so the site is built for the domain's root without a code change. The README links the new address, and [deployment.md](docs/deployment.md) gives the DNS record, the Pages setting and the order to do them in. The old address redirects to the new one.

### News tone: dropped

Run from an ordinary connection, the download managed 15 companies in 80 minutes. GDELT answered a year of Apple's news in 20 seconds but refused the full range since 2017 (HTTP 429), and each refusal was retried eight times with growing waits. The download now splits a refused range in half instead, down to about four months, and joins the halves, keeping the whole day where two meet (`jobs.sentiment_data.tone_over`); only a range that short is retried (tests: a refused range is split, not retried, with each day once; a short refused range is retried, then given up). Even so, GDELT refused every much-reported company (Apple, Johnson & Johnson, Visa, Exxon Mobil and others) at four months, so the news-tone test was dropped: news tone is not used, and the docs say so ([sentiment.md](docs/sentiment.md)). The job and the test stay in the code.

### The site's look: one site with adityapanda.dev

The engine now looks like the write-up that leads to it, and links back to it.

- **Design tokens** (`app/globals.css`): adityapanda.dev's look. Near-black `#0b0c0b`, bone `#ece7dc`, hairline panels instead of cards, Instrument Sans with Geist Mono for labels and figures, nothing under 12px. One accent, `#ff5a24`, kept for a heading's full stop, the section numbers, the value-vs-price chip, the median and the price, and the central sensitivity cell. No green and red; the light theme and its toggle are gone (`ThemeProvider`, `ThemeToggle` removed).
- **Tab icon**: adityapanda.dev's mark (`app/icon.svg`, `apple-icon.png`, `favicon.ico`, copied from that site) instead of the framework's default.
- **Header** (`SiteHeader`): the site's mark and "Aditya Panda" link home; "/ Lumina", section pills, "← Write-up" (the project page) and "GitHub ↗".
- **Headline** (`Hero`): a sentence, "Apple is worth $139.", with the reverse DCF as the lede ("At $349.46, the price implies revenue growth of about 15.1% a year for 10 years. The model … assumes 3.4%."), chips for value vs price, the P10–P90 range, WACC and beta, trials and the data source, and the company picker (moved here from the assumptions panel). Company names are shortened from their SEC form (`lib/format.displayName`: "COSTCO WHOLESALE CORP /NEW" → "Costco Wholesale").
- **Distribution field** (`DistributionField`): a full-width field of pins in the site's "density" shape, the median and the price in the accent. The response carries percentiles, not trials, so the shape is a split normal fitted to P10, P50 and P90, and the caption says so.
- **One long page**: the assumptions in a sticky aside, the analysis in numbered sections: 01 Value (the figures as the site's stats row, plus the cross-checks), 02 What the price implies, 03 Market signals, 04 Revenue, 05 From revenue to value, 06 Distribution, 07 Sensitivity; then "Next company" and the disclaimer, with links to the write-up and the code.
- **3D charts, in the field's style** (`components/PinChart.tsx`, `lib/pins/`). The distribution, the revenue bars, the percentile bands and the sensitivity grid are drawn as fields of physical pins with three.js, as adityapanda.dev's field is: dark metal pins rising to grey, the accent for the median, the price and today, a key light with soft shadows. The cursor is a light: pins under it glow and lift, moving sends ripples, a click sends a shockwave. Hovering reads the value under the cursor (for example "$177 · 76% of trials at or below", "2026 · revenue $478.83B · FCF $122.27B (25.5%) · reported"); dragging turns the view and a double click turns it back. When a slider moves, the pins rise and fall to the new numbers instead of the chart being redrawn.
  - Distribution: a ridge whose height is the fitted density, with steps where the real P10–P90 and P25–P75 fall. Revenue: one block per year, reported bone and projected grey, a line of accent pins at today. Distribution bands: the P10–P90 and P25–P75 bands as terraces. Sensitivity: one block per WACC and terminal-growth pair, its height the value, with the price as a glass plane the blocks would have to reach (left out when the price is far above every block).
  - Each chart draws only while on screen and while something moves, and the camera fits the chart by projecting its corners, so a value at the edge of the axis (Snowflake's $0 median) stays in view. three.js (0.160.0, the version adityapanda.dev uses) loads on demand, after the text.
  - Without WebGL, or if the graphics context is lost, the flat charts (the SVG field and the Recharts bars) show instead; they are also the first paint. The canvases are hidden from screen readers, which get the numbers as text: the figure's summary, a revenue table, the percentile list and the sensitivity table.
- **Sensitivity colours that show the differences** (`lib/pins/shapes.ts` `cellColour`). Lightness follows the value across the grid's own range, dark for its lowest cell and light for its highest, so neighbouring cells differ however far they all are from the price; the hue says which side of the price a cell is on, steel blue below and ember orange at or above. Figures are black or white, whichever reads better (4.5:1 or more on every step), with a legend for both ramps. The central case keeps its accent outline.
- Tests: `components/DistributionField.test.ts` (the median column is the peak, the price is marked, a distribution at zero still has its peak), `lib/pins/shapes.test.ts` (the fitted distribution puts 10%, 50% and 90% of trials at P10, the median and P90; each shape's peak, accent pins and readings; the sensitivity colours grow lighter with value on both sides of the price, keep readable figures and stand off the page; the price plane only when within reach) and headline formatting in `lib/format.test.ts`; the browser smoke test checks the new headline and the field, 3D or flat.

### Values that make sense against the market: growth spending, adjusted beta, a 10-year reverse DCF ([calibration](docs/calibration.md))

On the live site every company but Nike showed a large discount to its price. Four changes, checked against market values:

- **The terminal value releases growth spending** (`valuation_engine.terminal_release`). Today's FCF margin is net of what the company spends to grow, and holding it forever charged a fast grower's investment to a future in which it grows at 2.5%. The reinvestment is after-tax operating margin (operating income × 79%) minus FCF margin, both revenue-weighted over three years; it funded the revenue growth of those years. The terminal margin adds back reinvestment × (1 − terminal growth ÷ that growth), clipped to [0, reinvestment]: the value-driver formula, NOPAT × (1 − g ÷ return on new capital), with the return on new capital implied by the company's record. Nothing is added for a company without operating profit, revenue growth or reinvestment, and the explicit forecast years are unchanged. New `pipeline` fields: `terminal_fcf_margin`, `reinvestment`, `reinvestment_growth`; the Valuation Pipeline's terminal step shows them.
- **Market calibration check** (`python -m evaluation.calibration`, `evaluation/results/calibration.json`). The app's default valuation of the 300 evaluation companies six months after each fiscal year from 2018, against their public float that day, at that day's 10-year yield and Damodaran premium (1,500 company-years, 268 companies):
  - without the release, the median ratio was 1.09 and total model value 0.94 times total market value, but the more a company spent on growth the lower its ratio: 1.36 with no reinvestment, 0.88 at 2–5% of revenue, 0.50 at 5–10%, 0 above 10%;
  - with it, the median is 1.31 and the total 1.02; the groups are 1.36, 1.44, 1.36, 1.19 and 0.60, and the share valued below half the market falls from 28.5% to 21.3%;
  - by year the ratio follows interest rates: 2.75 for fiscal 2019 (valued mid-2020, 10-year yield 0.7%), 1.0–1.15 for 2022–2024. Terminal growth stays at 2.5%.
- **Adjusted beta.** The discount rate uses 0.67 × the measured beta + 0.33 (Blume's adjustment; measured betas drift toward 1), then the [0.3, 3.0] bounds. `wacc.reported_beta` stays the measured value and the WACC card shows both (`β 1.13 (measured 1.20)`). The clipping note now reads "The adjusted beta … (measured …) is outside …".
- **Never below zero.** When the projected cash flows, net of debt, are worth less than nothing, `base_case_value_per_share` is 0 (and so is every fan-chart percentile and grid cell below zero), `pipeline.equity_value` stays negative, and a data note gives the amount and points to the reverse DCF. The slider preview moves from the value before the floor.
- **The reverse DCF runs over at least 10 years** (`market_expectations.window_years`), so a price assuming long growth isn't read as growth that must all happen in five. New fields `implied_revenue_growth` and `model_revenue_growth`: the average revenue growth a year over the window on the price's path and on the model's. The headline adds one line, "The price implies revenue growth of about X% a year for 10 years; the model assumes Y%", and the What the Market Is Pricing In panel compares the two, with the company's recent growth as the reference for whether that pace has been achieved.
- **The site's build values a kept snapshot again.** A ticker whose price can't be had on a build day keeps the published price, its date and measured beta, and is valued with today's filings and model (`scripts/build_snapshots.published_market`), so a model change reaches every company on the next build.
- **Values** on the test suite's recorded filings with synthetic prices (`tests/test_api.py`): Apple 111.30 → 119.85 (golden test; 114.84 from the release, the rest from the adjusted beta: 1.2 → 1.134; inform mode 106.77 → 114.94); at $230 the price implies 11.9% revenue growth a year for 10 years against the model's 3.4%. Microsoft 175.40 → 238.52, NVIDIA 69.74 → 85.18, Datadog 23.25 → 23.55, Walmart 26.49 → 33.93. On the live site's December 2026 prices, value ÷ price: Apple 0.40, Microsoft 0.53, NVIDIA 0.66, Amazon 0.14, Alphabet 0.41, Costco 0.34, Datadog 0.13, Snowflake 0 (free cash flow after stock-based pay is negative), Uber 0.75, Nike 1.05.
- `test_terminal_growth_too_close_to_wacc_is_422` uses a measured beta of −0.1 (adjusted 0.26, bounded at 0.3), and the reverse-DCF round trip passes `projection_years` = `window_years`.
- Backend tests: 278 → 291 (the release against the value-driver formula, reinvestment measurement, adjusted beta, the floor at zero, calibration helpers, revaluing a kept snapshot). Frontend unit tests: 13 → 14 (the preview across the floor).

### Public floats filed with a scaling mistake ([results](docs/sentiment.md#a-the-market-multiple))

- **A misfiled public float no longer becomes a 55x multiple.** Many filers tag `dei:EntityPublicFloat` a thousand or a million times too large, some for years: Mister Car Wash, Novanta, Gentherm, First American, TKO and Fresenius among them. The clip turned each into a 55x multiple, the richest the model allows, which raised default growth. A float above $10 trillion, or above 300 times the largest annual revenue in the company's history, now counts as missing in the market multiple. That holds in the app (`valuation_service.model_defaults`), in the base-rate fit (`jobs/base_rates.py`, checked against the history up to each origin, as the app would have seen it), in the backtests and in the signal tests. Believable floats are clipped as before.
- **Checked against the largest revenue, not the year's.** Each float was checked against its implied share price and the company's floats in nearby years. In the reference class (US, at least $100M of revenue) the rule sets aside 241 floats, all mistakes. Below $100M of revenue a real float can be more than 300 times revenue (early-stage biotechs; 1,568 across all filers), and no revenue rule can tell it from a mistake. Comparing with the largest revenue rather than the year's keeps 159 more, at companies whose revenue fell; in the reference class it lets 3 mistakes through, which stay clipped.
- **Data note and API.** When a filed float is set aside, `data_warnings` says so, with the float, its date and how many times revenue it is; for a company with under $100M of revenue it says the float may be real. New field `market_signals.float_ignored`; the Market Signals panel says the float isn't used.
- **Refit and re-validated.** In `base_rates.json` only the market growth lines change: +1.6 to +2.1 points per log unit of multiple below $10B of revenue (was +1.5 to +1.9), +0.9 above (unchanged).
  - Rolling-origin test: 14.17 → 13.98 points, better in 8 of 8 years. 87.0% of company-years have a usable float (was 87.6%).
  - Backtest, with the market multiple against base rate alone, 1 / 5 years: main universe 13.22 vs 13.42 and 5.86 vs 6.04; holdout 12.48 vs 12.61 and 5.55 vs 5.67. The multiple still helps at every horizon in both universes, and applies at 93% of origins (was 94%).
  - The margin, insider, regime, short-interest and growth-range tests were rerun with the same conclusions, with one exception. Insider activity now narrowly meets the rolling-origin bar for the growth range: 5 of 8 years and 0.3% lower loss, where the fifth year was a tie before. It hasn't been through the backtest and isn't used.
  - `python -m evaluation.signals` now also runs the market-multiple tests (growth and 5-year margin) and writes them to `signals.json` (`market_multiple`).
- **Values** on the test suite's recorded filings with synthetic prices: Datadog's default growth 14.34% → 14.57%, value 23.15 → 23.25 (26.54 → 26.68 at the market's premium); NVIDIA 69.75 → 69.74 (93.14 → 93.13). Apple, Microsoft and Walmart are unchanged, as is the golden test.
- `FLOAT_CEILING`, `MAX_FLOAT_TO_REVENUE` and `MIN_REVENUE` live in `base_rates.py`, with `believable_float`, shared by the app, the fit and the news-company list.
- Backend tests: 270 → 278.

### The rest of the roadmap: equity risk premium, more signals tested, Phase 5, hardening ([results](docs/sentiment.md))

- **The discount rate uses the market's equity risk premium (channel A).** Aswath Damodaran publishes the S&P 500's implied premium at the start of each month (free, no key; `providers/damodaran.py`). The ingestion stores it, and a valuation moves it to today by the changes in credit spread, 10-year yield and VIX since it was published (`erp.py`). Tested on 179 months from 2012, predicting each month's published premium from what was known before: error 0.161 points, against 0.209 for last month's value, 0.543 for the roadmap's spread mapping and 0.672 for the fixed 5.5%; better than last month's value in all 15 years. `python -m evaluation.erp` refits the committed `erp_nowcast.json`.
- **Values rise** while the market's premium is low (3.97% on 1 December 2026, nowcast 3.94%). At 3.97%, on the test suite's recorded filings with synthetic prices:
  - Apple: WACC 10.65% → 8.86%, value 111.30 → 141.07;
  - Microsoft: 175.40 → 219.76;
  - NVIDIA: 69.75 → 93.14;
  - Datadog: 23.15 → 26.54;
  - Walmart: 26.49 → 33.55.
  `inform` mode keeps 5.5% (the golden test's numbers are unchanged: it runs without a stored premium).
- **API:** `market_signals.equity_risk_premium` (published, nowcast, constant, applied) and `sensitivities.equity_risk_premium`. The Market Signals panel shows the premium in use beside the alternative; the static site previews switching modes from the sensitivity.
- **Tested and not used** (`evaluation/signals.py`, `evaluation/returns.py`; results committed in `evaluation/results/`):
  - FINRA short interest for growth: 13.925 → 13.938 points (better in 1 of 7 years);
  - disagreement measures for the Monte Carlo growth range (channel C): extreme multiples, insider activity, short interest; none better in most years;
  - **Phase 5**, the probability of beating the median stock over 12 months. With no free daily prices, the return is measured from SEC data: the change in public float per share between June 30s (13,253 company-years, 2011–2024; it matches known price moves closely). A walk-forward logistic model on value, last year's return, growth, margin, size, insider trades and short interest had no skill: mean IC 0.000, Brier 0.2506 against 0.25 for a coin flip. Not shipped.
- **News tone** (GDELT): the download job and its test are ready, but GDELT's per-address rate limit refused nearly every request from the build environment. `python -m jobs.sentiment_data --only news` resumes from its last save.
- **New research data** (`python -m jobs.sentiment_data --only shares|short|news`): cover-page shares outstanding from SEC frames, FINRA's month-end short interest (December 2017 on), GDELT news tone.
- **Fixed: fiscal-year labels after an IPO.** Years before the first 10-K were labelled from the wrong anchor, so a company's pre-IPO years could shift by one. Labels now count back from the latest fiscal year as the company reports it (including years ending in January).
- **Engineering:**
  - `main.py` builds the app; the endpoints are in `api/` (`status.py`, `valuation.py`, shared state in `deps.py`);
  - hash-pinned lockfiles (`requirements.lock`, `requirements-dev.lock`, Python 3.11 on, every platform) generated by `scripts/lock.sh` with uv; CI and the Pages build install from them, and `pip-audit` checks the runtime lock;
  - new dependency: `openpyxl` (reads the ERP spreadsheet).
- **Fixed: the published site fell back to the demo company.** Alpha Vantage now answers "premium endpoint" to a free key's company-overview request, and the app asked for it before the price, so every ticker failed. The price (`GLOBAL_QUOTE`) is now asked first and the overview is optional: after one premium answer it isn't requested again, the share count comes from the latest filing and beta is 1.0, with a data note. Calls are spaced 1.5 s apart, and an answer about more than one call a second is retried once after 2 s. The site's build log says why each skipped ticker was skipped, and the workflow run shows a warning when only the demo company could be built.
- **Fixed: Nike's share count.** A filer with several share classes reports its cover-page share count per class, which companyfacts leaves out, so the last plain count can be years old (Nike's is from 2015). The parser took that count as a sign of a stock split and used it (855M shares instead of 1.48B). A cover-page count now replaces the diluted count only when it is newer. The market's share count from Alpha Vantage used to hide this.
- **Measured beta.** Beta was 1.0 for every company once Alpha Vantage's overview became paid-only. It is now measured: the slope of the company's monthly returns on the S&P 500's (SPY), over the last five years of adjusted monthly closes, from Alpha Vantage's monthly series (at least three years; the month in progress is left out). The same series gives the latest close, so a ticker still costs one call, plus one a day for SPY. Without three years of prices, or on a plan without the monthly series, beta is 1.0 with a data note, and the price comes from `GLOBAL_QUOTE` as before.
- **Fixed: a used-up daily limit read as a paid-only endpoint.** Alpha Vantage's daily-limit and burst messages also advertise its premium plans, and a second burst answer was taken as "premium endpoint". Limits are now recognised first, so running out of calls never switches off the monthly series (and with it the measured beta).
- **The site keeps what it has published.** When a build can't value a ticker (the day's 25 calls are spent, or a provider is down), it keeps the snapshot published for it last time instead of dropping the company; the run lists the kept tickers in a warning. A published snapshot is kept only if it still matches the current format.
- **News tone, ready to run anywhere.** The 600 companies are committed (`backend/evaluation/news_companies.json`), so `python -m jobs.sentiment_data --only news` needs no SEC frames. They are ranked on each company's believable public floats: many filers report a float a thousand or a million times too large, so floats above $10 trillion, or above 300 times the company's largest revenue, are left out (Apple, Microsoft and Amazon lead; before, a filer's mistake put Advanced Energy first).
- **Static site:**
  - company buttons for the snapshot tickers replace the ticker box, and the address carries the company (`?ticker=MSFT`), so a link opens on it (in the full app too);
  - the hero says the data is a snapshot from the site's build, not live, with the price date;
  - a footer saying it is for education and research, not investment advice, with the data sources and a link to the code (the README says the same and links the live site);
  - two metric cards per row on phones, a shorter distribution chart, a clean highlight on the sensitivity table's central cell, and regime percentiles as ordinals ("1st", "22nd", not "1th").
- Backend tests: 214 → 270. Frontend tests: 11 → 13.

### Phases 3 and 4: market sentiment ([results](docs/sentiment.md)), deployment ([guide](docs/deployment.md))

- **The market's valuation now informs default growth.** The market multiple is public float ÷ revenue, from the latest 10-K's cover page (`dei:EntityPublicFloat`, point-in-time). Added to the base rates, it lowered next-year growth error in every year from 2017 to 2024 across all US filers (14.18 → 14.00 points pooled). In the backtest it lowered growth error at every horizon, in the main universe (1 / 5 years: 13.42 → 13.24, 6.04 → 5.85) and in a fresh 150-company holdout (12.61 → 12.50, 5.67 → 5.56). `base_rates.json` carries a market growth line per size bucket.
- **Tested and not used:**
  - the multiple for 5-year margins (no better);
  - insider trades from SEC Form 4 datasets (0.03 points better, counter-intuitive sign);
  - credit spread, VIX and yield curve from FRED (worse).
  The regime readings are shown for context and change nothing.
- **API:**
  - request field `sentiment_mode`: `apply` (default), or `inform`, where the multiple is reported but not used;
  - response block `market_signals`: public float, float/revenue, growth with and without the multiple, regime readings;
  - `FinancialHistory` carries the public float.
- **UI:**
  - a Market Signals panel with an Apply / Inform toggle (switching needs no round trip);
  - the growth caption names the multiple when it applies.
- **Values change** where the market's valuation is far from typical. Recorded filings with synthetic prices:
  - Apple, 7.6x float/revenue: default growth 4.4% → 6.3%, value 106.77 → 111.30 (golden test updated);
  - Microsoft, 10.8x: 163.89 → 175.40;
  - NVIDIA, 18.5x: 61.87 → 69.75;
  - Datadog, 12.5x: 21.69 → 23.15;
  - Walmart, 0.5x: 26.77 → 26.49.
- **Free data, no keys:**
  - FRED now works without a key, via its public CSV;
  - `python -m jobs.sentiment_data` caches the public float, insider trades and regime series;
  - the daily ingestion also stores the regime series.
  - `backend/.env.example` leaves both keys blank: a copied placeholder would have been taken for a real key.
- **Visitors' own market-data key.** When the backend has no Alpha Vantage key, the control panel offers a field for the visitor's own free key. It stays in the browser tab's sessionStorage and is sent in an `X-Alpha-Vantage-Key` header. The backend uses it for that request only and never stores or logs it. (Keys in request bodies stay unsupported; see Phase 0.)
- **GitHub Pages deployment.** `.github/workflows/pages.yml` precomputes valuations with the backend (`scripts/build_snapshots.py`), builds the frontend as a static site and publishes it on every push to `main` and each weekday evening. The site needs the repository to be public, or a paid plan.
- **Evaluation:**
  - a holdout universe (`evaluation/universe_2018_holdout.csv`, 150 companies, seed 2027, none from the main universe; `python -m evaluation.universe --holdout`), with results in `evaluation/results/holdout/`;
  - each growth forecast is also scored without the market multiple (baseline `base_rate_only`).
- **Engineering:**
  - `mypy` (with the Pydantic plugin) in CI, clean on app code;
  - a Playwright smoke test of the static site in CI (`npm run smoke`);
  - `HttpProvider.get_bytes` for CSV and zip downloads.
- Backend tests: 199 → 214. Frontend tests: 9 → 11.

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
