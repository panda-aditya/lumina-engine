# Troubleshooting

Practical fixes for issues that came up repeatedly during development.

## Backend

**`pytest`/`uvicorn` "not recognized" (Windows PowerShell)**
Your virtual environment isn't actually active. Look for `(venv)` at the start of your prompt. If it's missing:
```powershell
.\venv\Scripts\Activate.ps1
```
If that throws an execution-policy error, run once:
```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```
then retry activation. If packages still aren't found after activating, `pip install -r requirements.txt` probably ran against a different Python — rerun it with the venv active.

**Port 8000 already in use**
A previous server instance is still running somewhere. Find and stop it, or use a different port: `uvicorn main:app --reload --port 8001`.

**A ticker returns 404 ("Unknown ticker")**
Either SEC's live ticker→CIK mapping call failed and the ticker isn't in the built-in fallback list, or the ticker genuinely doesn't exist. The dashboard shows the backend's message. Try a well-known ticker first to confirm the mechanism itself works, then pass `cik` manually as an override if you know it (look it up at SEC's [CIK lookup tool](https://www.sec.gov/search-filings/cik-lookup)).

**Response shows demo data even though a key is set**
Check `demo_mode.market_data_reason` / `demo_mode.financials_reason` in the response (or the dashboard's data-source indicator). Common causes:
- `no_api_key` — `.env` wasn't picked up; confirm the file is at `backend/.env` (not `.env.example`) and restart the server — env vars are only read at startup
- `rate_limited` — Alpha Vantage's free tier allows 25 calls/day; this resets daily, not per restart
- `premium_endpoint` — Alpha Vantage refused the price endpoint for this key's plan
- `request_failed` / `fetch_failed` — a network-level failure reaching the provider

**The static site shows only "DEMO"**
The site's build couldn't value any ticker with live data. Open the latest **Deploy site** run in the Actions tab: the "Build valuation snapshots" step logs why each ticker was skipped (`no live price (rate_limited)`, `no live price (premium_endpoint)`, `no live filings (fetch_failed)`). Check that the secret is a repository secret named exactly `ALPHA_VANTAGE_API_KEY` (Settings → Secrets and variables → Actions), not an environment secret. A key that ran out of its 25 calls works again the next day. A ticker that was published before keeps its last price when a build can't get today's, and is valued again with today's filings and model (the log says `kept the published price, from DATE, and valued it again`), so a site that once had live data shows an older price rather than going back to the demo.

**"No beta could be measured" in Data notes**
Beta is measured from the last five years of monthly prices against the S&P 500 (SPY), and needs at least three. A company listed more recently, or an Alpha Vantage key whose plan doesn't include the monthly series, gets 1.0 (the market average) for the discount rate.

**The beta in the WACC card isn't the measured one**
The card shows `β 1.13 (measured 1.20)`: the discount rate uses the measured beta adjusted toward the market's 1.0, 0.67 × measured + 0.33. Betas measured far from 1 tend to move back toward it, partly because some of the distance is measurement noise. A measured 1.0 is unchanged.

**Value per share is $0**
The projected free cash flows, net of debt, are worth less than nothing at the current assumptions: `pipeline.equity_value` is negative, and a data note gives the amount. This happens to companies whose free cash flow after stock-based pay is negative and expected to stay low (Snowflake in December 2026). A share can't be worth less than zero, so $0 is shown. The **What the Market Is Pricing In** panel shows what the price needs instead; toggling stock-based compensation off, or setting a target margin, shows what the value would be under those views.

**A valuation number looks wildly wrong (e.g. absurdly high or low)**
Check, in order:
- `demo_mode.financials` and `demo_mode.market_data` should always agree. The consistency guard (`valuation_service.reconcile_sources`) switches both to the demo company if only one is live.
- The **Data notes** card (`data_warnings`): a likely stock split, a truncated revenue history or a missing tag all show up there.
- `pipeline.shares_source` and `pipeline.diluted_shares` against the company's latest 10-Q.
- `metrics.fcf_basis`: `nopat_proxy` or `unavailable` means the filer doesn't report cash flows in a form the parser reads.

If a figure disagrees with the 10-K, record the filing as a fixture (`python scripts/record_sec_fixtures.py TICKER`) and add a golden test in `tests/test_sec_parser.py`.

**"Market data couldn't be refreshed (rate_limited)" in Data notes**
The stored price is being served because today's Alpha Vantage budget (25 calls on the free tier, 1 per ticker on a free key) is used up. The note gives the price's date. Quotes refresh oldest-first on the next run. `GET /api/data/status` shows `alpha_vantage_calls_today`.

**The data looks out of date**
Check `GET /api/data/status`: `recent_runs` shows each ingestion job's last status and errors. Run `python -m jobs.ingest --force` to refresh everything now, or `python -m jobs.ingest AAPL --only sec --force` for one company. With `LUMINA_SCHEDULER=on`, stale data is refreshed by the daily job only; set `LUMINA_REFRESH_ON_REQUEST=on` to also refresh during requests.

**"Database schema version … is newer than this code supports"**
The store was created by a newer version of the backend. Update the code, or point `LUMINA_DB_PATH` at a new file. The store holds only fetched data, so deleting `backend/data/` and re-running `python -m jobs.ingest` is always safe.

**A valuation request returns 422**
The data can't support a valuation (no revenue, price or share count), or terminal growth is within 1 point of the company's WACC: lower terminal growth. Request-validation errors name the field.

## Frontend

**`npm run dev` / `npm run build` fails on first run with a font-related error**
The build needs internet access the first time to fetch Google Fonts (Inter, Roboto Mono); they're cached locally after that. Retry once you have a connection.

**CORS error in the browser console**
The backend wasn't restarted after a code change, or isn't running at all. Restart it (`Ctrl+C`, then `uvicorn main:app --reload --port 8000` again).

**Dashboard stuck on "Loading TICKER…"**
The backend isn't reachable — check its terminal for errors, and confirm it's running on port 8000, and that `frontend/.env.local`'s `NEXT_PUBLIC_API_BASE_URL` points at the right host/port.

**`cd frontend` fails with "path does not exist"**
You're likely already inside the `frontend` folder. Confirm your current directory before navigating further.

## General
**Stopping either server:** click into its terminal and press `Ctrl+C`.
**Force-killing a stuck port (Windows):**
```powershell
netstat -ano | findstr :8000
taskkill /PID <pid_from_above> /F
```
