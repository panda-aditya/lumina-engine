# API Reference

The FastAPI backend self-documents at `/docs` (Swagger) and `/redoc` once running — that's always the live source of truth. The schemas below were read directly from `main.py`'s Pydantic models, so they should match, but if this file and a running server ever disagree, trust the server.

Base URL (local dev): `http://localhost:8000`

---

## `GET /api/health`

Basic liveness check.

**Response**
```json
{ "status": "ok" }
```

---

## `GET /api/config`

Reports whether server-side API keys are configured. Never returns the key values — this is what the dashboard's data-source indicator reads.

**Response**
```json
{
  "alpha_vantage_configured": true,
  "fred_configured": false
}
```

---

## `POST /api/valuation/{ticker}`

Computes (or recomputes) the full valuation pipeline for a ticker. Called on initial dashboard load and again on every `ControlPanel` slider adjustment. External data is cached; only the vectorized valuation math re-runs on each call.

**Path parameter:** `ticker` (string, case-insensitive — normalized to uppercase)

**Request body** (`ValuationRequest` — all fields optional, defaults shown):
```json
{
  "cik": null,
  "alpha_vantage_key": null,
  "fred_api_key": null,
  "sec_user_agent": null,
  "target_fcf_margin": 0.25,
  "gross_churn_annual": 0.07,
  "terminal_growth": 0.03,
  "expansion_revenue_annual": 0.17,
  "new_logo_growth_rate_annual": 0.18,
  "cac": 14000,
  "arpu_annual": 38000,
  "gross_margin": 0.80,
  "n_trials": 5000,
  "projection_months": 60
}
```
- `cik` — SEC 10-digit CIK. Leave unset; the backend auto-resolves it from the ticker. Pass it only to override auto-resolution.
- `alpha_vantage_key` / `fred_api_key` / `sec_user_agent` — per-request overrides. Leave unset in normal use; the backend falls back to its own `.env` configuration.
- The remaining fields map directly to dashboard controls (three are exposed as sliders: `target_fcf_margin`, `gross_churn_annual`, `terminal_growth`); the rest have sane defaults and are validated (e.g. `n_trials` must be 100–20,000).

**Response body** (`ValuationResponse`, abridged — see full field list below):
```json
{
  "ticker": "DDOG",
  "company_current_price": 118.50,
  "price_as_of_date": "2026-07-10",
  "demo_mode": {
    "financials": false,
    "market_data": true,
    "risk_free_rate": false,
    "market_data_reason": "rate_limited",
    "financials_reason": null
  },
  "wacc": {
    "wacc": 0.094,
    "cost_of_equity": 0.098,
    "cost_of_debt_after_tax": 0.031,
    "risk_free_rate": 0.042,
    "beta": 1.15,
    "equity_risk_premium": 0.055
  },
  "metrics": {
    "net_revenue_retention": 1.10,
    "gross_logo_churn_annual": 0.07,
    "cac_payback_months": 14.2,
    "rule_of_40": 52.3
  },
  "base_case_value_per_share": 173.31,
  "fan_chart": [
    { "percentile": "p10", "value_per_share": 121.40 },
    { "percentile": "p50", "value_per_share": 173.31 },
    { "percentile": "p90", "value_per_share": 248.02 }
  ],
  "implied_margin_of_safety": 0.462,
  "pipeline": {
    "starting_mrr": 223666667,
    "final_year_arr": 486000000,
    "pv_fcf": 512000000,
    "pv_terminal": 1840000000,
    "projection_years": 5
  },
  "cross_check": {
    "gordon_growth_value_per_share": 173.31,
    "exit_multiple_value_per_share": 210.55,
    "exit_multiple_assumed": 6.0,
    "current_market_ev_revenue_multiple": 25.6,
    "implied_terminal_growth": 0.093
  },
  "historical_financials": {
    "fiscal_years": [2022, 2023, 2024, 2025],
    "revenue": [1029000000, 1400000000, 1900000000, 2684000000],
    "historical_revenue_cagr": 0.348
  },
  "trajectory": [
    { "year_label": "2025", "revenue": 2684000000, "is_projected": false },
    { "year_label": "2026E", "revenue": 3450000000, "is_projected": true }
  ],
  "sensitivity_grid": [
    { "wacc": 0.08, "terminal_growth": 0.02, "value_per_share": 195.10 },
    { "wacc": 0.094, "terminal_growth": 0.03, "value_per_share": 173.31 }
  ]
}
```
*(Values above are illustrative — the field names, types, and nesting are exact; the numbers will differ per ticker and live/demo mode.)*

**Response field notes:**
- `demo_mode.market_data_reason` — one of `no_api_key`, `rate_limited`, `invalid_response`, `request_failed`, or `null` if live.
- `demo_mode.financials_reason` — one of `fetch_failed`, `no_usable_facts`, or `null` if live.
- `pipeline.projection_years` — the *actual* explicit horizon used; not always 5 (see the adaptive-horizon logic in `valuation_engine.py`).
- `cross_check.implied_terminal_growth` — `null` if no solution exists in the reverse-DCF search band (e.g. the price implies a growth rate at or above WACC, where Gordon growth diverges).

**Error response:** `404` if `ticker` can't be resolved to a CIK and no manual `cik` override was supplied.

**CORS:** restricted to an explicit `ALLOWED_ORIGINS` allowlist (`http://localhost:3000` by default) — extend this deliberately in `main.py` before deploying the frontend elsewhere.
