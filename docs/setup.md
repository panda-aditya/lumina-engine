# Setup Guide

## Prerequisites
- Python 3.11+ (verified against 3.12)
- Node.js 22+ (20.19+ also works)
- Git
- (Optional, for live prices) a free [Alpha Vantage](https://www.alphavantage.co/support/#api-key) key. SEC and FRED need no key; a [FRED key](https://fred.stlouisfed.org/docs/api/api_key.html) is optional.

## 1. Clone
```bash
git clone https://github.com/panda-aditya/lumina-engine.git
cd lumina-engine
```

## 2. Backend

```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1        # macOS/Linux: source venv/bin/activate
```

If PowerShell blocks the activation script:
```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```
then retry activation.

```powershell
python -m pip install --upgrade pip
pip install --require-hashes -r requirements-dev.lock   # pinned runtime + test/lint tools; production: requirements.lock
copy .env.example .env             # macOS/Linux: cp .env.example .env
```
Edit `.env` and add your Alpha Vantage key (optional). Without it, SEC filings and FRED rates are still fetched live, and the dashboard asks each visitor for their own free key. Until one is given, valuations use the demo company.

Verify:
```powershell
pytest
```
Expect `291 passed`. The tests use recorded SEC filings, so they need no network or keys. CI also runs `ruff check .`, `ruff format --check .` and `mypy .`.

Fill the data store (optional: the API also fetches any data it doesn't have on first use):
```powershell
python -m jobs.ingest
```
This fetches SEC's ticker map and filings, Alpha Vantage quotes, the FRED 10-year yield and regime series (credit spread, VIX, yield curve) and Damodaran's monthly implied equity risk premium, for the tickers in `universe.txt`, into `backend/data/lumina.db`. Running it again skips anything fetched recently. Without an Alpha Vantage key, the market step is skipped.

Start the server:
```powershell
uvicorn main:app --reload --port 8000
```
Check http://localhost:8000/api/health returns `{"status":"ok"}`, and http://localhost:8000/api/data/status shows what the store holds.

To keep the store fresh automatically, either set `LUMINA_SCHEDULER=on` in `.env` (the API process runs the job daily at 22:30 UTC, and once at startup), or schedule `python -m jobs.ingest` with cron or Task Scheduler.

Run the forecast backtest (optional; needs no keys):
```powershell
python -m evaluation.backtest --fetch
```
This fetches the 300 evaluation companies' filings from SEC into `backend/data/evaluation.db` (about 5 minutes), separate from the app's store. It then rewrites `evaluation/results/`. See [evaluation-baseline.md](evaluation-baseline.md) for what it measures.

Refit the base rates (optional; about once a year, when a new fiscal year's filings are in):
```powershell
python -m jobs.base_rates --fetch --refresh
```
This downloads SEC's XBRL frames, the public float included, into `backend/data/frames/` (about 15 MB). It then rewrites `base_rates.json`, which the app reads for its default growth (with the market-multiple line), margin and Monte Carlo spreads. The committed file works as it is. See [base-rates.md](base-rates.md).

Fetch the sentiment research data (optional; only to reproduce [sentiment.md](sentiment.md)):
```powershell
python -m jobs.sentiment_data                  # or --only float|shares|insider|macro|short|news
```
This caches, under `backend/data/`:
- the public float and cover-page shares outstanding;
- per-company monthly totals from SEC's quarterly insider-trade datasets (2009 onward, about 1 GB to download, a few MB kept);
- the FRED regime series;
- FINRA's month-end short interest (December 2017 on, about 2 minutes);
- GDELT news tone for the 600 largest companies, listed in `evaluation/news_companies.json` (a few hours; GDELT allows one request every 5 seconds and refuses long ranges for much-reported names, which are fetched in shorter pieces; it saves every 5 companies and when stopped, and a rerun resumes from there). `--only news` needs nothing else downloaded first.

The app doesn't need any of it: the daily ingestion stores the regime series and the equity risk premium it uses. The tests that use it: `python -m evaluation.erp`, `python -m evaluation.signals` and `python -m evaluation.returns` ([sentiment.md](sentiment.md)).

Build the static-site snapshots (optional; only for the GitHub Pages build, see [deployment.md](deployment.md)):
```powershell
python -m scripts.build_snapshots AAPL MSFT    # or --demo, which needs no key
```

## 3. Frontend
In a second terminal:
```powershell
cd frontend
npm install
copy .env.local.example .env.local   # macOS/Linux: cp .env.local.example .env.local
npm test        # optional: preview/formatting unit tests
npm run dev
```
Open http://localhost:3000. The first build needs internet access once to fetch fonts (Inter, Roboto Mono via `next/font/google`); they're cached locally after that.

## 4. Confirm it's wired up correctly
- Enter a known ticker (e.g. `MSFT`, `DDOG`) and press Enter.
- The data-source indicator should say demo mode if you left `backend/.env` blank, or live if you added a key. With no key, the control panel offers a field for one: a key entered there lasts until the tab closes.
- The **Market Signals** card shows the market multiple's effect on default growth, the equity risk premium in use, and today's market regime.
- The **Data notes** card lists anything unusual the backend found in the company's filings.
- Drag a slider — the numbers should update within about 300ms.

See [troubleshooting.md](troubleshooting.md) if anything doesn't match the above.
