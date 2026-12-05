# Usage Guide

## Starting up
1. Start the backend: `uvicorn main:app --reload --port 8000` from `backend/`.
2. Start the frontend: `npm run dev` from `frontend/`.
3. Open http://localhost:3000, type a ticker and press Enter.

## Reading the dashboard

**Data-source badge.** Whether financials, market data and the risk-free rate are live or demo, and why if demo (no key configured, rate limit, invalid response, network failure). Demo data is a deliberate fallback, not an error, and it is never mixed with live data: if one source is demo, the whole valuation uses the fictional demo company.

**Hero headline.** The company, its value per share (the base-case DCF) and the gap to the current price.

**Metrics grid.**
- Value per share, with an exit-multiple cross-check.
- WACC, with cost of equity, beta and the company's actual debt weight.
- Margin of safety: value per share vs. price.
- The stock's current EV/Revenue next to the generic exit multiple.

**Data notes.** Anything the backend found worth flagging in the data: a truncated revenue history, a likely stock split, a missing tag, a clipped beta, a generic margin default, or a price that couldn't be refreshed (the stored price is used, with its date).

**What the Market Is Pricing In.** The reverse DCF. It shows the near-term revenue growth today's price implies, next to the company's recent growth (the same kind of number), and the FCF margin the price implies, next to today's margin. If the price needs much faster growth than the company has been delivering, or a margin it has never reached, that tells you what the market is betting on.

**Revenue trajectory.** Reported revenue flowing into the projection, with a "today" marker. Hover a bar for revenue and free cash flow.

**Valuation pipeline.** Six steps with the real intermediate numbers:
1. final-year revenue;
2. final-year FCF;
3. present value of the forecast;
4. present value of the terminal value (and its share of enterprise value);
5. equity value (enterprise value + cash − debt − minority interest);
6. value per share (÷ diluted shares).

**Monte Carlo distribution.** P10–P90 of value per share across 5,000 scenarios. The subtitle states exactly what varies and by how much. Read the range as a lower bound on the uncertainty, not as 80% odds. In the [backtest](evaluation-baseline.md), the same scenarios' revenue-growth range contained only about 64% of 1-year outcomes and 53% of 5-year outcomes.

**Sensitivity heatmap.** Value per share across WACC ± 2 points and terminal growth ± 1 point, coloured against the current price.

## Assumptions panel

- **Near-term revenue growth.** Next year's growth; it fades linearly to terminal growth by the end of the forecast. Default: the company's recency-weighted recent growth.
- **Target FCF margin.** The FCF margin reached in the final forecast year, moving linearly from today's. Default: the company's current FCF margin. Lowering it below the current margin lowers the value; there is no hidden floor.
- **Terminal growth.** Perpetual growth after the forecast. Default 2.5%. It must stay at least 1 point below WACC.
- **Count stock-based compensation as a cost.** On by default. SBC is paid in dilution; since the model divides by today's share count, leaving it out would count that cost nowhere.
- **Reset to company defaults.** Returns every slider to the company's own defaults.

Moving a slider shows an instant estimate (marked "~"). It comes from the backend's own sensitivities, so it is exact for margin moves and close for growth moves. The backend confirms about 300 ms after you stop.

## Interpreting results
- Demo-mode numbers are illustrative only. Don't treat them as an opinion on any company.
- The default assumptions hold today's economics (recent growth, current margin). For a company whose margins are still scaling, that is conservative by design. Use the implied-margin reading to see what the market assumes instead.
- A wide gap between the Gordon-growth value and the exit-multiple cross-check means the valuation is less certain than either number suggests.
- Built for operating companies (technology, retail, industrials, consumer). It isn't designed for banks, insurers or REITs.
