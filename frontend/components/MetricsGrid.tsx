/**
 * components/MetricsGrid.tsx
 *
 * Headline value, WACC, margin of safety, and the stock's current
 * EV/Revenue next to the generic exit multiple used in the cross-check,
 * as compact cards (small-caps labels, tabular figures).
 */

"use client";

import { motion } from "framer-motion";
import { useAnimatedNumber } from "@/hooks/useAnimatedNumber";
import { formatPercent, formatPrice } from "@/lib/format";
import { ValuationCrossCheck, WACCBreakdown } from "@/types";

interface MetricsGridProps {
  headlineValuePerShare: number;
  marginOfSafety: number;
  wacc: WACCBreakdown;
  crossCheck: ValuationCrossCheck;
  isEstimate: boolean;
}

function Card({
  label,
  value,
  caption,
  isEstimate,
}: {
  label: string;
  value: React.ReactNode;
  caption: React.ReactNode;
  isEstimate: boolean;
}) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      className="card rounded-2xl px-4 py-4 sm:px-5"
    >
      <div className="text-[11px] font-medium uppercase tracking-[0.1em] text-muted">{label}</div>
      <div className="font-data mt-2 text-2xl font-semibold text-ink">
        {isEstimate && <span className="text-muted">~</span>}
        {value}
      </div>
      <div className="mt-1.5 text-[11px] leading-snug text-muted">{caption}</div>
    </motion.div>
  );
}

export default function MetricsGrid({
  headlineValuePerShare,
  marginOfSafety,
  wacc,
  crossCheck,
  isEstimate,
}: MetricsGridProps) {
  const animatedValue = useAnimatedNumber(headlineValuePerShare);
  const animatedMargin = useAnimatedNumber(marginOfSafety * 100);
  const marginAccent = marginOfSafety >= 0 ? "text-positive" : "text-negative";

  const marketMultiple = crossCheck.current_market_ev_revenue_multiple;
  const multipleGapAccent =
    Math.abs(marketMultiple - crossCheck.exit_multiple_assumed) >= 2 ? "text-accent-c" : "text-ink";
  // The discount rate uses the measured beta adjusted toward the market's 1.0 (0.67 × measured + 0.33).
  const betaNote =
    Math.abs(wacc.beta - wacc.reported_beta) > 1e-9 ? ` (measured ${wacc.reported_beta.toFixed(2)})` : "";

  return (
    <div className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
      <Card
        label="Value per Share"
        value={formatPrice(animatedValue)}
        caption={
          <>
            Gordon growth {formatPrice(crossCheck.gordon_growth_value_per_share)} · at a{" "}
            {crossCheck.exit_multiple_assumed.toFixed(1)}x revenue exit{" "}
            {formatPrice(crossCheck.exit_multiple_value_per_share)}
          </>
        }
        isEstimate={isEstimate}
      />
      <Card
        label="WACC (CAPM)"
        value={formatPercent(wacc.wacc, 2)}
        caption={`cost of equity ${formatPercent(wacc.cost_of_equity, 2)} · β ${wacc.beta.toFixed(2)}${betaNote} · debt ${formatPercent(wacc.debt_weight)} of capital`}
        isEstimate={false}
      />
      <Card
        label="Margin of Safety"
        value={
          <span className={marginAccent}>
            {animatedMargin >= 0 ? "+" : ""}
            {animatedMargin.toFixed(1)}%
          </span>
        }
        caption="value per share vs. current price"
        isEstimate={isEstimate}
      />
      <Card
        label="Market EV / Revenue"
        value={<span className={multipleGapAccent}>{marketMultiple.toFixed(1)}x</span>}
        caption={`today's enterprise value / last fiscal year's revenue, vs. the generic ${crossCheck.exit_multiple_assumed.toFixed(1)}x exit multiple in the cross-check`}
        isEstimate={false}
      />
    </div>
  );
}
