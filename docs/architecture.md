# Architecture

## Request flow

```mermaid
flowchart LR
    UI["Dashboard: ticker + sliders"] -- "POST, debounced 300 ms" --> API["FastAPI: /api/valuation/{ticker}"]
    UI --> Preview["Instant preview from the last response's sensitivities"]
    API --> Caches["Per-source TTL caches"]
    Caches --> SEC["SEC EDGAR: companyfacts + CIK map"]
    Caches --> AV["Alpha Vantage: GLOBAL_QUOTE + OVERVIEW"]
    Caches --> FRED["FRED: DGS10"]
    SEC --> Parser["sec_parser: annual periods, FCF items, balance sheet, shares"]
    Parser --> Service["valuation_service"]
    AV --> Service
    FRED --> Service
    Service --> Engine["valuation_engine: vectorized annual DCF"]
    Engine --> MC["Monte Carlo: same DCF, 5,000 scenarios"]
    Engine --> Reverse["Reverse DCF + sensitivities"]
    Service -- "JSON response" --> UI
```

1. The dashboard sends `POST /api/valuation/{ticker}` with the current assumptions, 300 ms after the last slider move. The ticker itself is committed on Enter, not per keystroke.
2. The backend resolves the CIK from SEC's `company_tickers.json` (cached 24 h) unless the request passes `cik`.
3. **Data loading** (`main.py`). SEC financials, Alpha Vantage market data and the FRED risk-free rate are fetched in parallel. Each source has its own bounded TTL cache: filings for 6 h, prices for 5 min, the 10-year yield for 1 h. Demo fallbacks are kept for 30 s, so a transient failure doesn't stick. Concurrent requests for the same key share one fetch.
4. **Parsing** (`sec_parser.py`). XBRL facts are keyed by *period end date*, not by the filing's fiscal year. Only ~365-day durations from 10-K filings count as annual, and the latest-filed value (a restatement) wins. Tag fallbacks are chosen per period; a missing tag stays missing (`None`), never zero. The parser also reads operating cash flow, capex (plus capitalized software), stock-based compensation, the latest balance sheet (cash + marketable securities, debt, minority interest) and the latest diluted share count, with a cover-page cross-check for stock splits.
5. **Consistency guard** (`valuation_service.reconcile_sources`). If exactly one of financials and market data fell back to demo, both switch to the matched demo company. Real filings are never mixed with a fictional price or share count.
6. **Company defaults** (`valuation_engine.py`):
   - free cash flow = operating cash flow − capex − SBC; the current margin is revenue-weighted over the last 3 fiscal years;
   - the near-term growth anchor is the recency-weighted average of YoY growth (each older year gets half the weight of the next);
   - the target margin defaults to the current margin;
   - the forecast is 5, 7 or 10 years depending on growth.
7. **Discount rate** (`financial_models.py`). CAPM cost of equity (FRED risk-free rate, Alpha Vantage beta clipped to [0.3, 3.0], 5.5% ERP); pre-tax cost of debt = risk-free rate + 1.5%; debt weight = debt / (debt + market cap), capped at 60%.
8. **DCF** (`valuation_engine.run_dcf`). Revenue grows at `near_term_growth` in year 1, fading linearly to terminal growth. The FCF margin moves linearly to the target. Cash flows are discounted mid-year, and a Gordon terminal value is added. Enterprise value + cash − debt − minority interest = equity value, ÷ diluted shares. The function is vectorized over scenarios: the base case, Monte Carlo, sensitivity grid and solvers all call the same code.
9. **Monte Carlo** (`monte_carlo.py`). 5,000 scenarios, each varying:
   - near-term growth (σ = the company's YoY growth volatility);
   - target margin (σ = its historical margin volatility + ¼ of the distance the margin travels);
   - beta (σ 0.15);
   - terminal growth (σ 0.5 point, centred, clipped only to stay 1 point below WACC).
10. **Reverse DCF.** Bisection finds the near-term growth that reproduces the price. A closed-form solve (value is linear in margin) finds the implied target margin.
11. **Sensitivities.** Central finite differences of value per share with respect to each slider; the frontend uses them for its instant preview.

A warm request (data cached) takes about 5 ms.

## Module responsibilities

| Module | Responsibility |
|---|---|
| `http_utils.py` | Redacts API keys from exception text and log records |
| `sec_parser.py` | `companyfacts` JSON → `FinancialHistory` (annual series, balance sheet, shares, warnings) |
| `api_clients.py` | SEC EDGAR, Alpha Vantage, FRED and ticker→CIK clients, each with a flagged demo fallback |
| `cache.py` | Bounded, thread-safe TTL cache with per-value TTLs and single-flight loading |
| `financial_models.py` | CAPM, cost of debt, market debt weight, WACC (scalar and vectorized) |
| `valuation_engine.py` | Growth/margin anchors, FCF profile, the vectorized DCF, exit-multiple cross-check, reverse-DCF solvers, sensitivities |
| `monte_carlo.py` | Scenario sampling over the same `run_dcf` |
| `valuation_service.py` | Pure orchestration: data + assumptions → `ValuationResponse` (no I/O; used directly by tests) |
| `schemas.py` | Pydantic request/response models (mirrored in `frontend/types.ts`) |
| `main.py` | FastAPI app, CORS, caching and parallel data loading, endpoints, error mapping |
| `scripts/record_sec_fixtures.py` | Records trimmed `companyfacts` fixtures for the golden-file tests |

## Frontend state management

- `app/page.tsx` owns the committed ticker and the assumptions. `null` growth or margin means "company default".
- The backend call is debounced 300 ms and fetched with SWR (`keepPreviousData`), so the UI doesn't flash a loading state while dragging. A previous ticker's response is never shown as the current ticker's.
- `lib/preview.ts` estimates the effect of a slider move from the last response's `sensitivities`, measured from that response's own `assumptions`, so the baseline can't go stale. Estimates are marked "~" until the backend confirms.
- `lib/format.ts` holds shared number formatting. `hooks/useDebouncedValue.ts` and `hooks/useAnimatedNumber.ts` back the debounce and the number tweening.
- `components/ThemeProvider.tsx` persists the light/dark theme in `localStorage`, applied before hydration to avoid a flash of the wrong theme.
