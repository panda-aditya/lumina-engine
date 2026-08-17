/**
 * components/MetricsGrid.tsx
 *
 * Headline Value, WACC, Implied Margin of Safety, and Market vs. Assumed
 * Multiple as compact cards — tightened row density in the
 * Tickertape/Trendlyne style (small caps labels, tabular figures, a
 * colored delta). The Headline Value card surfaces the exit-multiple
 * cross-check, and the fourth card shows the stock's actual current
 * trading multiple against the generic comp assumption used in that
 * cross-check — so a fixed generic multiple's mismatch with how the
 * market prices a specific stock is visible, not silently baked into a
 * number that would otherwise look unexplained.
 */

"use client";

import { motion } from "framer-motion";
import { useAnimatedNumber } from "@/hooks/useAnimatedNumber";
import { ValuationCrossCheck, WACCBreakdown } from "@/types";

interface MetricsGridProps {
  headlineValuePerShare: number;
  wacc: WACCBreakdown;
  impliedMarginOfSafety: number;
  crossCheck: ValuationCrossCheck;
  isEstimate: boolean;
}

function formatCurrency(value: number): string {
  return `$${value.toFixed(2)}`;
}

function formatPercent(value: number, decimals: number = 2): string {
  return `${(value * 100).toFixed(decimals)}%`;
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
    <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="card rounded-2xl px-5 py-4">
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
  wacc,
  impliedMarginOfSafety,
  crossCheck,
  isEstimate,
}: MetricsGridProps) {
  const animatedValue = useAnimatedNumber(headlineValuePerShare);
  const animatedMargin = useAnimatedNumber(impliedMarginOfSafety * 100);
  const marginAccent = impliedMarginOfSafety >= 0 ? "text-positive" : "text-negative";

  const multipleGap = crossCheck.current_market_ev_revenue_multiple - crossCheck.exit_multiple_assumed;
  const multipleGapAccent = Math.abs(multipleGap) < 2 ? "text-ink" : multipleGap > 0 ? "text-accent-c" : "text-ink";

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <Card
        label="Headline Value"
        value={formatCurrency(animatedValue)}
        caption={
          <>
            Gordon growth {formatCurrency(crossCheck.gordon_growth_value_per_share)} · Exit multiple (
            {crossCheck.exit_multiple_assumed.toFixed(1)}x rev) {formatCurrency(crossCheck.exit_multiple_value_per_share)}
          </>
        }
        isEstimate={isEstimate}
      />
      <Card
        label="WACC (CAPM)"
        value={formatPercent(wacc.wacc)}
        caption={`cost of equity ${formatPercent(wacc.cost_of_equity)} · β ${wacc.beta.toFixed(2)}`}
        isEstimate={false}
      />
      <Card
        label="Implied Margin of Safety"
        value={
          <span className={marginAccent}>
            {animatedMargin >= 0 ? "+" : ""}
            {animatedMargin.toFixed(1)}%
          </span>
        }
        caption="model value vs. current market price"
        isEstimate={isEstimate}
      />
      <Card
        label="Market vs. Assumed Multiple"
        value={<span className={multipleGapAccent}>{crossCheck.current_market_ev_revenue_multiple.toFixed(1)}x</span>}
        caption={`actual EV/Revenue today, vs. ${crossCheck.exit_multiple_assumed.toFixed(1)}x generic comp assumption used above`}
        isEstimate={false}
      />
    </div>
  );
}
