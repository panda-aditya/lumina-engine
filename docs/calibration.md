# Market calibration

Does the model value companies at about what the market does, on average?

The discount rate uses the market's own implied equity risk premium: Damodaran's, the return that makes the S&P 500's price equal the value of its expected cash flows. A model consistent with that premium should value a broad set of companies near their market value on average. Single companies can differ a lot, and showing that disagreement is the point of the tool. But a median far from 1 would mean the model's other assumptions (growth, margins, the terminal value) are systematically harsher or kinder than the market's.

`python -m evaluation.calibration` runs the check and writes [`backend/evaluation/results/calibration.json`](../backend/evaluation/results/calibration.json).

## Method

For each of the 300 evaluation companies ([evaluation-baseline.md](evaluation-baseline.md): sampled from 2018's US non-financial filers with at least $1B of revenue, including those since acquired or delisted), and each fiscal year t from 2018 on:

1. **Market value.** The public float on the cover of the FY t+1 10-K: the market value of the shares held by non-affiliates at the end of FY t+1's second quarter, about six months after FY t ends. A float filed with a scaling mistake (`base_rates.believable_float`) isn't used.
2. **The model's value on that date.** The app's own valuation (`valuation_service.build_valuation`) at default assumptions, from the FY t 10-K as first filed (it must have been filed by that date), the 10-year Treasury yield that day, Damodaran's implied premium published that month, and the base-rate tables as of FY t−1. Beta is 1.0 for every company: no free source has their price histories.
3. **The ratio** of the model's equity value to that market value.

The public float leaves out shares held by insiders and parent companies, so it understates the market value, and the ratio overstates the model's value by that much: by 11% for a company whose insiders hold 10%.

The check was run on the model with and without the terminal value's release of growth spending ([architecture.md](architecture.md#request-flow), step 8), the change it was built to test.

## Results

1,500 company-years from 268 companies.

| | Without the release | With the release |
|---|---:|---:|
| Median ratio | 1.09 | 1.31 |
| Middle half | 0.40–2.54 | 0.60–2.89 |
| Within ½× to 2× | 39.8% | 42.2% |
| Below ½× | 28.5% | 21.3% |
| Total model value ÷ total market value | 0.94 | 1.02 |

**By how much of its revenue the company spends on growth** (after-tax operating margin − FCF margin; "none" includes companies without operating profit or revenue growth):

| Reinvestment | Company-years | Without | With |
|---|---:|---:|---:|
| None | 860 | 1.36 | 1.36 |
| 0–2% | 258 | 1.31 | 1.44 |
| 2–5% | 202 | 0.88 | 1.36 |
| 5–10% | 86 | 0.50 | 1.19 |
| Over 10% | 94 | 0.00 | 0.60 |

Without the release, the more a company spent on growth, the lower the model valued it against the market, down to a median of zero for the heaviest spenders. Holding today's FCF margin forever charges the spending of a fast-growing company to a future in which it grows at 2.5%. With the release, the first four groups are within 0.2 of each other. The heaviest spenders are still at 0.60: the market prices them for growth that the default, the median of similar companies, doesn't assume.

**By fiscal year** (the market value is from about six months after the year ends):

| Fiscal year | Company-years | Without | With |
|---|---:|---:|---:|
| 2018 | 243 | 1.02 | 1.32 |
| 2019 | 191 | 2.15 | 2.75 |
| 2020 | 233 | 1.64 | 1.83 |
| 2021 | 214 | 1.22 | 1.32 |
| 2022 | 206 | 0.88 | 1.10 |
| 2023 | 198 | 0.87 | 1.15 |
| 2024 | 190 | 0.83 | 1.00 |
| 2025 | 25 | 0.63 | 0.75 |

The ratio follows interest rates. Fiscal 2019 and 2020 are valued at mid-2020 and mid-2021, when the 10-year Treasury yield was 0.6–1.6%: a DCF at those rates values everything richly. From 2022, at yields of 3–4.5%, the median is about 1. Fiscal 2025 has only the 25 companies whose FY2026 10-K is out.

## What it shows

- **The model is about level with the market on average.** Total model value is 1.02 times total market value, and the median ratio from 2022 on is 1.0–1.15, partly from the float's leaving out insiders. Terminal growth stays at 2.5%: nothing here calls for moving it.
- **The release removes a bias against companies that invest to grow.** It is kept in the app.
- **Single companies differ a lot.** Only 42% are within half to double their market value. That is what a DCF with base-rate defaults does: it values a company at what similar companies went on to do, and the market often disagrees. The reverse DCF shows by how much.
- **It doesn't show who is right.** Whether the model's disagreements with the market predict returns hasn't been tested. The return model of [Phase 5](sentiment.md#phase-5-a-12-month-return-model), on simpler inputs from SEC data, found no skill.

The ten companies on the live site are mostly valued well below their prices (December 2026: Apple at 40% of its price, Amazon 14%, Datadog 13%, Nike 105%). They are among the market's most richly valued, and the headline line shows the revenue growth their prices need for 10 years against what the model assumes.
