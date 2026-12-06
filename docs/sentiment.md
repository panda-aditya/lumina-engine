# Market sentiment: what was tested, what is used

Phases 3 and 4 of the [roadmap](audit-and-sentiment-roadmap.md) set out to make the model use what the market says, not only what filings say. A signal can change the valuation only if it improves forecasts out of sample; otherwise it is shown for context or left out. This report covers the free signals tested and the results.

**Outcome.**

| Signal | Source (free) | Result | Used how |
|---|---|---|---|
| A. Market multiple: public float / revenue | SEC 10-K cover page (`dei:EntityPublicFloat`) | Better growth forecasts in every year tested and in both backtest universes | Sets the default near-term growth (`sentiment_mode: "apply"`, the default) |
| A'. Market multiple for the 5-year margin | same | No better than base rates | Not used |
| B. Insider buying and selling | SEC Form 4 datasets | 0.03 points better; counter-intuitive sign | Not used, not shown |
| C. Market regime: credit spread, VIX, yield curve | FRED | Worse forecasts | Shown for context only |

The result changes the defaults, not the user's control: in "inform" mode the market multiple is reported but changes nothing, and a user-set growth rate always wins.

## The data

Every source is free and needs no key. `python -m jobs.sentiment_data` fetches and caches them (under `backend/data/`, not committed).

- **Public float.** Every 10-K reports the market value of the shares held by non-affiliates as of the end of the company's second fiscal quarter. It is in SEC's XBRL data (`dei:EntityPublicFloat`): one frame per calendar quarter across all filers (2009 onward), and in each company's `companyfacts`. It is public from the 10-K's filing date, so it is point-in-time by construction. Divided by the latest annual revenue it is a valuation multiple. It understates market value for companies with large insider or parent holdings.
- **Insider trades.** SEC's quarterly Form 3/4/5 datasets, 2009Q1–2026Q1 (69 files, about 14 MB each). Only open-market purchases (code P) and sales (code S) on original Form 4s are kept, summed per issuer and filing month (a Form 4 is public within two business days of the trade).
- **Market regime.** FRED daily series from its public CSV: `BAA10Y` (Baa corporate bond yield over the 10-year Treasury), `VIXCLS` (VIX) and `T10Y2Y` (10-year minus 2-year Treasury). The app now reads FRED this way too, so the risk-free rate no longer needs a FRED key.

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

- **A price-return model (roadmap Phase 5)** needs daily price history for hundreds of companies, delisted ones included. The free CSV source the plan named (Stooq) now puts a browser check in front of downloads, which a script shouldn't get around. Alpha Vantage's free tier allows 25 calls a day. Phase 5 is deferred until a free, scriptable history source exists, or a paid one is chosen (roadmap Decision 4). The market multiple above uses the market's valuation without needing prices.
- **Short interest** (FINRA): its file host isn't reachable from the build environment, and it would face the same bar as insider trades.
- **News sentiment**: no free source has point-in-time history to test against.
- **Filing tone** (Loughran–McDonald dictionary, FinBERT): the dictionary's license doesn't fit an open project. FinBERT means downloading 10-K text for every filer-year plus a model host. Either would also have to beat the market multiple, which already summarizes what investors read.

## Reproducing

From `backend/`:

```bash
python -m jobs.sentiment_data                  # public float, insider trades, FRED (cached in data/)
python -m jobs.base_rates                      # refit base_rates.json, market lines included
python -m evaluation.backtest --fetch --refresh
python -m evaluation.universe --holdout        # already drawn: evaluation/universe_2018_holdout.csv
python -m evaluation.backtest --fetch --universe evaluation/universe_2018_holdout.csv --out evaluation/results/holdout
```

The rolling-origin comparisons above were run from the same cached data. The insider and regime tests were not turned into a job, because neither signal is used.
