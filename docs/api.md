# API Reference

The FastAPI backend documents itself at `/docs` (Swagger) and `/redoc` once it's running, and that is the source of truth. The schemas below come from `backend/schemas.py`. If this page and a running server ever disagree, trust the server.

Base URL (local dev): `http://localhost:8000`

---

## `GET /api/health`

Liveness check.

```json
{ "status": "ok" }
```

---

## `GET /api/config`

Whether server-side API keys are configured. Booleans only; key values are never returned.

```json
{ "alpha_vantage_configured": true, "fred_configured": false }
```

`fred_configured` is about the optional FRED key only. Without one, FRED's public CSV is used, so Treasury yields and regime series are live either way. When `alpha_vantage_configured` is `false`, the dashboard offers a field for the visitor's own key (below).

---

## `GET /api/data/status`

What the point-in-time store holds and how it's kept fresh. Useful to check the ingestion job. Example (abridged):

```json
{
  "scheduler_enabled": true,
  "next_scheduled_run": "2026-12-05T22:30:00Z",
  "refresh_on_request": false,
  "counts": { "tickers": 10341, "companies": 7, "sec_facts": 22225, "market_snapshots": 7, "macro_observations": 6480 },
  "risk_free_rate_date": "2026-12-03",
  "alpha_vantage_calls_today": 14,
  "alpha_vantage_daily_limit": 25,
  "recent_runs": [
    { "job": "market", "status": "ok", "started_at": "2026-12-04T22:30:01Z", "finished_at": "2026-12-04T22:30:16Z",
      "items_ok": 7, "items_failed": 0, "detail": null },
    "…"
  ]
}
```

`recent_runs` lists the latest runs of each job (`ticker_map`, `sec`, `market`, `macro`). `status` is `ok`, `partial` (some items failed) or `failed`; `detail` holds a note (e.g. `stopped: rate_limited (3 tickers left)`) and the first few errors.

---

## `POST /api/valuation/{ticker}`

Runs the valuation for a ticker. The dashboard calls it on load and again after every (debounced) assumption change. Data comes from the point-in-time store, so repeat calls only re-run the model (a few milliseconds).

**Path parameter:** `ticker`: 1–10 letters, digits, `.` or `-`; case-insensitive.

### Request body

Every field is optional. Leave an assumption `null` to use the company-specific default derived from its own filings; the response reports the value used and where it came from.

```json
{
  "cik": null,
  "near_term_growth": null,
  "target_fcf_margin": null,
  "terminal_growth": 0.025,
  "projection_years": null,
  "treat_sbc_as_expense": true,
  "n_trials": 5000,
  "sentiment_mode": "apply"
}
```

| Field | Range | Default | Meaning |
|---|---|---|---|
| `cik` | digits, ≤ 10 | resolved from the ticker | Override only if auto-resolution picks the wrong entity. |
| `near_term_growth` | −0.5 – 1.5 | the base rate: median next-year growth of companies of the same size, recent (recency-weighted) growth and, in `apply` mode, market multiple | Year-1 growth; fades linearly to `terminal_growth` by the last explicit year. |
| `target_fcf_margin` | −0.5 – 0.8 | current FCF margin (last 3 FYs, revenue-weighted); if not FCF-positive, the base rate for its size and margin | FCF margin reached in the last explicit year, moving linearly from today's. |
| `terminal_growth` | −0.01 – 0.05 | 0.025 | Perpetual growth after the explicit window. Must be at least 1 point below WACC. |
| `projection_years` | 3 – 15 | 10 if growth ≥ 30%, 7 if ≥ 15%, else 5 | Explicit forecast length. |
| `treat_sbc_as_expense` | bool | `true` | Deduct stock-based compensation from free cash flow. |
| `n_trials` | 100 – 20,000 | 5000 | Monte Carlo trials. |
| `sentiment_mode` | `"apply"`, `"inform"` | `"apply"` | `apply`: the market multiple (public float ÷ revenue) sets the default near-term growth, and the market's implied equity risk premium sets the discount rate. `inform`: both are reported in `market_signals` but change nothing (the premium is the fixed 5.5%). A `near_term_growth` you set wins either way. See [sentiment.md](sentiment.md). |

Unknown fields are ignored. API keys can't go in the body.

**Optional header `X-Alpha-Vantage-Key`.** A visitor's own Alpha Vantage key, used when the server has none, or its daily budget is spent:
- It's used only for this request's market-data call. It is never stored, logged or cached; the quote it fetches is stored like any other.
- It must be 8–64 letters and digits. Anything else gets a 422 that doesn't repeat the value.
- A key in the body or the URL is not accepted, so it can't end up in access logs.

Server-side keys, when configured, are used first. CORS allows the header for `FRONTEND_ORIGINS`.

### Response body

Example: Datadog from its recorded SEC filings (public float from its FY2025 10-K), with a synthetic $140 price and a measured beta of 1.10, and the regime readings of 3–4 December 2026, from a store that doesn't yet hold Damodaran's implied premium, so the fixed 5.5% applies (abridged where marked). In `apply` mode with the premium published on 1 December 2026 (3.97%, nowcast 3.94% on 3 December), WACC would be 8.33% and the value $27.12.

```json
{
  "ticker": "DDOG",
  "company_name": "Datadog, Inc.",
  "company_current_price": 140.0,
  "price_as_of_date": "2026-12-04",
  "demo_mode": {
    "financials": false, "market_data": false, "risk_free_rate": false,
    "market_data_reason": null, "financials_reason": null
  },
  "assumptions": {
    "near_term_growth": 0.1457, "near_term_growth_source": "base_rate",
    "target_fcf_margin": 0.05875, "target_fcf_margin_source": "current",
    "terminal_growth": 0.025,
    "projection_years": 10, "projection_years_source": "adaptive",
    "treat_sbc_as_expense": true, "n_trials": 5000
  },
  "company_defaults": {
    "near_term_growth": 0.1457, "target_fcf_margin": 0.05875,
    "target_fcf_margin_source": "current", "projection_years": 10
  },
  "wacc": {
    "wacc": 0.09966, "cost_of_equity": 0.1007,
    "cost_of_debt_pre_tax": 0.057, "cost_of_debt_after_tax": 0.04503,
    "risk_free_rate": 0.042, "beta": 1.067, "reported_beta": 1.1,
    "equity_risk_premium": 0.055, "debt_weight": 0.01844, "equity_weight": 0.9816
  },
  "metrics": {
    "recent_revenue_growth": 0.2768, "historical_revenue_cagr": 0.4153,
    "growth_anchor": 0.3041, "growth_volatility": 0.2,
    "current_fcf_margin": 0.05875, "fcf_basis": "cfo_capex_sbc", "rule_of_40": 33.55
  },
  "base_case_value_per_share": 23.55,
  "implied_margin_of_safety": -0.8318,
  "fan_chart": [
    { "percentile": "P10", "value_per_share": 11.82 },
    { "percentile": "P25", "value_per_share": 14.57 },
    { "percentile": "P50", "value_per_share": 21.0 },
    { "percentile": "P75", "value_per_share": 33.7 },
    { "percentile": "P90", "value_per_share": 55.39 }
  ],
  "monte_carlo": {
    "n_trials": 5000, "n_valid": 5000,
    "growth_sd": 0.2495, "margin_sd": 0.05479, "beta_sd": 0.15, "terminal_growth_sd": 0.005
  },
  "pipeline": {
    "base_revenue": 3427158000, "base_fiscal_year": 2025,
    "final_year_revenue": 7725136591, "starting_fcf_margin": 0.05875,
    "final_year_fcf": 453826667, "projection_years": 10,
    "pv_fcf": 2173581295,
    "terminal_fcf_margin": 0.05875, "reinvestment": 0.0, "reinvestment_growth": 0.0,
    "terminal_value": 6230672688, "pv_terminal": 2409665720,
    "terminal_value_share": 0.5258, "enterprise_value": 4583247015,
    "cash_and_investments": 5233587000, "total_debt": 986595000, "minority_interest": 0.0,
    "balance_sheet_as_of": "2026-09-30", "equity_value": 8830239015,
    "diluted_shares": 375014000, "shares_source": "sec_diluted", "shares_as_of": "2026-09-30"
  },
  "cross_check": {
    "gordon_growth_value_per_share": 23.55,
    "exit_multiple_value_per_share": 64.92, "exit_multiple_assumed": 6.0,
    "current_market_enterprise_value": 48254968000,
    "current_market_ev_revenue_multiple": 14.08
  },
  "market_expectations": {
    "window_years": 10, "implied_near_term_growth": 0.83,
    "implied_revenue_growth": 0.4039, "model_revenue_growth": 0.08467, "implied_target_margin": 0.7771
  },
  "historical_financials": {
    "fiscal_years": [2024, 2025], "period_ends": ["2024-12-31", "2025-12-31"],
    "revenue": [2684275000, 3427158000], "operating_income": [54284000, -44373000],
    "free_cash_flow": [204767000, 164046000], "fcf_margin": [0.07628, 0.04787],
    "historical_revenue_cagr": 0.4153
  },
  "trajectory": [
    { "year_label": "2020", "revenue": 603466000, "free_cash_flow": 8834000, "is_projected": false },
    "…",
    { "year_label": "2035E", "revenue": 7725136591, "free_cash_flow": 453826667, "is_projected": true }
  ],
  "sensitivity_grid": [
    { "wacc": 0.07966, "terminal_growth": 0.015, "value_per_share": 25.98 },
    "… up to 25 cells"
  ],
  "sensitivities": {
    "near_term_growth": 47.7, "target_fcf_margin": 162.1, "terminal_growth": 132.1,
    "equity_risk_premium": -178.3
  },
  "market_signals": {
    "mode": "apply", "applied": true, "float_ignored": false,
    "public_float": 43000000000, "public_float_as_of": "2025-06-30", "float_to_revenue": 12.547,
    "growth_without_market": 0.11, "growth_with_market": 0.1457,
    "equity_risk_premium": {
      "constant": 0.055, "published": null, "published_as_of": null,
      "nowcast": null, "as_of": null, "applied": false
    },
    "regime": [
      { "series": "BAA10Y", "label": "Corporate credit spread (Baa over 10-year Treasury)", "unit": "pp",
        "value": 1.52, "as_of": "2026-12-03", "percentile": 0.042, "reading": "tight" },
      { "series": "VIXCLS", "label": "Expected stock-market volatility (VIX)", "unit": "index",
        "value": 18.46, "as_of": "2026-12-03", "percentile": 0.591, "reading": "normal" },
      { "series": "T10Y2Y", "label": "Yield curve (10-year minus 2-year Treasury)", "unit": "pp",
        "value": 0.22, "as_of": "2026-12-04", "percentile": 0.202, "reading": "normal" }
    ]
  },
  "data_warnings": []
}
```

### Field notes

- **`assumptions` vs. `company_defaults`.** `assumptions` holds what this response was computed with. `company_defaults` holds what each assumption defaults to for this company. Sources: `user`; `base_rate` (near-term growth always; the target margin when the company isn't FCF-positive; see [base-rates.md](base-rates.md)); `current` (today's FCF margin); `adaptive` (projection years); `default`.
- **`base_case_value_per_share`** is never below zero. When the projected cash flows, net of debt, are worth less than nothing, `pipeline.equity_value` is negative, the value per share (and every fan-chart percentile and grid cell below zero) is 0, and `data_warnings` says why.
- **`implied_margin_of_safety`** = (`base_case_value_per_share` − price) / price. It is measured from the headline value, not from the Monte Carlo median.
- **`wacc.beta`** is the beta in the cost of equity: Blume's adjusted beta, 0.67 × the measured beta + 0.33, then bounded to [0.3, 3.0]. `reported_beta` is the measured one (the slope of five years of monthly returns on the S&P 500's).
- **`fan_chart`** percentiles are `"P10"` … `"P90"` (upper-case). `monte_carlo` reports the spread of each randomized input.
- **`pipeline`** is the whole calculation: revenue → FCF → PV of the forecast + PV of the terminal value = enterprise value → + cash and marketable securities − debt − minority interest = equity value → ÷ diluted shares. The terminal value's FCF margin, `terminal_fcf_margin`, is the final year's plus the growth spending that growth at the terminal rate no longer needs: `reinvestment` (after-tax operating margin − FCF margin, both over the last three years) × (1 − terminal growth ÷ `reinvestment_growth`, the revenue growth that spending funded). Both are 0 for a company without operating profit or revenue growth. `shares_source` is `sec_diluted` (latest 10-K/10-Q diluted weighted average), `sec_cover_page` (after a likely split) or `market_data` (when the market's count differs from the filing by more than a split-sized factor).
- **`cross_check.current_market_enterprise_value`** = market cap + debt + minority interest − cash and investments.
- **`market_expectations`** is the reverse DCF, solved over `window_years`: the forecast length, or 10 years if that is longer, so that a price assuming long growth isn't read as growth that must all happen in five. `implied_near_term_growth` is the year-1 growth (fading to terminal growth over the window) at which value equals the price, holding the margin at its applied value; `implied_revenue_growth` is the average a year over the window on that path, and `model_revenue_growth` the base case's average over the same window. `implied_target_margin` is the margin by the end of the window at which value equals the price, holding growth. Each implied figure is `null` when no value in range reproduces the price.
- **`historical_financials.free_cash_flow`**: operating cash flow − capex − SBC (or without SBC, per the request); after-tax operating income when cash flows aren't reported; `null` when neither is. `metrics.fcf_basis` names the method used for the latest year.
- **`sensitivity_grid`**: WACC ± 2 points × terminal growth ± 1 point. Cells where WACC is less than 1 point above terminal growth are omitted.
- **`sensitivities`**: d(value per share)/d(assumption), per 1.0 of the assumption (divide by 100 for one percentage point). The dashboard uses them for its instant slider preview. `equity_risk_premium` is the local slope with respect to the premium; the static site uses it to preview switching `sentiment_mode`. Value is convex in the premium, so it is accurate for small changes only.
- **`market_signals`** is what the market says, next to what the filings say ([sentiment.md](sentiment.md)):
  - `public_float` is the market value of non-affiliates' shares, from the latest 10-K's cover page, as of `public_float_as_of`. It's `null` when the 10-K doesn't report one, or it is more than 400 days older than the latest fiscal year end.
  - `float_to_revenue` is that float ÷ the latest annual revenue.
  - `growth_without_market` is the base-rate growth from size and recent growth alone; `growth_with_market` adds the market multiple (`null` without a float, or when the float isn't used).
  - `float_ignored` is true when the 10-K's float isn't used: it is more than 300 times the largest annual revenue in `historical_financials`, or more than $10 trillion. That is almost always a value filed a thousand or a million times too large (Mister Car Wash reported $1.38 trillion in 2021, on $758M of revenue); a company with little revenue, such as an early-stage biotech, can also have a real float that high. `public_float` and `float_to_revenue` still show the value as filed, and `data_warnings` says why it was set aside.
  - `applied` is true when the multiple set the default, that is, in `apply` mode with a float that is used. Whether it set the growth used also depends on `assumptions.near_term_growth_source` being `base_rate`.
  - `equity_risk_premium`: `published` is Damodaran's latest implied premium for the S&P 500 (dated `published_as_of`, the first of a month); `nowcast` moves it by the changes in credit spread, 10-year yield and VIX since then (to `as_of`, the latest of those readings); `constant` is the fixed 5.5%. `applied` is true when the nowcast is the premium in `wacc.equity_risk_premium` (`apply` mode). `published` and `nowcast` are `null` when no premium is stored or the latest is more than 100 days old; then the constant is used. For example, in `apply` mode on 6 December 2026: `{"constant": 0.055, "published": 0.0397, "published_as_of": "2026-12-01", "nowcast": 0.03938, "as_of": "2026-12-03", "applied": true}`.
  - `regime` holds credit spread, VIX and yield curve: the latest value, its percentile among daily values since 2009, and a reading. The reading is "tight", "calm" or "flat or inverted" below the 20th percentile, "wide", "fearful" or "steep" above the 80th, and "inverted" for a negative yield curve. These readings are context only: they made forecasts worse in testing, so they never change the valuation. The list is empty when the store has no regime data.
- **`data_warnings`**: caveats found in the data, e.g. a truncated revenue history, a likely stock split, a clipped beta, a base-rate margin default, a public float set aside as a likely scaling mistake, or a price that couldn't be refreshed (the stored price is used, and its date given).

### Errors

| Status | When | `detail` |
|---|---|---|
| 404 | The ticker isn't in SEC's ticker map | `"Unknown ticker 'XYZ'. Check the symbol, or pass its SEC CIK in the request as 'cik'."` |
| 422 | Invalid ticker format or request field (FastAPI validation: `detail` is a list) | e.g. `[{"loc": ["body", "terminal_growth"], "msg": "…"}]` |
| 422 | `X-Alpha-Vantage-Key` isn't 8–64 letters and digits | `"The X-Alpha-Vantage-Key header isn't a valid key."` |
| 422 | Data can't support a valuation: no revenue, no price, no share count, or terminal growth within 1 point of WACC | a sentence explaining which |
| 502 | Unexpected failure while loading data (vendor failures normally fall back to stored or demo data instead) | `"Failed to fetch external data. Try again shortly."` Details are logged server-side with API keys redacted. |

### Stored data and demo data

Data is served from the store when it's there. A failed refresh (rate limit, outage) keeps serving the stored data and adds a `data_warnings` note. A source falls back to clearly flagged demo data only when nothing was ever stored for it and the fetch fails. `demo_mode` says which, and why: `no_api_key`, `rate_limited`, `premium_endpoint`, `invalid_response` or `request_failed` for market data; `fetch_failed` or `no_usable_facts` for SEC financials. If only one of financials and market data is demo, both switch to the same fictional company ("Demo SaaS Co."), so real filings are never divided by a fictional share count or compared with a fictional price. The reason that triggered the switch is reported on both flags.
