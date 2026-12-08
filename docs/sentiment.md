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
| F. News tone | GDELT | Not tested: GDELT's rate limit blocked the download from the build environment | Not used; the download job is ready |
| G. Disagreement and the growth range (channel C): extreme multiples, insider activity, short interest | SEC, FINRA | No input narrowed or widened the range usefully in most years | Not used |
| Phase 5. Which stocks beat the median over 12 months | SEC public float and shares outstanding | No out-of-sample skill (Brier score no better than a coin flip) | Not shipped |

The result changes the defaults, not the user's control: in "inform" mode the market multiple and the market's premium are reported but change nothing, and a user-set growth rate always wins.

## The data

Every source is free and needs no key. `python -m jobs.sentiment_data` fetches and caches them (under `backend/data/`, not committed).

- **Public float.** Every 10-K reports the market value of the shares held by non-affiliates as of the end of the company's second fiscal quarter. It is in SEC's XBRL data (`dei:EntityPublicFloat`): one frame per calendar quarter across all filers (2009 onward), and in each company's `companyfacts`. It is public from the 10-K's filing date, so it is point-in-time by construction. Divided by the latest annual revenue it is a valuation multiple. It understates market value for companies with large insider or parent holdings.
- **Insider trades.** SEC's quarterly Form 3/4/5 datasets, 2009Q1–2026Q1 (69 files, about 14 MB each). Only open-market purchases (code P) and sales (code S) on original Form 4s are kept, summed per issuer and filing month (a Form 4 is public within two business days of the trade).
- **Market regime.** FRED daily series from its public CSV: `BAA10Y` (Baa corporate bond yield over the 10-year Treasury), `VIXCLS` (VIX) and `T10Y2Y` (10-year minus 2-year Treasury). The app now reads FRED this way too, so the risk-free rate no longer needs a FRED key.
- **Implied equity risk premium.** Aswath Damodaran publishes the S&P 500's implied premium at the start of each month, September 2008 on, in a spreadsheet on his NYU Stern site (`ERP (T12m)`, the headline figure). The app's ingestion reads it (`providers/damodaran.py`); no key.
- **Short interest.** FINRA's consolidated short interest API (no key): shares sold short and average daily volume per symbol, twice a month, from the December 2017 settlement. 107 month-end files. FINRA reports by ticker, and SEC maps only today's tickers to companies, so companies that have since been delisted or changed ticker are missed: 13,534 of 32,636 company-years have a reading.
- **News tone.** The GDELT DOC API's daily average tone of English-language news matching a company's name, from January 2017. GDELT asks for one request every 5 seconds per address; from the shared build network nearly every request was refused (HTTP 429), so fewer than 10 companies downloaded in 20 minutes. `python -m jobs.sentiment_data --only news` saves every 5 companies, and when stopped, and resumes from its last save; from an ordinary connection the 600 largest companies take about an hour. The 600 are listed in `backend/evaluation/news_companies.json`, so the download needs no SEC frames. They are ranked on the median of each company's believable public floats since 2016. Many filers report a float a thousand or a million times too large (Novanta and Mister Car Wash for years running), so a float above $10 trillion, or above 300 times the company's largest revenue, is left out. `--rebuild-news-list` recomputes it from the frames.
- **Shares outstanding.** Every 10-K and 10-Q cover page reports the shares outstanding (`dei:EntityCommonStockSharesOutstanding`), one SEC frame per calendar quarter. With the public float it gives a price return (Phase 5, below).

## How each signal was tested

The test set is the same reference class as the [base rates](base-rates.md): US SEC filers with at least $100M of revenue, 2009–2025 (37,273 company-years with next-year growth). It uses a **rolling origin**. For each year T from 2017 to 2024:

1. fit the model on outcomes known by the end of T;
2. forecast growth from fiscal year T to T+1;
3. score the median absolute error.

Each candidate adds one input to the base-rate growth line (a median regression per size bucket) and is compared with the same line without it, fitted on the same companies. A candidate passes if it lowers the pooled error and wins most years. It then has to hold up in the app's own backtest, on the main universe and on a fresh holdout.

### A. The market multiple

Input: log(public float / revenue), clipped to 0.05x–55x. The float is the one reported with the origin year's 10-K (dated within 400 days before the year end). 87.6% of company-years have one.

| Year T | Companies | Base rate alone | + market multiple |
|---|---:|---:|---:|
| 2017 | 2,238 | 12.08 | 12.01 |
| 2018 | 2,228 | 11.51 | 11.37 |
| 2019 | 2,235 | 17.70 | 17.56 |
| 2020 | 2,139 | 20.39 | 20.27 |
| 2021 | 2,307 | 17.00 | 16.87 |
| 2022 | 2,343 | 13.94 | 13.62 |
| 2023 | 2,293 | 10.86 | 10.66 |
| 2024 | 2,238 | 10.24 | 9.96 |
| **Pooled** | **18,021** | **14.18** | **14.00** |

Mean absolute error of next-year revenue growth, in percentage points.

The multiple wins all 8 years. Two richer forms were also tried: a kink at about 2.7x, and an interaction with recent growth. The kink scored the same (14.01); the interaction scored 13.95, also winning 8 of 8. The linear form was kept because it is simpler and its gain is almost as large.

The fitted effect (as of FY2025) is +0.9 points of next-year growth for each 2.7-fold higher multiple (one natural-log unit) for companies above $10B of revenue, and +1.5 to +1.9 points for smaller ones. So a large company the market values at 7.6x revenue (Apple) gets 6.3% instead of 4.4%. Some of the persistence the base rate gave recent growth moves to the multiple: the market already prices which growth will last.

**For the 5-year FCF margin** (the target for companies that aren't FCF-positive), the multiple didn't help. Over origins 2017–2020 (6,280 company-years), the error was 7.26 with the multiple against 7.23 without it. For the companies that use this default (1,384 not FCF-positive), it was 11.74 against 11.58. Margins stay on base rates.

### B. Insider trades

Inputs at each origin, over the 12 months of filings to the fiscal year end: the net purchase ratio, (purchase filings − sale filings) / all such filings, and whether any insider bought. 93% of company-years had at least one open-market trade.

On top of the market multiple, the net purchase ratio cut the pooled error from 14.004 to 13.979 (6 of 8 years); the any-purchase flag, to 14.003. Its sign is the opposite of the usual reading: net insider *buying* came with slightly *slower* next-year growth. Insiders buy after bad news, and sell stock compensation at growing companies. Insider trades are known to predict returns, not revenue. A 0.03-point gain doesn't justify a signal whose direction would confuse readers, so it isn't used or shown.

### C. Market regime

Inputs: each series' value at the fiscal year end, added to the market-multiple model, one at a time.

| Series | Pooled error (A alone: 14.00) | Years better |
|---|---:|---:|
| Credit spread (`BAA10Y`) | 14.08 | 4 of 8 |
| VIX (`VIXCLS`) | 14.08 | 3 of 8 |
| Yield curve (`T10Y2Y`) | 14.02 | 4 of 8 |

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

**What it changes.** A premium of about 4% instead of 5.5% lowers the cost of equity by 1.5 points times beta, so values rise. On the test suite's recorded filings with synthetic prices (`backend/tests/test_api.py`), at the published 3.97%:

| Company | Beta | WACC | Value per share |
|---|---:|---:|---:|
| Apple | 1.2 | 10.65% → 8.86% | 111.30 → 141.07 (+27%) |
| Microsoft | 0.9 | 9.10% → 7.74% | 175.40 → 219.76 (+25%) |
| NVIDIA | 1.8 | 14.03% → 11.29% | 69.75 → 93.14 (+34%) |
| Datadog | 1.1 | 10.14% → 8.49% | 23.15 → 26.54 (+15%) |
| Walmart | 0.6 | 7.30% → 6.44% | 26.49 → 33.55 (+27%) |

This test is weaker than the growth tests above: it shows the app tracks the market's premium closely, not that valuations at that premium predict anything better. Using it is a choice for consistency with today's prices. When the market prices stocks richly, the implied premium is low and every DCF value rises with it. "Inform" mode keeps 5.5%, and the Market Signals panel shows both figures. The response's `sensitivities.equity_risk_premium` gives the value change per unit of premium, so the static site's preview can switch modes without the backend.

### E. Short interest

Inputs: log(1 + days to cover) at the latest settlement within 45 days before the fiscal year end, and its change over the year. Same rolling-origin test as A, on the company-years that have a reading (origins 2018–2024):

| Input | Company-years | Market multiple alone | + input | Years better |
|---|---:|---:|---:|---:|
| Days to cover | 12,190 | 13.925 | 13.938 | 1 of 7 |
| Change in days to cover | 10,402 | 14.221 | 14.209 | 3 of 6 |

Mean absolute error of next-year revenue growth, in points. Short sellers bet on the price, which has many causes besides revenue.

### F. News tone

The test is written (`evaluation/signals.py`: the 12-month average tone to the fiscal year end and its change over the last three months, on the same rolling origins), but the data couldn't be downloaded from the build environment (see "The data"). It runs as soon as `backend/data/news_tone.json.gz` exists: download it from an ordinary connection (`python -m jobs.sentiment_data --only news`), then `python -m evaluation.signals`. GDELT matches names, not companies, so short or common names collect unrelated stories; the download skips names under four characters.

### G. Disagreement and the width of the growth range (channel C)

The Monte Carlo's growth spread comes from the 80th percentile of past misses, fitted on the company's growth volatility, its recent growth and its size. Each candidate was added to that fit and scored on the next year's misses by the pinball loss at 0.8 (lower is better), origins 2017–2024:

| Input | Company-years | Without | With | Years better | Coverage (target 80%) |
|---|---:|---:|---:|---:|---:|
| How far the market multiple is from the median | 18,021 | 4.855 | 4.859 | 2 of 8 | 77.0% → 77.0% |
| Insider trading activity (open-market Form 4 filings, 12 months) | 18,021 | 4.855 | 4.840 | 4 of 8 | 77.0% → 77.2% |
| Days to cover | 12,190 | 4.828 | 4.829 | 2 of 7 | 79.5% → 79.5% |

Insider activity helped a little overall but in only half the years, which doesn't meet the bar. The free data has no analysts' estimate dispersion, the measure the roadmap named first.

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
| 1 year | **13.24** | 13.42 | **12.50** | 12.61 |
| 2 years | **10.59** | 10.74 | **10.45** | 10.57 |
| 3 years | **8.13** | 8.27 | **8.30** | 8.43 |
| 4 years | **6.74** | 6.89 | **6.71** | 6.82 |
| 5 years | **5.85** | 6.04 | **5.56** | 5.67 |

The multiple helps at every horizon in both universes. 94% of origins had a public float; the rest are unchanged. The P10–P90 bands still hold 74–78% of outcomes at 1–4 years and 68–69% at 5, against 80% (the Monte Carlo spreads are unchanged).

Full tables:
- main universe: [backend/evaluation/results/summary.md](../backend/evaluation/results/summary.md);
- holdout: [backend/evaluation/results/holdout/summary.md](../backend/evaluation/results/holdout/summary.md).

Both rerun byte for byte.

## What wasn't done, and why

- **News tone** (F): the download was refused by GDELT's rate limit from the build environment. The job and the test are ready.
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
python -m evaluation.signals                   # E, F, G: evaluation/results/signals.json
python -m evaluation.returns                   # Phase 5: evaluation/results/returns.json
```

`--only float|shares|insider|macro|short|news` fetches one source. The insider and regime tests (B, C) were not turned into a job, because neither signal is used.
