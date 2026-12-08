# Usage Guide

## Starting up
1. Start the backend: `uvicorn main:app --reload --port 8000` from `backend/`.
2. Start the frontend: `npm run dev` from `frontend/`.
3. Open http://localhost:3000, type a ticker and press Enter. The address keeps the ticker (`?ticker=MSFT`), so a link opens on that company.

## Reading the dashboard

**Data-source badge.** Whether financials, market data and the risk-free rate are live or demo, and why if demo (no key configured, rate limit, invalid response, network failure). Demo data is a deliberate fallback, not an error, and it is never mixed with live data: if one source is demo, the whole valuation uses the fictional demo company.

**Hero headline.** The company, its value per share (the base-case DCF), the gap to the current price, and the reverse DCF in one line: the revenue growth a year the price implies for 10 years, next to the growth the model assumes over the same 10 years. Value per share is never below $0; when the cash flows, net of debt, are worth less than nothing, a data note says so.

**Metrics grid.**
- Value per share, with an exit-multiple cross-check.
- WACC, with cost of equity, beta (adjusted toward 1, with the measured value in brackets) and the company's actual debt weight.
- Margin of safety: value per share vs. price.
- The stock's current EV/Revenue next to the generic exit multiple.

**Data notes.** Anything the backend found worth flagging in the data: a truncated revenue history, a likely stock split, a missing tag, a clipped beta, a base-rate margin default (the company isn't FCF-positive), a public float set aside as a likely scaling mistake, or a price that couldn't be refreshed (the stored price is used, with its date).

**Market Signals.** What the market says about the company and the economy, next to what the filings say ([how each signal was tested](sentiment.md)).
- *Market value / revenue*: the public float from the latest 10-K (the market value of shares not held by insiders, as of mid-year), divided by revenue. Companies the market values richly have, on average, grown faster the next year than their size and recent growth suggest. So, by default, this multiple moves the default near-term growth. Some filers report the float a thousand or a million times too large; a float above 300 times the company's largest annual revenue (or above $10 trillion) isn't used, and the card and the data notes say so.
- *Default near-term growth*: what the base rate gives from size and recent growth, and how many points the market multiple adds or subtracts.
- *Equity risk premium*: the premium the discount rate uses. In **Apply** mode it is the market's own: Aswath Damodaran's implied premium for the S&P 500, published at the start of each month, moved by what credit spreads, the 10-year yield and the VIX have done since. In **Inform only** mode it is a fixed 5.5%. When stocks are priced richly the market's premium is low (3.97% on 1 December 2026), so values in Apply mode are higher, by 15–35% for typical companies today.
- *Apply / Inform only*: **Apply** (the default) uses the multiple and the market's premium; **Inform only** shows them without using them. Either way, a growth rate you set on the slider wins.
- *Market regime (context only)*: the corporate credit spread, the VIX and the yield curve, each with where it sits among daily values since 2009 ("tight", "calm", "inverted" and so on). They didn't improve forecasts in testing, so they never change the valuation.

**What the Market Is Pricing In.** The reverse DCF, over 10 years (or the forecast, if longer). It shows the revenue growth a year today's price implies, next to the growth the model assumes over the same years and the company's recent growth, and the FCF margin the price implies by year 10, next to today's margin. If the price needs faster growth than the company has been delivering, kept up for 10 years, or a margin it has never reached, that tells you what the market is betting on.

**Revenue trajectory.** Reported revenue flowing into the projection, with a "today" marker. Hover a bar for revenue and free cash flow.

**Valuation pipeline.** Six steps with the real intermediate numbers:
1. final-year revenue;
2. final-year FCF;
3. present value of the forecast;
4. present value of the terminal value (and its share of enterprise value), with the FCF margin it uses: the final year's, plus the growth spending that growth at the terminal rate no longer needs;
5. equity value (enterprise value + cash − debt − minority interest);
6. value per share (÷ diluted shares).

**Monte Carlo distribution.** P10–P90 of value per share across 5,000 scenarios. The subtitle states exactly what varies and by how much. The growth and margin spreads come from how far similar companies' outcomes actually spread. In the [backtest](sentiment.md#in-the-apps-backtest), the same scenarios' revenue-growth range contained 76% of 1-year outcomes and 68% of 5-year outcomes, against the 80% a P10–P90 range should hold. So read it as slightly narrower than the real uncertainty, more so for long horizons.

**Sensitivity heatmap.** Value per share across WACC ± 2 points and terminal growth ± 1 point, coloured against the current price.

## Assumptions panel

- **Near-term revenue growth.** Next year's growth; it fades linearly to terminal growth by the end of the forecast. Default: the median next-year growth of companies of the same size that grew as fast recently and that the market valued similarly (a base rate, see [base-rates.md](base-rates.md) and [sentiment.md](sentiment.md)). The caption shows the company's own recent growth next to it, and the market multiple when it applies. Growth mean-reverts strongly: a $3B company that grew 40% a year typically grows about 14% the next. Set the slider higher if you have a reason to expect this company to beat that.
- **Target FCF margin.** The FCF margin reached in the final forecast year, moving linearly from today's. Default: the company's current FCF margin. For a company that isn't FCF-positive, it is the median margin five years later of companies of its size and margin, usually near breakeven. Lowering it below the current margin lowers the value; there is no hidden floor.
- **Terminal growth.** Perpetual growth after the forecast. Default 2.5%. It must stay at least 1 point below WACC.
- **Count stock-based compensation as a cost.** On by default. SBC is paid in dilution; since the model divides by today's share count, leaving it out would count that cost nowhere.
- **Reset to company defaults.** Returns every slider to the company's own defaults.
- **Data sources.** Whether the server has its market-data and FRED keys. FRED works without one. If the server has no Alpha Vantage key, a field accepts your own free key ([get one](https://www.alphavantage.co/support/#api-key)). It's kept in this browser tab only, sent with each valuation request, and never stored by the server. **Forget it** removes it.

Moving a slider shows an instant estimate (marked "~"). It comes from the backend's own sensitivities, so it is exact for margin moves and close for growth moves. The backend confirms about 300 ms after you stop.

## The GitHub Pages site

The published static site ([deployment.md](deployment.md)) has no backend. It shows a fixed list of tickers, valued at default assumptions after the last US close: pick one with the company buttons (the panel shows when the snapshot was built). Slider moves there are estimates from the snapshot's sensitivities, marked "~", and aren't confirmed by a backend. Run the full app for any other ticker or for exact recomputation.

## Interpreting results
- Demo-mode numbers are illustrative only. Don't treat them as an opinion on any company.
- The default assumptions are what typically happens next: base-rate growth and today's margin. For a company that really is an outlier, a fast grower that keeps growing or a company whose margins are still scaling, that is conservative by design. Use the implied-growth and implied-margin readings to see what the market assumes instead.
- A wide gap between the Gordon-growth value and the exit-multiple cross-check means the valuation is less certain than either number suggests.
- Built for operating companies (technology, retail, industrials, consumer). It isn't designed for banks, insurers or REITs.
