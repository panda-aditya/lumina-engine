# Architecture

## Request flow

```mermaid
flowchart LR
    UI["Dashboard: sliders + ticker input"] -- "debounced POST, 300ms" --> API["FastAPI: /api/valuation/{ticker}"]
    UI --> Preview["Optimistic client-side preview"]
    API --> Cache["In-memory cache"]
    API --> SEC["SEC EDGAR: XBRL facts + CIK map"]
    API --> AV["Alpha Vantage: GLOBAL_QUOTE + OVERVIEW"]
    API --> FRED["FRED: DGS10 risk-free rate"]
    SEC --> Guard["Consistency guard: live vs demo"]
    AV --> Guard
    FRED --> Guard
    Guard --> Engine["Cohort decay -> revenue projection -> DCF"]
    Engine --> MC["Monte Carlo: 5,000 vectorized trials"]
    MC --> API
    API -- "JSON response" --> UI
```

1. The dashboard sends `POST /api/valuation/{ticker}` with the current slider values, debounced 300ms after the last drag.
2. The backend resolves CIK from the ticker automatically (SEC's `company_tickers.json`, cached), unless an explicit `cik` override is passed in `ValuationRequest`.
3. Three external calls run for financials (SEC EDGAR), market data (Alpha Vantage), and the risk-free rate (FRED). Each independently falls back to demo data on failure, tagged with a specific reason (`market_data_reason`, `financials_reason`).
4. **Consistency guard.** Before any math runs, the backend checks whether all three sources agree on live-vs-demo status. If one succeeded live and another fell back to demo, both are forced into a single matched demo scenario — this prevents ever computing a valuation from data sourced at two different real-world scales.
5. **Valuation engine.** Revenue is projected forward using a cohort-decay/expansion model anchored to the company's own historical SEC-reported revenue CAGR, with the FCF margin ramp floored at the company's real current margin and the explicit projection window adaptively extended (5→10 years) for genuinely high-growth companies.
6. **Discounting.** WACC is computed live via CAPM (risk-free rate from FRED, beta from Alpha Vantage, a stated Equity Risk Premium assumption).
7. **Terminal value.** Computed two independent ways — Gordon growth and an exit-revenue-multiple — plus the company's actual current trading multiple is surfaced as a third reference point.
8. **Reverse DCF.** The model also solves backward from the live market price for the perpetual growth rate that price implies (`implied_terminal_growth`).
9. **Monte Carlo.** 5,000 trials, vectorized (verified bit-for-bit equivalent to a loop-based reference implementation in `test_valuation.py`), randomizing churn, growth, beta, and terminal growth to produce a P10–P90 distribution.
10. Results are cached in memory (keyed on ticker + assumptions) so repeated slider drags only re-run the math, not the external API calls — this is what makes ~18ms recalculations possible.

## Module responsibilities

| Module | Responsibility |
|---|---|
| `api_clients.py` | HTTP clients for SEC EDGAR, Alpha Vantage, FRED, and ticker→CIK resolution; each with a documented demo-data fallback |
| `financial_models.py` | CAPM → WACC |
| `valuation_engine.py` | Cohort decay, historical-CAGR anchoring, margin-floor logic, adaptive horizon, DCF (Gordon growth + exit multiple + reverse DCF) |
| `monte_carlo.py` | Vectorized 5,000-trial simulator, verified equivalent to a loop-based reference |
| `main.py` | FastAPI app: request/response models, the consistency guard, endpoint logic, caching |

## Frontend state management

- `app/page.tsx` owns the slider state and ticker input.
- `lib/preview.ts` immediately rescales the *last confirmed* backend response using closed-form DCF sensitivities on every slider change, giving instant visual feedback while the real backend call is in flight.
- The real call is debounced 300ms and fetched via SWR with `keepPreviousData`, so the UI never flashes to a loading state on every keystroke/drag.
- `components/ThemeProvider.tsx` persists light/dark theme via `localStorage`, applied pre-hydration via a blocking script (`THEME_INIT_SCRIPT`) to avoid a flash of the wrong theme.
- `hooks/useLocalStorageState.ts`, `hooks/useDebouncedValue.ts`, and `hooks/useAnimatedNumber.ts` back the slider debounce, persisted UI state, and the calculation stepper's tweening numbers respectively.
