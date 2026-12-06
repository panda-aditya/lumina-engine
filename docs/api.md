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
  "n_trials": 5000
}
```

| Field | Range | Default | Meaning |
|---|---|---|---|
| `cik` | digits, ≤ 10 | resolved from the ticker | Override only if auto-resolution picks the wrong entity. |
| `near_term_growth` | −0.5 – 1.5 | the base rate: median next-year growth of companies of the same size and recent (recency-weighted) growth | Year-1 growth; fades linearly to `terminal_growth` by the last explicit year. |
| `target_fcf_margin` | −0.5 – 0.8 | current FCF margin (last 3 FYs, revenue-weighted); if not FCF-positive, the base rate for its size and margin | FCF margin reached in the last explicit year, moving linearly from today's. |
| `terminal_growth` | −0.01 – 0.05 | 0.025 | Perpetual growth after the explicit window. Must be at least 1 point below WACC. |
| `projection_years` | 3 – 15 | 10 if growth ≥ 30%, 7 if ≥ 15%, else 5 | Explicit forecast length. |
| `treat_sbc_as_expense` | bool | `true` | Deduct stock-based compensation from free cash flow. |
| `n_trials` | 100 – 20,000 | 5000 | Monte Carlo trials. |

API keys can't be passed in the request. They're read only from the backend's environment, so one caller can't poison the shared cache with a bad key. Unknown fields are ignored.

### Response body

Example: Datadog from its recorded SEC filings, with a synthetic $140 price and 1.10 beta (abridged where marked).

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
    "near_term_growth": 0.11, "near_term_growth_source": "base_rate",
    "target_fcf_margin": 0.05875, "target_fcf_margin_source": "current",
    "terminal_growth": 0.025,
    "projection_years": 10, "projection_years_source": "adaptive",
    "treat_sbc_as_expense": true, "n_trials": 5000
  },
  "company_defaults": {
    "near_term_growth": 0.11, "target_fcf_margin": 0.05875,
    "target_fcf_margin_source": "current", "projection_years": 10
  },
  "wacc": {
    "wacc": 0.1014, "cost_of_equity": 0.1025,
    "cost_of_debt_pre_tax": 0.057, "cost_of_debt_after_tax": 0.04503,
    "risk_free_rate": 0.042, "beta": 1.1, "reported_beta": 1.1,
    "equity_risk_premium": 0.055, "debt_weight": 0.01844, "equity_weight": 0.9816
  },
  "metrics": {
    "recent_revenue_growth": 0.2768, "historical_revenue_cagr": 0.4153,
    "growth_anchor": 0.3041, "growth_volatility": 0.2,
    "current_fcf_margin": 0.05875, "fcf_basis": "cfo_capex_sbc", "rule_of_40": 33.55
  },
  "base_case_value_per_share": 21.69,
  "implied_margin_of_safety": -0.845,
  "fan_chart": [
    { "percentile": "P10", "value_per_share": 11.87 },
    { "percentile": "P25", "value_per_share": 14.14 },
    { "percentile": "P50", "value_per_share": 19.53 },
    { "percentile": "P75", "value_per_share": 30.31 },
    { "percentile": "P90", "value_per_share": 48.84 }
  ],
  "monte_carlo": {
    "n_trials": 5000, "n_valid": 5000,
    "growth_sd": 0.2495, "margin_sd": 0.05479, "beta_sd": 0.15, "terminal_growth_sd": 0.005
  },
  "pipeline": {
    "base_revenue": 3427158000, "base_fiscal_year": 2025,
    "final_year_revenue": 6563722348, "starting_fcf_margin": 0.05875,
    "final_year_fcf": 385597355, "projection_years": 10,
    "pv_fcf": 1920895215, "terminal_value": 5170558059, "pv_terminal": 1967565073,
    "terminal_value_share": 0.506, "enterprise_value": 3888460289,
    "cash_and_investments": 5233587000, "total_debt": 986595000, "minority_interest": 0.0,
    "balance_sheet_as_of": "2026-09-30", "equity_value": 8135452289,
    "diluted_shares": 375014000, "shares_source": "sec_diluted", "shares_as_of": "2026-09-30"
  },
  "cross_check": {
    "gordon_growth_value_per_share": 21.69,
    "exit_multiple_value_per_share": 56.41, "exit_multiple_assumed": 6.0,
    "current_market_enterprise_value": 48254968000,
    "current_market_ev_revenue_multiple": 14.08
  },
  "market_expectations": { "implied_near_term_growth": 0.8398, "implied_target_margin": 0.9367 },
  "historical_financials": {
    "fiscal_years": [2024, 2025], "period_ends": ["2024-12-31", "2025-12-31"],
    "revenue": [2684275000, 3427158000], "operating_income": [54284000, -44373000],
    "free_cash_flow": [204767000, 164046000], "fcf_margin": [0.07628, 0.04787],
    "historical_revenue_cagr": 0.4153
  },
  "trajectory": [
    { "year_label": "2020", "revenue": 603466000, "free_cash_flow": 8834000, "is_projected": false },
    "…",
    { "year_label": "2035E", "revenue": 6563722348, "free_cash_flow": 385597355, "is_projected": true }
  ],
  "sensitivity_grid": [
    { "wacc": 0.08144, "terminal_growth": 0.015, "value_per_share": 23.67 },
    "… up to 25 cells"
  ],
  "sensitivities": { "near_term_growth": 40.9, "target_fcf_margin": 134.8, "terminal_growth": 106.9 },
  "data_warnings": []
}
```

### Field notes

- **`assumptions` vs. `company_defaults`.** `assumptions` holds what this response was computed with. `company_defaults` holds what each assumption defaults to for this company. Sources: `user`; `base_rate` (near-term growth always; the target margin when the company isn't FCF-positive; see [base-rates.md](base-rates.md)); `current` (today's FCF margin); `adaptive` (projection years); `default`.
- **`implied_margin_of_safety`** = (`base_case_value_per_share` − price) / price. It is measured from the headline value, not from the Monte Carlo median.
- **`fan_chart`** percentiles are `"P10"` … `"P90"` (upper-case). `monte_carlo` reports the spread of each randomized input.
- **`pipeline`** is the whole calculation: revenue → FCF → PV of the forecast + PV of the terminal value = enterprise value → + cash and marketable securities − debt − minority interest = equity value → ÷ diluted shares. `shares_source` is `sec_diluted` (latest 10-K/10-Q diluted weighted average), `sec_cover_page` (after a likely split) or `market_data` (when the market's count differs from the filing by more than a split-sized factor).
- **`cross_check.current_market_enterprise_value`** = market cap + debt + minority interest − cash and investments.
- **`market_expectations`** is the reverse DCF. `implied_near_term_growth` is the year-1 growth (fading like the base case) at which value equals the price, holding the margin at its applied value. `implied_target_margin` is the margin at which value equals the price, holding growth. Each is `null` when no value in range reproduces the price.
- **`historical_financials.free_cash_flow`**: operating cash flow − capex − SBC (or without SBC, per the request); after-tax operating income when cash flows aren't reported; `null` when neither is. `metrics.fcf_basis` names the method used for the latest year.
- **`sensitivity_grid`**: WACC ± 2 points × terminal growth ± 1 point. Cells where WACC is less than 1 point above terminal growth are omitted.
- **`sensitivities`**: d(value per share)/d(assumption), per 1.0 of the assumption (divide by 100 for one percentage point). The dashboard uses them for its instant slider preview.
- **`data_warnings`**: caveats found in the data, e.g. a truncated revenue history, a likely stock split, a clipped beta, a base-rate margin default, or a price that couldn't be refreshed (the stored price is used, and its date given).

### Errors

| Status | When | `detail` |
|---|---|---|
| 404 | The ticker isn't in SEC's ticker map | `"Unknown ticker 'XYZ'. Check the symbol, or pass its SEC CIK in the request as 'cik'."` |
| 422 | Invalid ticker format or request field (FastAPI validation: `detail` is a list) | e.g. `[{"loc": ["body", "terminal_growth"], "msg": "…"}]` |
| 422 | Data can't support a valuation: no revenue, no price, no share count, or terminal growth within 1 point of WACC | a sentence explaining which |
| 502 | Unexpected failure while loading data (vendor failures normally fall back to stored or demo data instead) | `"Failed to fetch external data. Try again shortly."` Details are logged server-side with API keys redacted. |

### Stored data and demo data

Data is served from the store when it's there. A failed refresh (rate limit, outage) keeps serving the stored data and adds a `data_warnings` note. A source falls back to clearly flagged demo data only when nothing was ever stored for it and the fetch fails. `demo_mode` says which, and why: `no_api_key`, `rate_limited`, `invalid_response` or `request_failed` for market data; `fetch_failed` or `no_usable_facts` for SEC financials. If only one of financials and market data is demo, both switch to the same fictional company ("Demo SaaS Co."), so real filings are never divided by a fictional share count or compared with a fictional price. The reason that triggered the switch is reported on both flags.
