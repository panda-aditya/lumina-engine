# Market sentiment: what was tested, what is used

Phases 3 to 5 of the [roadmap](audit-and-sentiment-roadmap.md) set out to make the model use what the market says, not only what filings say. A signal can change the valuation only if it improves forecasts out of sample; otherwise it is shown for context or left out. This report covers the free signals tested and the results.

**Outcome.**

| Signal | Source (free) | Result | Used how |
|---|---|---|---|
| A. Market multiple: public float / revenue | SEC 10-K cover page (`dei:EntityPublicFloat`) | Better growth forecasts in every year tested and in both backtest universes | Sets the default near-term growth (`sentiment_mode: "apply"`, the default) |
| A'. Market multiple for the 5-year margin | same | No better than base rates | Not used |
| B. Insider buying and selling | SEC Form 4 datasets | 0.03 points better; counter-intuitive sign | Not used, not shown |
| C. Market regime: credit spread, VIX, yield curve | FRED | Worse growth forecasts | Shown for context only |
| D. Equity risk premium: the market's implied premium, moved by credit spread, 10-year yield and VIX since it was published | Damodaran (NYU Stern), FRED | Error 0.16 points against 0.67 for the fixed 5.5%; beat the last published value in all 15 years | Sets the discount rate's premium (`apply`); shown beside 5.5% (`inform`) |
| E. Short interest: days to cover | FINRA | Worse growth forecasts (better in 1 of 7 years) | Not used |
| F. News tone | GDELT | Not tested, and dropped: GDELT refused the large companies' queries, from the build environment and from an ordinary connection | Not used |
| G. Disagreement and the growth range (channel C): extreme multiples, insider activity, short interest | SEC, FINRA | Only insider activity met the bar, by 0.3% and a fifth year won by 0.008 points | Not used; not yet through the app's backtest |
| Phase 5. Which stocks beat the median over 12 months | SEC public float and shares outstanding | No out-of-sample skill (Brier score no better than a coin flip) | Not shipped |

The result changes the defaults, not the user's control: in "inform" mode the market multiple and the market's premium are reported but change nothing, and a user-set growth rate always wins.

## The data

Every source is free and needs no key. `python -m jobs.sentiment_data` fetches and caches them (under `backend/data/`, not committed).

- **Public float.** Every 10-K reports the market value of the shares held by non-affiliates as of the end of the company's second fiscal quarter. It is in SEC's XBRL data (`dei:EntityPublicFloat`): one frame per calendar quarter across all filers (2009 onward), and in each company's `companyfacts`. It is public from the 10-K's filing date, so it is point-in-time by construction. Divided by the latest annual revenue it is a valuation multiple. It understates market value for companies with large insider or parent holdings. Many filers report it a thousand or a million times too large, some for years; such a float is treated as missing everywhere it is used (see [A](#a-the-market-multiple)).
- **Insider trades.** SEC's quarterly Form 3/4/5 datasets, 2009Q1–2026Q1 (69 files, about 14 MB each). Only open-market purchases (code P) and sales (code S) on original Form 4s are kept, summed per issuer and filing month (a Form 4 is public within two business days of the trade).
- **Market regime.** FRED daily series from its public CSV: `BAA10Y` (Baa corporate bond yield over the 10-year Treasury), `VIXCLS` (VIX) and `T10Y2Y` (10-year minus 2-year Treasury). The app now reads FRED this way too, so the risk-free rate no longer needs a FRED key.
- **Implied equity risk premium.** Aswath Damodaran publishes the S&P 500's implied premium at the start of each month, September 2008 on, in a spreadsheet on his NYU Stern site (`ERP (T12m)`, the headline figure). The app's ingestion reads it (`providers/damodaran.py`); no key.
- **Short interest.** FINRA's consolidated short interest API (no key): shares sold short and average daily volume per symbol, twice a month, from the December 2017 settlement. 107 month-end files. FINRA reports by ticker, and SEC maps only today's tickers to companies, so companies that have since been delisted or changed ticker are missed: 13,423 of the 32,437 company-years with a usable public float have a reading.
- **News tone.** The GDELT DOC API's daily average tone of English-language news matching a company's name, from January 2017. GDELT asks for one request every 5 seconds per address; from the shared build network nearly every request was refused (HTTP 429), so fewer than 10 companies downloaded in 20 minutes. `python -m jobs.sentiment_data --only news` saves every 5 companies, and when stopped, and resumes from its last save; from an ordinary connection, GDELT answers a year of a much-reported name (Apple, in 20 seconds) but refuses the whole range since 2017 with HTTP 429, so a range it refuses is split in half rather than retried, down to about four months, and the halves joined (`tone_over`). Even so, from an ordinary connection in December 2026 GDELT refused every much-reported name (Apple, Johnson & Johnson, Visa, Exxon Mobil, Home Depot, Bank of America, Coca-Cola, Merck, Disney, Costco) down to four-month ranges, about 5 minutes each, after 15 smaller companies had downloaded. A test on the largest companies without them would not say much, so news tone was dropped. The 600 are listed in `backend/evaluation/news_companies.json`, so the download needs no SEC frames. They are ranked on the median of each company's believable public floats since 2016. Floats filed with a scaling mistake are left out by the same rule as for the market multiple (a float above $10 trillion, or above 300 times the company's largest revenue). `--rebuild-news-list` recomputes it from the frames.
- **Shares outstanding.** Every 10-K and 10-Q cover page reports the shares outstanding (`dei:EntityCommonStockSharesOutstanding`), one SEC frame per calendar quarter. With the public float it gives a price return (Phase 5, below).

## How each signal was tested

The test set is the same reference class as the [base rates](base-rates.md): US SEC filers with at least $100M of revenue, 2009–2025 (37,273 company-years with next-year growth). It uses a **rolling origin**. For each year T from 2017 to 2024:

1. fit the model on outcomes known by the end of T;
2. forecast growth from fiscal year T to T+1;
3. score the median absolute error.

Each candidate adds one input to the base-rate growth line (a median regression per size bucket) and is compared with the same line without it, fitted on the same companies. A candidate passes if it lowers the pooled error and wins most years. It then has to hold up in the app's own backtest, on the main universe and on a fresh holdout.

### A. The market multiple

Input: log(public float / revenue), clipped to 0.05x–55x. The float is the one reported with the origin year's 10-K (dated within 400 days before the year end). A float above $10 trillion, or above 300 times the largest revenue in the company's history up to the origin, counts as missing: it is a scaling mistake in the filing (below). 87.0% of company-years have a usable float.

| Year T | Companies | Base rate alone | + market multiple |
|---|---:|---:|---:|
| 2017 | 2,231 | 12.10 | 12.03 |
| 2018 | 2,214 | 11.49 | 11.34 |
| 2019 | 2,224 | 17.66 | 17.51 |
| 2020 | 2,127 | 20.35 | 20.25 |
| 2021 | 2,282 | 16.99 | 16.85 |
| 2022 | 2,311 | 13.94 | 13.58 |
| 2023 | 2,269 | 10.82 | 10.59 |
| 2024 | 2,216 | 10.25 | 9.93 |
| **Pooled** | **17,874** | **14.17** | **13.98** |

Mean absolute error of next-year revenue growth, in percentage points.

The multiple wins all 8 years. Two richer forms were also tried: a kink at about 2.7x, and an interaction with recent growth. The kink scored about the same (13.97); the interaction scored 13.92, also winning 8 of 8. The linear form was kept because it is simpler and its gain is almost as large.

The fitted effect (as of FY2025) is +0.9 points of next-year growth for each 2.7-fold higher multiple (one natural-log unit) for companies above $10B of revenue, and +1.6 to +2.1 points for smaller ones. So a large company the market values at 7.6x revenue (Apple) gets 6.3% instead of 4.4%. Some of the persistence the base rate gave recent growth moves to the multiple: the market already prices which growth will last.

**For the 5-year FCF margin** (the target for companies that aren't FCF-positive), the multiple didn't help. Over origins 2017–2020 (6,246 company-years), the error was 7.27 with the multiple against 7.23 without it. For the companies that use this default (1,378 not FCF-positive), it was 11.75 against 11.58. Margins stay on base rates.

`python -m evaluation.signals` reruns both tests and writes them to `backend/evaluation/results/signals.json` (`market_multiple`).

**Floats filed with a scaling mistake.** Many filers tag the float with the wrong scale (a value in thousands or millions read as dollars), some for years: Mister Car Wash, Novanta, Gentherm, First American, TKO and Fresenius among them. The clip turned each of these into a 55x multiple, the richest the model allows, and the growth line read it as a market expecting fast growth. So a float above $10 trillion, or above 300 times the largest annual revenue in the company's history up to the origin, counts as no float at all, in the fit, these tests, the backtests and the app (`base_rates.believable_float`). The app then sets near-term growth from size and recent growth alone, and says why in a data note.

The rule was checked against each float's implied share price (float / cover-page shares outstanding) and the same company's floats in nearby years:

- In the reference class (US, at least $100M of revenue; 39,093 company-years with a float) it sets aside 241 floats, each over $30 billion. All are mistakes: most imply a share price over $10,000, and the rest are far above the company's floats in nearby years (Mister Car Wash's are all too large).
- The largest revenue is used, not the year's, so that a company whose revenue fell keeps its float. In the reference class that lets 3 mistakes through (Newmark FY2023, BBQ Holdings FY2015, Swisher FY2014), which are clipped as before. Another 4 mistakes are between 55 and 300 times revenue and are clipped too (Live Ventures FY2022, Beacon Roofing FY2020, Gold.com FY2022–23).
- Below $100M of revenue a float can really be that rich: across all filers, 1,568 floats with a believable share price are above 300 times the company's largest revenue (early-stage biotechs; Exact Sciences in FY2014 had $1.8M of revenue and a $1.4B float). The rule can't tell these from mistakes. Comparing with the largest revenue rather than the year's keeps 159 more, at companies whose revenue fell. For such a company the data note says the float may be real.

### B. Insider trades

Inputs at each origin, over the 12 months of filings to the fiscal year end: the net purchase ratio, (purchase filings − sale filings) / all such filings, and whether any insider bought. 93% of company-years had at least one open-market trade.

On top of the market multiple, the net purchase ratio cut the pooled error from 13.977 to 13.953 (6 of 8 years); the any-purchase flag, to 13.975. Its sign is the opposite of the usual reading: net insider *buying* came with slightly *slower* next-year growth. Insiders buy after bad news, and sell stock compensation at growing companies. Insider trades are known to predict returns, not revenue. A 0.02-point gain doesn't justify a signal whose direction would confuse readers, so it isn't used or shown.

### C. Market regime

Inputs: each series' value at the fiscal year end, added to the market-multiple model, one at a time.

| Series | Pooled error (A alone: 13.98) | Years better |
|---|---:|---:|
| Credit spread (`BAA10Y`) | 14.05 | 3 of 8 |
| VIX (`VIXCLS`) | 14.05 | 3 of 8 |
| Yield curve (`T10Y2Y`) | 13.99 | 4 of 8 |

With only 16 years of history, a regime effect is fitted from a handful of distinct values per series, and the fits didn't carry over to the next year. The app shows today's readings and where they sit in their history since 2009 ("tight", "calm", "inverted" and so on), stating that they don't change the valuation.

### D. The equity risk premium

The 5.5% the app used is a common textbook figure. The market's own premium moves: Damodaran's implied premium has ranged from 3.7% to 7.7% since 2008, and was 3.97% on 1 December 2026.

The target is his published premium for each month. Each candidate predicts it from what was known the month before, from January 2012 (179 months):

| Candidate | Mean absolute error (points) |
|---|---:|
| The fixed 5.5% | 0.672 |
| The average of all premiums published so far | 0.655 |
| The roadmap's mapping: a + λ × (credit spread − its 10-year median) | 0.543 |
| Last month's published premium | 0.209 |
| **Last month's premium + the month's changes in credit spread, 10-year yield and VIX** | **0.161** |

The nowcast beat last month's value in every one of the 15 years. Its coefficients are fitted only on the months before each prediction (no intercept); fitted on all months they are +0.29 points of premium per point of credit spread, +0.01 per point of 10-year yield and +0.025 per point of VIX. The mapping the roadmap planned did worse than simply carrying the last value forward: the premium's level drifts, and a fixed map from the spread can't follow it.

In the app, the ingestion stores each published premium, and a valuation adds the changes in the three FRED series since its publication date. A premium more than 100 days old isn't used, and the result is kept within 2–9%. The coefficients and the test above are in `backend/erp_nowcast.json`; `python -m evaluation.erp` refits and rewrites it.

**What it changes.** A premium of about 4% instead of 5.5% lowers the cost of equity by 1.5 points times beta, so values rise. On the test suite's recorded filings with synthetic prices (`backend/tests/test_api.py`), at the published 3.97% (beta as measured, with the adjusted beta the discount rate uses in brackets):

| Company | Beta | WACC | Value per share |
|---|---:|---:|---:|
| Apple | 1.2 (1.13) | 10.30% → 8.60% | 119.85 → 151.94 (+27%) |
| Microsoft | 0.9 (0.93) | 9.28% → 7.87% | 238.52 → 308.13 (+29%) |
| NVIDIA | 1.8 (1.54) | 12.59% → 10.25% | 85.18 → 114.10 (+34%) |
| Datadog | 1.1 (1.07) | 9.97% → 8.36% | 23.55 → 27.03 (+15%) |
| Walmart | 0.6 (0.73) | 7.98% → 6.93% | 33.93 → 44.04 (+30%) |

This test is weaker than the growth tests above: it shows the app tracks the market's premium closely, not that valuations at that premium predict anything better. Using it is a choice for consistency with today's prices. When the market prices stocks richly, the implied premium is low and every DCF value rises with it. "Inform" mode keeps 5.5%, and the Market Signals panel shows both figures. The response's `sensitivities.equity_risk_premium` gives the value change per unit of premium, so the static site's preview can switch modes without the backend.

### E. Short interest

Inputs: log(1 + days to cover) at the latest settlement within 45 days before the fiscal year end, and its change over the year. Same rolling-origin test as A, on the company-years that have a reading (origins 2018–2024):

| Input | Company-years | Market multiple alone | + input | Years better |
|---|---:|---:|---:|---:|
| Days to cover | 12,085 | 13.878 | 13.898 | 1 of 7 |
| Change in days to cover | 10,308 | 14.178 | 14.164 | 3 of 6 |

Mean absolute error of next-year revenue growth, in points. Short sellers bet on the price, which has many causes besides revenue.

### F. News tone

The test is written (`evaluation/signals.py`: the 12-month average tone to the fiscal year end and its change over the last three months, on the same rolling origins), but the data couldn't be downloaded: GDELT refused the large companies' queries from the build environment and from an ordinary connection (see "The data"), so the test was dropped and news tone is not used. The job and the test remain: if `backend/data/news_tone.json.gz` is ever downloaded, `python -m evaluation.signals` runs it. GDELT matches names, not companies, so short or common names collect unrelated stories; the download skips names under four characters.

### G. Disagreement and the width of the growth range (channel C)

The Monte Carlo's growth spread comes from the 80th percentile of past misses, fitted on the company's growth volatility, its recent growth and its size. Each candidate was added to that fit and scored on the next year's misses by the pinball loss at 0.8 (lower is better), origins 2017–2024:

| Input | Company-years | Without | With | Years better | Coverage (target 80%) |
|---|---:|---:|---:|---:|---:|
| How far the market multiple is from the median | 17,874 | 4.851 | 4.854 | 0 of 8 | 77.0% → 77.0% |
| Insider trading activity (open-market Form 4 filings, 12 months) | 17,874 | 4.851 | 4.835 | 5 of 8 | 77.0% → 77.2% |
| Days to cover | 12,085 | 4.816 | 4.817 | 3 of 7 | 79.6% → 79.6% |

Insider activity helps a little overall (0.3% lower loss) and now meets the first bar. Before floats filed with a scaling mistake were set aside it won 4 of 8 years; the fifth, 2020, went from a tie to a win by 0.008 points. It hasn't been through the app's backtest, the second bar, so it isn't used. The free data has no analysts' estimate dispersion, the measure the roadmap named first.

## Phase 5: a 12-month return model

The roadmap's prediction layer: the probability that a stock beats the median stock over the next 12 months. It needs price history for hundreds of companies, delisted ones included. No free source can be scripted (Stooq now checks for a browser; Alpha Vantage's free tier allows 25 calls a day), and a paid one wasn't wanted, so the return is measured from SEC's own data.

**The return.** For companies with December fiscal years, the public float is dated June 30, and the 10-Q cover page around then gives the shares outstanding. The change in float per share from one June 30 to the next is a price return:

    log(float next June / float this June) − log(shares next June / shares this June)

Checked against known prices: Exxon −41.6% from June 2019 to June 2020 (actual −41.6%), Netflix −66.8% from June 2021 to June 2022 (−66.9%), Amazon +26.9% from June 2020 to June 2021 (+24.7%). It leaves out dividends and moves when insiders' holdings change. A company whose share count changed by more than 40% that year (a split, a merger) is left out, and one that stopped filing has no return, so the sample leans toward survivors. 13,253 company-years, 2011–2024: US filers with at least $100M of revenue.

**Inputs**, all public by June 30 and ranked within each year: value (last year's float / revenue), the previous year's return (the latest the filings show), revenue growth, FCF margin, size, the insider net purchase ratio, and (from 2018) days to cover. **Model:** a logistic regression, refitted each year on the years before. **Scores**, 2014–2024: rank correlation of the predicted probability with the return (IC), the gap in mean log return between the top and bottom fifths, and the Brier score (0.25 for a coin flip).

| Model | Test years | Mean IC | Years IC > 0 | Top − bottom fifth | Brier |
|---|---|---:|---:|---:|---:|
| Value only | 2014–2024 | −0.056 | 5 of 11 | −7.6 pts | 0.2506 |
| Previous year's return only | 2014–2024 | −0.076 | 3 of 11 | −8.7 pts | 0.2503 |
| All inputs | 2014–2024 | 0.000 | 6 of 11 | −1.4 pts | 0.2506 |
| All inputs | 2020–2024 | 0.041 | 4 of 5 | +3.0 pts | 0.2498 |
| All inputs + days to cover | 2020–2024 | 0.002 | 4 of 5 | −2.4 pts | 0.2560 |

Each input's own rank correlation with the next year's return, 2011–2024, shows why: the directions change from year to year. FCF margin (+0.046, positive in 9 of 14 years) and size (+0.043, 9 of 14) did best; value was −0.029 (6 of 14), days to cover −0.035 (2 of 7), insider trades 0.000. A model fitted on the years before learns the last regime: the all-inputs model's IC was −0.28 in 2020 and +0.15 in 2021. Its probabilities aren't calibrated either: the decile it rated least likely to beat the median beat it 52% of the time.

The criteria set before the test (a Brier score better than a coin flip, positive IC in most years, and better than either single input) aren't met, so the app doesn't show a probability. Full results: `backend/evaluation/results/returns.json`; `python -m evaluation.returns` reruns it.

## In the app's backtest

The app's full pipeline (default assumptions, base-rate table as of the year before each origin, the public float from the origin's 10-K as filed) was re-run on two universes:

- the main universe: the 300 companies of [evaluation-baseline.md](evaluation-baseline.md);
- a **fresh holdout** of 150 companies, drawn by the same rule with a new seed (2027) from the remaining 2018 candidates. Nothing was tuned on it. It replaces the main universe's confirm half, which was used for the base rates.

Each forecast is also scored without the market multiple ("base rate alone"), on the same rows.

**Revenue growth, mean absolute error (points), all forecast origins:**

| Horizon | Main: + market | Main: base rate alone | Holdout: + market | Holdout: base rate alone |
|---|---:|---:|---:|---:|
| 1 year | **13.22** | 13.42 | **12.48** | 12.61 |
| 2 years | **10.59** | 10.74 | **10.44** | 10.57 |
| 3 years | **8.13** | 8.27 | **8.30** | 8.43 |
| 4 years | **6.75** | 6.89 | **6.71** | 6.82 |
| 5 years | **5.86** | 6.04 | **5.55** | 5.67 |

The multiple helps at every horizon in both universes. 93% of origins had a usable public float; the rest are unchanged. The P10–P90 bands still hold 74–78% of outcomes at 1–4 years and 68–70% at 5, against 80% (the Monte Carlo spreads are unchanged).

Full tables:
- main universe: [backend/evaluation/results/summary.md](../backend/evaluation/results/summary.md);
- holdout: [backend/evaluation/results/holdout/summary.md](../backend/evaluation/results/holdout/summary.md).

Both rerun byte for byte.

## What wasn't done, and why

- **News tone** (F): dropped. GDELT refused the queries for the most-reported companies, from the build environment and from an ordinary connection, even split into four-month ranges. The job and the test remain in the code.
- **Filing tone** (Loughran–McDonald dictionary, FinBERT): the dictionary's license doesn't fit an open project. FinBERT means downloading 10-K text for every filer-year plus a model host. Either would also have to beat the market multiple, which already summarizes what investors read.
- **A return model on real prices.** The SEC-based return above is annual and lags: the latest return it shows ended a year before the forecast starts. Daily prices (a paid source, roadmap Decision 4) would allow a current momentum input and monthly forecasts. Nothing above suggests a large gain.

## Reproducing

From `backend/`:

```bash
python -m jobs.sentiment_data                  # public float, shares, insider trades, FRED, short interest, news tone (cached in data/)
python -m jobs.base_rates                      # refit base_rates.json, market lines included
python -m evaluation.backtest --fetch --refresh
python -m evaluation.universe --holdout        # already drawn: evaluation/universe_2018_holdout.csv
python -m evaluation.backtest --fetch --universe evaluation/universe_2018_holdout.csv --out evaluation/results/holdout
python -m evaluation.erp                       # D: refit erp_nowcast.json
python -m evaluation.signals                   # A, A', E, F, G: evaluation/results/signals.json
python -m evaluation.returns                   # Phase 5: evaluation/results/returns.json
```

`--only float|shares|insider|macro|short|news` fetches one source. The insider and regime tests (B, C) were not turned into a job, because neither signal is used.
