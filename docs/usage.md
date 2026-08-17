# Usage Guide

## Starting up
1. Start the backend (`uvicorn main:app --reload --port 8000` from `backend/`).
2. Start the frontend (`npm run dev` from `frontend/`).
3. Open http://localhost:3000.

## Reading the dashboard

**Data-source indicator.** Shows whether financials/market data/risk-free rate are live or demo, and — if demo — the specific reason (no key configured, rate limit reached, stale/invalid response, network failure). Demo mode isn't an error state; it's a deliberate fallback so every downstream feature still works with realistic synthetic numbers.

**Hero headline.** Idle state prompts for a ticker; once loaded, it becomes the model's own verdict — the base-case value per share and the percentage gap to the live market price.

**Metrics grid.** Headline value (with both terminal-value methods shown), CAPM-derived WACC, implied margin of safety, and the company's real trading multiple vs. this model's assumed exit multiple.

**Market Expectations panel.** The most decision-relevant output: the perpetual growth rate the current market price implies (reverse DCF), next to the company's actual historical growth rate. A large gap here is more informative than the raw over/undervalued percentage alone — it tells you specifically what the market is betting on.

**Calculation stepper.** The pipeline stages (starting revenue → cohort decay/growth → FCF projection → DCF discounting → Monte Carlo), with live numbers that animate as sliders move.

**Revenue trajectory chart.** Historical reported revenue flowing into the projected trajectory, with a "today" marker — the direct visual explanation for why the growth assumption looks the way it does.

**Sensitivity heatmap.** A WACC × terminal-growth grid, color-coded by whether that combination implies under- or overvaluation — makes the DCF's known sensitivity to that spread visible rather than hidden behind one number.

**Sliders (Target FCF Margin, Gross Churn, Terminal Growth).** Drag to see an instant client-side estimate, confirmed by a real backend recalculation ~300ms later.

## Interpreting results
- Demo-mode numbers are illustrative only — don't treat them as a real opinion on any company.
- A large gap between the Gordon-growth and exit-multiple cross-checks signals the valuation is less certain than either number alone suggests.
- For SaaS-style companies, treat churn/NRR sliders as literal inputs; for other sectors, treat them as general growth-quality dials.
- This tool is built for standard operating companies (tech, retail, industrials, consumer); it isn't designed for banks, REITs, or insurers.
