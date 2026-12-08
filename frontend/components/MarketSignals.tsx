/**
 * components/MarketSignals.tsx
 *
 * What the market says, next to what the filings say (backend/sentiment.py).
 *
 * - The market multiple: public float / revenue from the latest 10-K. It
 *   passed an out-of-sample test, so in "apply" mode it moves the default
 *   near-term growth; the panel shows the growth with and without it. A
 *   float over 300x the company's largest revenue, or over $10 trillion
 *   (most often a scaling mistake in the filing), isn't used
 *   (`float_ignored`).
 * - The equity risk premium: Damodaran's market-implied premium, nowcast
 *   to today. In "apply" mode it replaces the fixed 5.5% in the discount
 *   rate.
 * - The market regime (credit spread, VIX, yield curve, from FRED): shown
 *   for context only. It made forecasts worse in testing, so it never
 *   changes the valuation, and the panel says so.
 *
 * The toggle switches between "apply" and "inform". The growth part only
 * matters when near-term growth is left at its default.
 */

"use client";

import { motion } from "framer-motion";
import { formatCompactCurrency, formatOrdinal, formatPercent } from "@/lib/format";
import { MarketSignals as Signals, SentimentMode } from "@/types";

interface MarketSignalsProps {
  signals: Signals;
  mode: SentimentMode;
  onModeChange: (mode: SentimentMode) => void;
  growthIsUserSet: boolean;
}

const READING_TONE: Record<string, string> = {
  calm: "text-positive",
  tight: "text-positive",
  steep: "text-positive",
  normal: "text-muted",
  fearful: "text-negative",
  wide: "text-negative",
  inverted: "text-negative",
  "flat or inverted": "text-accent-c",
};

function formatRegimeValue(value: number, unit: string): string {
  return unit === "pp" ? `${value.toFixed(2)} pp` : value.toFixed(1);
}

export default function MarketSignals({ signals, mode, onModeChange, growthIsUserSet }: MarketSignalsProps) {
  const effect =
    signals.growth_with_market === null ? null : signals.growth_with_market - signals.growth_without_market;
  const erp = signals.equity_risk_premium;
  const erpUsed = erp?.applied && erp.nowcast !== null ? erp.nowcast : erp?.constant;

  return (
    <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="card rounded-2xl p-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm font-semibold text-ink">Market Signals</h2>
        <div role="radiogroup" aria-label="Market signal mode" className="flex rounded-lg border border-border text-xs">
          {(["apply", "inform"] as const).map((m) => (
            <button
              key={m}
              type="button"
              role="radio"
              aria-checked={mode === m}
              onClick={() => onModeChange(m)}
              className={`px-3 py-1 first:rounded-l-lg last:rounded-r-lg ${
                mode === m ? "bg-ink text-canvas" : "text-muted hover:text-ink"
              }`}
            >
              {m === "apply" ? "Apply" : "Inform only"}
            </button>
          ))}
        </div>
      </div>
      <p className="mt-1 text-[11px] text-muted">
        What the market says about this company and the economy, next to what its filings say. Only signals that
        improved forecasts in out-of-sample tests can change the valuation.
      </p>

      <div className="mt-5 grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="rounded-xl border border-border bg-canvas p-4">
          <div className="text-[11px] uppercase tracking-wide text-muted">Market value / revenue</div>
          <div className="font-data mt-1 text-3xl font-semibold text-ink">
            {signals.float_to_revenue === null ? "—" : `${signals.float_to_revenue.toFixed(1)}x`}
          </div>
          <div className="mt-1 text-[11px] text-muted">
            {signals.public_float === null
              ? "No public float in the latest 10-K, so growth uses size and recent growth only."
              : signals.float_ignored
                ? `Public float ${formatCompactCurrency(signals.public_float)} on ${signals.public_float_as_of} ` +
                  "(latest 10-K) isn't used: too large to tell from a scaling mistake in the filing (see the data notes)."
                : `Public float ${formatCompactCurrency(signals.public_float)} on ${signals.public_float_as_of} (latest 10-K)`}
          </div>
        </div>
        <div className="rounded-xl border border-border bg-canvas p-4">
          <div className="text-[11px] uppercase tracking-wide text-muted">Default near-term growth</div>
          <div className="font-data mt-1 text-3xl font-semibold text-ink">
            {formatPercent(
              signals.applied && signals.growth_with_market !== null
                ? signals.growth_with_market
                : signals.growth_without_market,
            )}
          </div>
          <div className="mt-1 text-[11px] text-muted">
            {effect === null
              ? "Typical next-year growth for its size and recent growth."
              : `${formatPercent(signals.growth_without_market)} from size and recent growth; the market multiple ${
                  effect >= 0 ? "adds" : "subtracts"
                } ${(Math.abs(effect) * 100).toFixed(1)} pp${signals.applied ? "" : " (not applied)"}.`}
          </div>
        </div>
        {erp && erpUsed !== undefined && (
          <div className="rounded-xl border border-border bg-canvas p-4">
            <div className="text-[11px] uppercase tracking-wide text-muted">Equity risk premium</div>
            <div className="font-data mt-1 text-3xl font-semibold text-ink">{formatPercent(erpUsed)}</div>
            <div className="mt-1 text-[11px] text-muted">
              {erp.nowcast === null
                ? "Fixed premium: no market-implied figure is stored."
                : `Market-implied ${formatPercent(erp.nowcast)} (Damodaran, ${erp.published_as_of}, moved to ${
                    erp.as_of
                  }); fixed alternative ${formatPercent(erp.constant)}${erp.applied ? "" : " (in use)"}.`}
            </div>
          </div>
        )}
      </div>
      {growthIsUserSet && (
        <p className="mt-2 text-[11px] text-accent-c">
          You set near-term growth yourself, so the mode changes only the equity risk premium.
        </p>
      )}

      {signals.regime.length > 0 && (
        <div className="mt-5">
          <div className="text-[11px] uppercase tracking-wide text-muted">
            Market regime (context only) · percentile since 2009
          </div>
          <table className="mt-2 w-full text-sm">
            <tbody>
              {signals.regime.map((r) => (
                <tr key={r.series} className="border-t border-border first:border-t-0">
                  <td className="py-1.5 pr-2 text-ink">{r.label}</td>
                  <td className="font-data whitespace-nowrap py-1.5 pr-2 text-right text-ink">
                    {formatRegimeValue(r.value, r.unit)}
                  </td>
                  <td
                    className={`whitespace-nowrap py-1.5 text-right text-xs ${READING_TONE[r.reading] ?? "text-muted"}`}
                  >
                    {r.reading}
                    {r.percentile !== null && (
                      <span className="text-muted"> · {formatOrdinal(Math.round(r.percentile * 100))} pct</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-2 text-[11px] leading-snug text-muted">
            In tests on every US filer from 2017 to 2024, these readings didn&apos;t improve next-year growth forecasts,
            so they don&apos;t change the valuation. As of {signals.regime[0].as_of}.
          </p>
        </div>
      )}
    </motion.div>
  );
}
