# Forecast evaluation: the baseline

> **This is the Phase 2 baseline, kept as a record.** The model has since moved to base-rate defaults, which beat these numbers out-of-sample: see [base-rates.md](base-rates.md). `backend/evaluation/results/` now holds the current model's results; the tables behind this report are in that folder at commit `d7cda15`.

This is how accurate the model's forecasts were before the base-rate change, measured point-in-time on 300 companies from 2018 to 2026. It is the baseline for Phase 2 of the [roadmap](audit-and-sentiment-roadmap.md). Every later change to the forecast, sentiment channels included, has to beat these numbers out-of-sample.

**In short:**
- **Revenue growth, 1 to 3 years out: the model doesn't beat simple rules.** Its 1-year mean absolute error is 15.5 points. Zero growth gets 13.9 and the historical CAGR 14.5. It does beat holding last year's growth (17.6). Only at 4 to 5 years does its fade toward terminal growth make it the most accurate method tested.
- **Past growth predicts future growth only weakly.** Companies with a growth anchor of 30% or more were over-forecast by 34 points the following year. Companies growing under 5%, shrinking ones included, were under-forecast by 9. Past growth barely ranks companies' next-year growth: a rank correlation of +0.09 overall, and at best about +0.3 in calmer years.
- **The Monte Carlo range is too narrow.** The P10–P90 band held 64% of 1-year revenue outcomes and 54% of 5-year outcomes, against the 80% it claims.
- **FCF margins: holding today's (3-year average) margin beats last year's margin**, on mean error at every horizon. The forecasts are biased upward, mostly for companies that aren't FCF-positive, where the model moves to a generic 15% margin. The margin band is not a forecast of next year's margin: it holds only 17% of 1-year outcomes.

Full tables: `backend/evaluation/results/summary.md` at commit `d7cda15` (the current file reflects the current model). Machine-readable versions:
- `summary.json`: every metric for every slice;
- `observations.csv.gz`: one row per forecast and outcome, enough to recompute everything here.

## What was tested

**Universe.** The rule was set before any backtest was run (roadmap decision 3) and is implemented in `backend/evaluation/universe.py`. It selects:
- companies with at least $1B of revenue in SEC's calendar-2018 XBRL frames;
- with a US business address;
- outside SIC codes 6000–6799 (finance, insurance and real estate, which the model isn't designed for);
- that file 10-Ks rather than 20-F/40-F.

Of the 1,645 filers with $1B or more, a random sample of 300 was taken with a fixed seed (2018). Of the 372 examined:
- 38 were excluded as non-US;
- 33 were excluded as financial;
- 1 was excluded as not an operating company.

Choosing on 2018 data keeps companies that were later acquired, merged or taken private: 108 of the 300 no longer have a ticker. The list is committed as [`universe_2018.csv`](../backend/evaluation/universe_2018.csv), with the selection log in `universe_2018.json`.

**Forecast origins.** Each company is forecast from each of its fiscal years, from 2018 on. The forecast is dated the day that year's 10-K was first filed. It is made from only the facts filed by that day, read through the store's as-of view: exactly what was public then. The parser and model are the app's own, with default assumptions:
- growth anchor and fade;
- adaptive projection length;
- target margin = current margin;
- 2.5% terminal growth.

The P10/P50/P90 come from the app's own Monte Carlo draws: 5,000 trials, seed 42 (`MonteCarloSimulator.draw`). Revenue and margins don't depend on the discount rate, so no market data is needed.

The result is 1,683 origins across 284 companies. The other 16 stopped filing (acquired, merged or bankrupt) before a second annual report.

**What actually happened.** Each later year is taken as first published. Year *k*'s revenue growth is its revenue over year *k − 1*'s, both from year *k*'s own 10-K. So a year that was later restated, for example after a divestiture, is compared on the same basis. Multi-year growth chains these, and is annualized (a CAGR). The FCF margin is year *k*'s, from year *k*'s 10-K: operating cash flow − capex − stock-based compensation, the same definition the model uses. Acquisitions aren't restated in 10-Ks, so acquired revenue counts as growth, just as it does for anyone forecasting from filings.

**Baselines.** Naive forecasts any model should beat:
- for revenue growth: last year's growth held flat, the historical CAGR (what the model used before Phase 0), the growth anchor without the fade, and zero growth;
- for the FCF margin: last year's margin.

**Metrics.** All in percentage points:
- mean and median absolute error; the median isn't driven by the 14 one-year moves beyond ±100%, mostly acquisitions and commodity swings;
- bias (forecast − realized);
- the share of outcomes inside the P10–P90 band (target 80%), below P10 and above P90 (10% each), and below P50 (50%);
- the interval score (Gneiting & Raftery, 2007), which charges the band's width plus 10× any distance an outcome falls outside it. Lower is better.

## Revenue growth

Annualized growth from the origin to each horizon. Cells are mean / median absolute error, in points.

| Forecast | 1 year | 3 years | 5 years |
|---|---|---|---|
| **Model (app defaults)** | **15.5 / 8.1** | **10.7 / 6.4** | **7.4 / 4.5** |
| Last year's growth | 17.6 / 8.8 | 17.1 / 9.5 | 12.9 / 6.8 |
| Historical CAGR | 14.5 / 7.9 | 10.2 / 6.5 | 8.5 / 5.2 |
| Growth anchor, no fade | 15.5 / 8.1 | 11.9 / 7.2 | 9.4 / 5.2 |
| Zero growth | 13.9 / 7.9 | 9.5 / 6.7 | 7.9 / 6.3 |
| Observations | 1,683 | 1,124 | 641 |

In year 1 the model's forecast is the anchor itself, since the fade starts after year 1. So the first and fourth rows match there. Later, the fade toward 2.5% helps: by year 5 the model has the lowest error of any method.

**Mean reversion is much stronger than the model assumes.** 1-year forecasts, by the growth anchor at the origin:

| Growth anchor | n | Mean abs. error | Bias | Zero-growth error | Inside P10–P90 | Below P10 | Above P90 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Below 5% | 772 | 16.2 | −8.5 | 14.8 | 62% | 11% | 27% |
| 5–15% | 629 | 10.3 | +4.2 | 10.6 | 72% | 20% | 8% |
| 15–30% | 194 | 17.3 | +9.1 | 16.2 | 61% | 29% | 10% |
| 30% and above | 88 | 41.9 | +33.7 | 25.1 | 28% | 64% | 8% |

Fast growers slowed far more than forecast. Many of the highest anchors are commodity producers after a price spike, whose revenue then fell. Slow growers and shrinking companies recovered more than forecast. Within each group, the anchor has almost no rank correlation with what followed (−0.09 to +0.10).

**Calibration.** The P10–P90 band is too narrow, and more so further out:

| Horizon | Bias | Inside P10–P90 (target 80%) | Below P10 | Below P50 | Above P90 | Mean width | Interval score |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 year | +0.5 | 64% | 19% | 59% | 17% | 29.1 | 94.3 |
| 3 years | −0.3 | 61% | 16% | 51% | 23% | 21.3 | 58.4 |
| 5 years | −2.0 | 54% | 13% | 37% | 33% | 13.2 | 42.3 |

Two things cause this:
- The Monte Carlo draws one near-term growth rate per scenario and fades every scenario toward nearly the same terminal rate, so the band narrows with the horizon faster than outcomes do.
- At 5 years a third of outcomes land above P90. Realized nominal growth (median 6.0% a year over 5 years, in a period that included the 2021–23 inflation) ran above the 2.5% the paths fade to.

**The pandemic dominates individual years.** Forecasts made from FY2019 (forecasting 2020) were too high by 13.7 points. Those made from FY2020 (forecasting the 2021 rebound) were too low by 24.2. Excluding those two origin years, the 1-year error is 12.4 / 6.9 (zero growth: 11.3 / 7.1), and 73% of outcomes fall inside the band. The model still doesn't beat zero growth. Forecasts from FY2023 and FY2024 were the best calibrated (82% and 89% inside).

## FCF margin

The margin in each horizon's year. Cells are mean / median absolute error, in points.

| Forecast | 1 year | 3 years | 5 years |
|---|---|---|---|
| **Model (3-year average, held)** | **6.0 / 3.1** | **6.8 / 4.0** | **7.5 / 3.9** |
| Last year's margin | 6.3 / 3.2 | 7.7 / 4.2 | 7.7 / 3.7 |
| Observations | 1,670 | 1,117 | 636 |

| Horizon | Bias | Inside P10–P90 (target 80%) | Below P10 | Above P90 | Mean width |
|---|---:|---:|---:|---:|---:|
| 1 year | +1.3 | 17% | 44% | 39% | 2.5 |
| 3 years | +2.4 | 37% | 39% | 25% | 7.1 |
| 5 years | +3.1 | 50% | 31% | 19% | 11.1 |

- **The revenue-weighted 3-year margin is a better forecast than last year's margin**, on mean error at every horizon and on median error up to 3 years. That supports the Phase 0 choice.
- **The upward bias comes from companies that aren't FCF-positive.** Where the model holds the company's own margin (1,401 one-year forecasts), the bias is about +1 point at every horizon. Where the company's 3-year FCF margin was zero or negative, the model moves toward its generic 15% target (269 forecasts, 89 companies). There, forecasts were too high by 1.8 points at 1 year, 9.8 at 3 years and 16.8 at 5 years. Utilities (SIC 49), whose capital spending routinely exceeds operating cash flow, are the largest group.
- **The margin band measures something else.** The Monte Carlo spread is uncertainty about the steady-state margin the path converges to, reached at the end of the projection. Only a fraction of it applies in year 1, and it doesn't model year-to-year swings in cash flow. For a valuation the steady-state margin matters most, but the band shouldn't be read as a range for next year's margin.

## Survivorship

Companies that are no longer listed were harder to forecast:

| | 1-year mean / median error | 3-year mean / median error |
|---|---|---|
| Still listed | 14.7 / 7.9 | 10.5 / 6.3 |
| No longer listed | 18.3 / 9.2 | 11.9 / 6.9 |

A backtest on today's companies alone would have understated the 1-year error by almost a point.

## What this means for the next phases

These follow from the results. The figures in this section are illustrations, computed on the same data the results come from (in-sample), not results. Each change has to be fitted on early origins and tested on later ones before it is adopted.
- **Growth prior (channel B) must start from a base rate.** Holding a flat blend of a quarter of each company's anchor and three quarters of 5% (about nominal GDP growth) would have cut the error from:
  - 15.5 to 13.3 points at 1 year;
  - 10.7 to 8.2 at 3 years;
  - 7.4 to 5.7 at 5 years.

  A flat 5% does as well or slightly better. So the comparison for any sentiment or consensus signal is a shrunk anchor, not today's model: a signal that only beats today's model may be doing nothing more than shrinking.
- **The Monte Carlo spread (channel C) needs to be wider.** On this data, the band would have to be about 1.65× wider at 1 and 3 years, and about 2× at 5 years, to hold 80% of outcomes. Varying growth in every year, not only the first, would widen long horizons. Scaling by disagreement is the planned channel-C refinement on top.
- **Replace the generic 15% margin** for companies that aren't FCF-positive with a base rate from comparable companies (by SIC group), and say so in the response.
- **Revisit the terminal fade target.** A 2.5% nominal terminal rate sat below realized long-run growth in this period. Test against more data before changing it, since 2019–2025 had unusually high inflation.

## Limitations

- **One period.** 2019–2025 includes a pandemic and an inflation burst, so error levels are higher than they would be in a calmer period. The comparisons between methods are the robust part.
- **Universe membership uses data filed after 2018.** SEC's 2018 frames include revenue that companies reported later, so 14 companies that listed or were spun off after 2018 are in the universe; they enter the backtest at their first 10-K. 20 fiscal years are skipped as origins because their revenue first appeared only as a comparative in a later 10-K.
- **Some filers aren't listed companies.** A few universe members file 10-Ks without listed shares, such as subsidiaries with public debt and employee-owned companies. They are real operating businesses, and the test covers revenue and margins only.
- **Revenue only, not value.** This tests the inputs the valuation is most sensitive to, not the value per share against later prices. That needs price history (roadmap Phase 5).
- **Only filings are used**, so these are the forecasts of someone with no consensus estimates or guidance. That is the model as it stands.

## Reproducing

From `backend/`, with `requirements-dev.txt` installed:

```bash
python -m evaluation.backtest --fetch
```

This fetches the 300 companies' filings from SEC (about 5 minutes; set `SEC_USER_AGENT` to a descriptive agent with a contact address). It stores them in `data/evaluation.db`, which is not committed, and runs the backtest in about 20 seconds. It writes `evaluation/results/`.

The backtest is deterministic: the same stored filings give byte-identical results. Re-fetching later (`--fetch --refresh`) only adds outcomes for new fiscal years. Every forecast and every outcome already scored uses only facts filed by its own date, so later filings can't change it.

`python -m evaluation.universe` rebuilds the universe file. It refuses to overwrite the committed one without `--force`: the universe is fixed.

Tests: `tests/test_universe.py` and `tests/test_backtest.py`. Among other things, they rewrite every fact filed after a cutoff and check that no forecast made before the cutoff changes.
