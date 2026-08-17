# Setup Guide

## Prerequisites
- Python 3.11+ (verified against 3.12)
- Node.js 20+
- Git
- (Optional, for live data) free API keys: [Alpha Vantage](https://www.alphavantage.co/support/#api-key), [FRED](https://fred.stlouisfed.org/docs/api/api_key.html)

## 1. Clone
```bash
git clone https://github.com/YOUR_USERNAME/lumina-engine.git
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
pip install -r requirements.txt
copy .env.example .env             # macOS/Linux: cp .env.example .env
```
Edit `.env` and add your real keys (optional — the app runs fully in demo mode without them).

Verify:
```powershell
pytest test_valuation.py -v
```
Expect `23 passed`.

Start the server:
```powershell
uvicorn main:app --reload --port 8000
```
Check http://localhost:8000/api/health returns `{"status":"ok"}`.

## 3. Frontend
In a second terminal:
```powershell
cd frontend
npm install
copy .env.local.example .env.local   # macOS/Linux: cp .env.local.example .env.local
npm run dev
```
Open http://localhost:3000. The first build needs internet access once to fetch fonts (Inter, Roboto Mono via `next/font/google`); they're cached locally after that.

## 4. Confirm it's wired up correctly
- Enter a known ticker (e.g. `MSFT`, `DDOG`).
- The data-source indicator should say demo mode if you left `backend/.env` blank, or live if you added real keys.
- Drag a slider — the numbers should update within about 300ms.

See [troubleshooting.md](troubleshooting.md) if anything doesn't match the above.
