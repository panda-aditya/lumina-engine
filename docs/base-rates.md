# Base rates: growth, margins and their spreads

The [baseline evaluation](evaluation-baseline.md) found that the model's default growth did worse than assuming no growth at all, that its Monte Carlo band was too narrow, and that its generic 15% target margin was far too high for companies that aren't FCF-positive. This change replaces those defaults with **base rates**: what companies like this one actually did next, measured on every US SEC filer since 2009. It is the first part of Phase 4 of the [roadmap](audit-and-sentiment-roadmap.md) (the growth prior and the margin base rate), and the base that later sentiment channels have to improve on.

> **Since then:** the growth line gained a third input, the market multiple (public float ÷ revenue). It cut errors further at every horizon, so the app's default growth now uses it. A float filed with a scaling mistake (above $10 trillion, or above 300 times the company's largest revenue) counts as missing, in the fit and in the app. The figures in this report are for the base rates alone; they are reproduced as the "base rate alone" baseline in [sentiment.md](sentiment.md), which has the current results.

**In short:**
- **Default growth now beats every simple rule at every horizon.** Its 1-year mean absolute error fell from 15.5 to 13.4 points, against 13.9 for zero growth. The 3-year error fell from 10.7 to 8.3 (zero growth 9.5); the 5-year error from 7.4 to 6.0 (7.9).
- **Fast growers are no longer badly over-forecast.** For companies growing 30% or more, the 1-year bias fell from +33.7 to +4.3 points.
- **The Monte Carlo band is close to calibrated up to 4 years.** It now holds 73–77% of revenue outcomes at 1 to 4 years (was 58–64%) and 67% at 5 years (was 54%), against a target of 80%.
- **The margin default for companies that aren't FCF-positive is no longer biased.** The 5-year bias for these companies fell from +16.8 to +3.0 points. At 5 years, the margin band holds 73% of outcomes (was 50%).
- **The choices were made on one half of the evaluation companies and confirmed once on the other half**, with every base rate fitted only on outcomes known before the forecast date.

## What changed in the model

Three defaults, all in `valuation_service.model_defaults`, shared by the app and the backtest:

| Default | Before | Now |
|---|---|---|
| Near-term growth | The company's recency-weighted recent growth (the growth anchor) | Median next-year growth of companies of the same size and growth anchor |
| Target FCF margin, company not FCF-positive | A generic 15% | Median margin five years later of companies of the same size and margin |
| Monte Carlo growth spread | The company's own growth volatility, 3–20% | The spread of what similar companies did next year, from their size, growth anchor and own growth volatility |
| Monte Carlo margin spread | The company's own margin volatility plus a quarter of the distance to the target | The spread of where similar companies' margins were five years later, plus a quarter of any distance between a user-set target and the default |

Unchanged:
- holding today's margin for FCF-positive companies;
- the linear fade to 2.5% terminal growth;
- the projection length (still set from the growth anchor; see below);
- the discount rate.

The growth anchor is still computed and shown as the company's recent growth: the slider caption, the reverse-DCF comparison and the revenue chart all show it. A user can still set any growth or margin; only the defaults moved.

The latest table (fitted on outcomes up to FY2025) predicts next year's growth as:

| Revenue | Next year's median growth |
|---|---|
| Under $250M | 3.2% + 0.45 × growth anchor |
| $250M–$1B | 3.2% + 0.38 × growth anchor |
| $1B–$10B | 2.9% + 0.26 × growth anchor |
| $10B and up | 2.5% + 0.20 × growth anchor |

So a $3B company that has been growing 40% a year gets a default of about 14%, not 40%. Larger companies revert harder. These lines have been stable: across the tables as of 2017 to 2025, the slopes for $1B–$10B companies range from 0.24 to 0.33.

## How the base rates are made

`python -m jobs.base_rates --fetch` downloads SEC's XBRL frames (one value per filer per calendar year) for every revenue, operating-cash-flow, capex and stock-based-compensation tag the parser reads, from 2009 on, about 250 requests. It builds each filer's annual history with the parser's own rules:
- the largest primary revenue tag;
- fallback revenue tags only where no primary tag has a value;
- FCF = operating cash flow − capex − stock-based compensation;
- the same fiscal-year convention as the backtest.

**Reference class.** Every company-year with a US business address and at least $100M of revenue: 37,273 growth observations and 21,526 margin observations from 11,119 filers. Companies that later stopped filing count for every year they filed.

**What's measured.**
- *Growth*: next year's revenue growth against the growth anchor, computed by `compute_growth_anchor` on up to 6 years of history, cut at gaps and at 3× revenue jumps as the parser cuts them. Moves beyond ±100% are left out, as in the backtest.
- *Margin*: the FCF margin five years later, measured as today's is: revenue-weighted over three years, clipped to [−60%, 70%].

**Fitting.**
- *The medians* are median regressions, one per size bucket. Growth is regressed on the growth anchor. Margin is regressed on today's margin, with separate slopes for positive and negative margins: a cash-burning company's margin moves most of the way to breakeven in five years, while a profitable company's stays close to where it is.
- *The spreads* are regressions of the 80th percentile of the absolute miss, on four inputs:
  - the company's own volatility;
  - how far its growth or margin is from zero;
  - size;
  - a constant.

  Dividing by 1.2816 turns that into the standard deviation of a normal draw whose P10–P90 holds 80% of outcomes if the past repeats.

**One table per year.** `base_rates.json` holds a table for each as-of year from 2017 to 2025. Each is fitted only on outcomes known by the end of that fiscal year: growth through year *t*, and margins whose five-year outcome ended by *t*. The backtest gives a forecast from fiscal year *t* the table as of *t − 1*. The app uses the latest. The file is committed, so the app and the backtest are reproducible. Refitting next year adds a table and leaves the others as they were.

## How the choices were tested

The protocol was set before any result was seen:
1. **Split.** The 300 evaluation companies were split with a fixed seed into a development half and a confirmation half (`python -m evaluation.backtest --half dev|confirm`).
2. **Pre-registered variants.** Three variants were compared on the development half only:
   - the projection length set from the new default growth instead of the growth anchor;
   - the base-rate margin applied to every company, not only to those that aren't FCF-positive;
   - neither.

   The rule: adopt a variant only if it lowered the mean error across the five horizons by at least 0.1 point.
3. **One confirmation run.** The chosen model was run once on the confirmation half.

On the development half, neither variant passed:
- projection length from the new growth: 8.58 vs. 8.59 points of revenue-growth error;
- the margin base rate for every company: 6.72 vs. 6.69 points of margin error, worse.

Both behaviours were left as they were.

**Development half** (150 companies). Revenue-growth mean absolute error, and the share of outcomes inside P10–P90:

| | 1 year | 3 years | 5 years |
|---|---|---|---|
| Before | 13.8 (65%) | 10.1 (61%) | 7.2 (53%) |
| **Base rates** | **12.0 (77%)** | **7.9 (76%)** | **6.2 (66%)** |
| Zero growth | 12.5 | 9.2 | 8.1 |

**Confirmation half** (the other 150, run once):

| | 1 year | 3 years | 5 years |
|---|---|---|---|
| Before | 17.2 (62%) | 11.3 (60%) | 7.6 (54%) |
| **Base rates** | **14.9 (73%)** | **8.6 (77%)** | **5.9 (68%)** |
| Zero growth | 15.4 | 9.9 | 7.8 |

The improvement carried over. On the confirmation half, margin bias at 3 to 5 years fell from +1.3 to +2.1 points to +0.1 to +0.2, and the 5-year margin band held 80% of outcomes (was 55%).

## Results on the whole universe

From [`backend/evaluation/results/summary.md`](../backend/evaluation/results/summary.md), which now reflects this model. The baseline's tables are in that file at commit `d7cda15`.

**Revenue growth**, mean / median absolute error in points:

| Forecast | 1 year | 3 years | 5 years |
|---|---|---|---|
| **Model, base rates** | **13.4 / 7.3** | **8.3 / 5.5** | **6.0 / 4.1** |
| Model before (baseline) | 15.5 / 8.1 | 10.7 / 6.4 | 7.4 / 4.5 |
| Zero growth | 13.9 / 7.9 | 9.5 / 6.7 | 7.9 / 6.3 |
| Historical CAGR | 14.5 / 7.9 | 10.2 / 6.5 | 8.5 / 5.2 |
| Last year's growth | 17.6 / 8.8 | 17.1 / 9.5 | 12.9 / 6.8 |

| Horizon | Bias | Inside P10–P90 (target 80%) | Below P10 (10%) | Above P90 (10%) | Interval score (was) |
|---|---:|---:|---:|---:|---:|
| 1 year | −2.2 | 75% (was 64%) | 10% | 15% | 79.3 (94.3) |
| 3 years | −3.0 | 77% (was 61%) | 4% | 19% | 44.8 (58.4) |
| 5 years | −3.3 | 67% (was 54%) | 6% | 27% | 32.9 (42.3) |

By growth anchor, 1 year out:

| Growth anchor | n | Mean abs. error (was) | Bias (was) | Zero-growth error | Inside P10–P90 (was) |
|---|---:|---:|---:|---:|---:|
| Below 5% | 772 | 15.0 (16.2) | −4.7 (−8.5) | 14.8 | 68% (62%) |
| 5–15% | 629 | 9.5 (10.3) | +0.1 (+4.2) | 10.6 | 82% (72%) |
| 15–30% | 194 | 14.1 (17.3) | −2.5 (+9.1) | 16.2 | 80% (61%) |
| 30% and above | 88 | 26.1 (41.9) | +4.3 (+33.7) | 25.1 | 76% (28%) |

**FCF margin**, mean / median absolute error in points:

| Forecast | 1 year | 3 years | 5 years |
|---|---|---|---|
| **Model, base rates** | **6.0 / 3.1** | **6.4 / 3.6** | **6.4 / 3.5** |
| Model before (baseline) | 6.0 / 3.1 | 6.8 / 4.0 | 7.5 / 3.9 |
| Last year's margin | 6.3 / 3.2 | 7.7 / 4.2 | 7.7 / 3.7 |

Companies that aren't FCF-positive (the base-rate target): mean error and bias, in points:

| | 1 year | 3 years | 5 years |
|---|---|---|---|
| Base-rate target | 10.8, −0.9 | 11.0, +1.7 | 12.0, +3.0 |
| Generic 15% (baseline) | 10.9, +1.8 | 14.0, +9.8 | 19.3, +16.8 |
| Last year's margin | 12.1 | 15.5 | 16.8 |

The margin band now holds 24%, 51% and 73% of outcomes at 1, 3 and 5 years (was 17%, 37%, 50%). It is still a band for the steady-state margin, not next year's: it doesn't model year-to-year swings in cash flow.

## What it does to valuations

Defaults for fast growers are much more conservative. On the recorded filings the tests use, with synthetic market data, the base-case value per share moved:

| Company | Recent growth (anchor) | Default growth: before → now | Value per share: before → now |
|---|---:|---:|---:|
| NVIDIA | 78% | 78% → 18% | 438 → 62 |
| Datadog | 30% | 30% → 11% | 33.0 → 21.7 |
| Microsoft | 16% | 16% → 5.7% | 221 → 164 |
| Apple | 9.6% | 9.6% → 4.4% | 119 → 107 |
| Walmart | 5.0% | 5.0% → 3.5% | 28.0 → 26.8 |

This is the trade-off a base rate makes. On average, a company growing 78% grew about 18% the next year, and the backtest shows the shrunk default is far more accurate across many companies. A company that really is an outlier, as NVIDIA was, gets marked down hard. The default isn't a view on any one company. The reverse DCF still shows the growth the price implies next to the company's recent growth, and the slider sets any other view. Information that can tell an outlier from the typical case (analyst revisions, sentiment) is exactly what Phase 4's channel B is meant to add on top of this prior, and it now has to beat it. The market multiple did: NVIDIA's default rose from 18.0% to 21.4% ([sentiment.md](sentiment.md)).

## Limitations

- **Growth is now under-forecast by about 3 points a year at 3 to 5 years.** Paths still fade to the 2.5% terminal rate by the end of the window. Realized nominal growth in 2019–2025, a period with high inflation, stayed higher. Companies growing under 5% were under-forecast most (−4.7 points at 1 year, −6.0 at 3). The fade target is a candidate for the regime channel (channel A); it wasn't changed here, because one high-inflation period isn't enough to set it.
- **The fastest growers are still slightly harder to forecast than "no growth"** at 1 year (26.1 vs. 25.1 points). Next to the baseline's 41.9, that is a large gain.
- **Restated values in the reference class.** Frames hold each value as last reported, so a restated figure replaces the original. The evaluation companies' own forecasts and outcomes stay as first published, so the backtest's scores are unaffected. The tables themselves may carry a small amount of hindsight.
- **No industry split.** Frames carry no industry code, so banks, insurers and REITs are in the reference class, and the margin base rate is conditioned on size and today's margin rather than industry. The roadmap planned an industry base rate. Size and margin already remove the bias. Industry would need each filer's submissions record (thousands of requests), and can be added if a later backtest shows it helps.
- **Survivorship in outcomes.** A company that stops filing before its outcome year has no outcome, in the reference class and in the backtest alike.
- **The confirmation half is now used.** Later changes can't claim it as untouched data. They should be judged on new fiscal years as they're filed, or on a new universe drawn by the same rule.

## Reproducing

From `backend/`:

```bash
python -m jobs.base_rates --fetch
```

This downloads the frames into `data/frames/` (about 15 MB, not committed) and rewrites `base_rates.json`. Then:

```bash
python -m evaluation.backtest --half dev
```

```bash
python -m evaluation.backtest
```

The first scores the development half only; the second rewrites `evaluation/results/` for the whole universe. With the committed `base_rates.json`, the backtest's results are byte-identical. Refitting from frames downloaded on a later date can change the recent tables slightly, because late filers and restatements are added to SEC's frames over time.

Tests: `tests/test_base_rates.py` checks:
- the panel follows the parser's tag rules;
- a table never sees outcomes after its year;
- the committed tables are plausible;
- a company that isn't FCF-positive gets the base-rate margin.

`tests/test_backtest.py` checks that every forecast uses the table as of the year before its origin.
