/**
 * components/MetricsGrid.tsx
 *
 * The Value section's figures, as the site's stats row: value per share,
 * price, the gap between them, and the discount rate, each with a mono
 * label. Underneath, the two cross-checks: the value at a generic revenue
 * exit multiple, and the stock's own EV / revenue today.
 */

"use client";

import { useAnimatedNumber } from "@/hooks/useAnimatedNumber";
import { formatPercent, formatPrice } from "@/lib/format";
import { ValuationCrossCheck, WACCBreakdown } from "@/types";

interface MetricsGridProps {
  headlineValuePerShare: number;
  currentPrice: number;
  marginOfSafety: number;
  wacc: WACCBreakdown;
  crossCheck: ValuationCrossCheck;
  isEstimate: boolean;
}

function Stat({ value, label }: { value: React.ReactNode; label: React.ReactNode }) {
  return (
    <div className="stat">
      <b>{value}</b>
      <span>{label}</span>
    </div>
  );
}

export default function MetricsGrid({
  headlineValuePerShare,
  currentPrice,
  marginOfSafety,
  wacc,
  crossCheck,
  isEstimate,
}: MetricsGridProps) {
  const animatedValue = useAnimatedNumber(headlineValuePerShare);
  const animatedMargin = useAnimatedNumber(marginOfSafety * 100);
  const tilde = isEstimate ? "~" : "";
  // The discount rate uses the measured beta adjusted toward the market's 1.0 (0.67 × measured + 0.33).
  const betaNote =
    Math.abs(wacc.beta - wacc.reported_beta) > 1e-9 ? ` (measured ${wacc.reported_beta.toFixed(2)})` : "";

  return (
    <div>
      <div className="grid grid-cols-2 gap-x-11 gap-y-7 sm:flex sm:flex-wrap">
        <Stat value={`${tilde}${formatPrice(animatedValue)}`} label="Value per share" />
        <Stat value={formatPrice(currentPrice)} label="Price" />
        <Stat
          value={`${tilde}${animatedMargin >= 0 ? "+" : ""}${animatedMargin.toFixed(1)}%`}
          label="Value vs price"
        />
        <Stat
          value={formatPercent(wacc.wacc, 2)}
          label={
            <>
              WACC · <span style={{ textTransform: "none" }}>β {wacc.beta.toFixed(2)}</span>
            </>
          }
        />
      </div>
      <ul className="mt-8 border-t border-border">
        <li className="grid grid-cols-[1fr_auto] gap-4 border-b border-border py-3 text-[15px]">
          <span>Cross-check: at a {crossCheck.exit_multiple_assumed.toFixed(1)}× revenue exit instead of steady growth</span>
          <span className="font-data">{formatPrice(crossCheck.exit_multiple_value_per_share)}</span>
        </li>
        <li className="grid grid-cols-[1fr_auto] gap-4 border-b border-border py-3 text-[15px]">
          <span>The market&apos;s own EV / revenue today</span>
          <span className="font-data">{crossCheck.current_market_ev_revenue_multiple.toFixed(1)}×</span>
        </li>
        <li className="grid grid-cols-[1fr_auto] gap-4 border-b border-border py-3 text-[15px]">
          <span>
            Cost of equity · debt share of capital{betaNote && <span className="text-muted"> · β{betaNote}</span>}
          </span>
          <span className="font-data">
            {formatPercent(wacc.cost_of_equity, 2)} · {formatPercent(wacc.debt_weight)}
          </span>
        </li>
      </ul>
    </div>
  );
}
