# Setup Guide

## Prerequisites
- Python 3.11+ (verified against 3.12)
- Node.js 22+ (20.19+ also works)
- Git
- (Optional, for live data) free API keys: [Alpha Vantage](https://www.alphavantage.co/support/#api-key), [FRED](https://fred.stlouisfed.org/docs/api/api_key.html)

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
pip install -r requirements-dev.txt   # runtime + test/lint tools; production needs only requirements.txt
copy .env.example .env             # macOS/Linux: cp .env.example .env
```
Edit `.env` and add your real keys (optional: without them, SEC filings are still fetched live, but valuations use the demo company until market data is available).

Verify:
```powershell
pytest
```
Expect `199 passed`. The tests use recorded SEC filings, so they need no network or keys.

Fill the data store (optional: the API also fetches any data it doesn't have on first use):
```powershell
python -m jobs.ingest
```
This fetches SEC's ticker map and filings, Alpha Vantage quotes and the FRED 10-year yield for the tickers in `universe.txt`, into `backend/data/lumina.db`. Running it again skips anything fetched recently. Without keys, the market and macro steps are skipped.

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
This downloads SEC's XBRL frames into `backend/data/frames/` (about 15 MB) and rewrites `base_rates.json`, which the app reads for its default growth, margin and Monte Carlo spreads. The committed file works as it is. See [base-rates.md](base-rates.md).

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
- The data-source indicator should say demo mode if you left `backend/.env` blank, or live if you added real keys.
- The **Data notes** card lists anything unusual the backend found in the company's filings.
- Drag a slider — the numbers should update within about 300ms.

See [troubleshooting.md](troubleshooting.md) if anything doesn't match the above.
