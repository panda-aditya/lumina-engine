/**
 * components/MarketExpectations.tsx
 *
 * The reverse-DCF ("expectations investing") result, given prominent
 * placement because it's the most decision-relevant output this tool
 * produces. A standard DCF's headline "-51% overvalued" reads as a
 * confident verdict a naive 5-year model can't actually justify for a
 * high-multiple growth stock — reverse DCF instead answers "what would I
 * need to believe for today's price to make sense," which is a question
 * that's genuinely answerable and genuinely useful for a real buy/sell
 * decision, regardless of sector.
 *
 * Deliberately does NOT render a verdict ("cheap"/"expensive") — it shows
 * the implied rate next to the company's own historical rate and lets the
 * reader make the actual judgment call themselves, which is the entire
 * point of the technique.
 */

"use client";

import { motion } from "framer-motion";
import { useAnimatedNumber } from "@/hooks/useAnimatedNumber";

interface MarketExpectationsProps {
  ticker: string;
  impliedTerminalGrowth: number | null;
  historicalRevenueCagr: number;
  isEstimate: boolean;
}

export default function MarketExpectations({
  ticker,
  impliedTerminalGrowth,
  historicalRevenueCagr,
  isEstimate,
}: MarketExpectationsProps) {
  const animatedImplied = useAnimatedNumber((impliedTerminalGrowth ?? 0) * 100);
  const animatedHistorical = useAnimatedNumber(historicalRevenueCagr * 100);

  const unreachable = impliedTerminalGrowth === null;
  const ratio = !unreachable && historicalRevenueCagr > 0 ? impliedTerminalGrowth! / historicalRevenueCagr : null;

  let readOut: string;
  let readOutAccent: string;
  if (unreachable) {
    readOut = "Beyond any reasonable perpetual growth assumption";
    readOutAccent = "text-negative";
  } else if (ratio !== null && ratio > 0.9) {
    readOut = "The market is pricing in growth close to — or exceeding — this company's own history, indefinitely";
    readOutAccent = "text-negative";
  } else if (ratio !== null && ratio > 0.4) {
    readOut = "A meaningful step down from historical growth, but still a real bet on durability";
    readOutAccent = "text-accent-c";
  } else {
    readOut = "Well below this company's own historical growth — a conservative implied bar";
    readOutAccent = "text-positive";
  }

  return (
    <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="card rounded-2xl p-6">
      <h2 className="text-sm font-semibold text-ink">What the Market Is Actually Pricing In</h2>
      <p className="mt-1 text-[11px] text-muted">
        Reverse DCF: the perpetual growth rate that would make this model agree with {ticker}&apos;s current price —
        holding WACC and margin fixed. Compare it to the company&apos;s own track record and judge for yourself.
      </p>

      <div className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div className="rounded-xl border border-border bg-canvas p-4">
          <div className="text-[11px] uppercase tracking-wide text-muted">Market implies</div>
          {unreachable ? (
            <div className="font-data mt-1 text-2xl font-semibold text-negative">Not reachable</div>
          ) : (
            <div className="font-data mt-1 text-3xl font-semibold text-ink">
              {isEstimate && <span className="text-muted">~</span>}
              {animatedImplied.toFixed(1)}%
            </div>
          )}
          <div className="mt-1 text-[11px] text-muted">perpetual growth, forever</div>
        </div>
        <div className="rounded-xl border border-border bg-canvas p-4">
          <div className="text-[11px] uppercase tracking-wide text-muted">{ticker}&apos;s own history</div>
          <div className="font-data mt-1 text-3xl font-semibold text-ink">{animatedHistorical.toFixed(1)}%</div>
          <div className="mt-1 text-[11px] text-muted">historical revenue CAGR</div>
        </div>
      </div>

      <p className={`mt-4 text-sm font-medium ${readOutAccent}`}>{readOut}</p>
      <p className="mt-2 text-[11px] leading-snug text-muted">
        No DCF can definitively price a high-growth stock — this reframes the question from &quot;is the model
        right&quot; to &quot;is the market&apos;s implicit assumption plausible,&quot; which is the actual investment
        judgment call.
      </p>
    </motion.div>
  );
}
