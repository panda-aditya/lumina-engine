/**
 * components/MarketExpectations.tsx
 *
 * Reverse DCF ("expectations investing"): instead of asserting a fair
 * value, ask what today's price requires. Two readings, each solved with
 * every other assumption held at its current setting, over a forecast of
 * at least 10 years (`window_years`), so that a price assuming long
 * growth isn't read as growth that must all happen in five:
 *
 * - the revenue growth the price implies, as an average a year over the
 *   window, next to the model's own average over the same window; the
 *   company's recent growth is the reference for whether that pace has
 *   been achieved;
 * - the FCF margin the price implies by the end of the window, next to
 *   today's margin.
 *
 * No buy/sell verdict: the reader judges whether the implied numbers are
 * plausible for this company.
 */

"use client";

import { motion } from "framer-motion";
import { useAnimatedNumber } from "@/hooks/useAnimatedNumber";
import { formatPercent } from "@/lib/format";
import { AppliedAssumptions, CompanyMetrics, MarketExpectations as Expectations } from "@/types";

interface MarketExpectationsProps {
  ticker: string;
  expectations: Expectations;
  metrics: CompanyMetrics;
  assumptions: AppliedAssumptions;
  isEstimate: boolean;
}

function Comparison({
  label,
  implied,
  impliedCaption,
  reference,
  referenceLabel,
  referenceCaption,
}: {
  label: string;
  implied: number | null;
  impliedCaption: string;
  reference: number | null;
  referenceLabel: string;
  referenceCaption: string;
}) {
  const animated = useAnimatedNumber((implied ?? 0) * 100);
  return (
    <div className="grid grid-cols-2 gap-3">
      <div className="rounded-xl border border-border bg-canvas p-4">
        <div className="text-[11px] uppercase tracking-wide text-muted">{label}</div>
        {implied === null ? (
          <div className="font-data mt-1 text-xl font-semibold text-negative">Out of range</div>
        ) : (
          <div className="font-data mt-1 text-3xl font-semibold text-ink">{animated.toFixed(1)}%</div>
        )}
        <div className="mt-1 text-[11px] text-muted">{impliedCaption}</div>
      </div>
      <div className="rounded-xl border border-border bg-canvas p-4">
        <div className="text-[11px] uppercase tracking-wide text-muted">{referenceLabel}</div>
        <div className="font-data mt-1 text-3xl font-semibold text-ink">
          {reference === null ? "—" : formatPercent(reference)}
        </div>
        <div className="mt-1 text-[11px] text-muted">{referenceCaption}</div>
      </div>
    </div>
  );
}

function growthReadout(
  implied: number | null,
  model: number,
  recent: number,
  years: number,
): { text: string; accent: string } {
  if (implied === null) {
    return { text: "No growth rate between -50% and +150% reproduces today's price.", accent: "text-negative" };
  }
  if (implied <= model) {
    return { text: "The price needs no more growth than the model assumes.", accent: "text-positive" };
  }
  if (implied <= recent) {
    return {
      text: `The price needs more growth than the model assumes, but no faster than the company's recent pace, kept up for ${years} years.`,
      accent: "text-accent-c",
    };
  }
  return {
    text: `The price needs faster growth than the company's recent pace, kept up for ${years} years.`,
    accent: "text-negative",
  };
}

export default function MarketExpectations({
  ticker,
  expectations,
  metrics,
  assumptions,
  isEstimate,
}: MarketExpectationsProps) {
  const years = expectations.window_years;
  const readout = growthReadout(
    expectations.implied_revenue_growth,
    expectations.model_revenue_growth,
    metrics.growth_anchor,
    years,
  );
  const recent =
    metrics.recent_revenue_growth === null
      ? `recent growth ${formatPercent(metrics.growth_anchor)}`
      : `recent growth ${formatPercent(metrics.growth_anchor)}, last year ${formatPercent(metrics.recent_revenue_growth)}`;

  return (
    <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="card rounded-2xl p-6">
      <div className="flex items-baseline justify-between">
        <h2 className="text-sm font-semibold text-ink">What the Market Is Pricing In</h2>
        {isEstimate && <span className="text-[11px] uppercase tracking-wide text-muted">updating…</span>}
      </div>
      <p className="mt-1 text-[11px] text-muted">
        Reverse DCF: the growth, or the margin, at which this model agrees with {ticker}&apos;s current price — each
        solved over {years} years with the other assumptions held at their current settings.
      </p>

      <div className="mt-5 flex flex-col gap-3">
        <Comparison
          label="Price implies"
          implied={expectations.implied_revenue_growth}
          impliedCaption={
            expectations.implied_near_term_growth === null
              ? `revenue growth a year, for ${years} years`
              : `revenue growth a year for ${years} years: ${formatPercent(expectations.implied_near_term_growth)} next year, fading to ${formatPercent(assumptions.terminal_growth)}`
          }
          reference={expectations.model_revenue_growth}
          referenceLabel="Model assumes"
          referenceCaption={`a year for ${years} years: ${formatPercent(assumptions.near_term_growth)} next year, fading to ${formatPercent(assumptions.terminal_growth)} · ${ticker}'s ${recent}`}
        />
        <Comparison
          label="Price implies"
          implied={expectations.implied_target_margin}
          impliedCaption={`FCF margin by year ${years}, at ${formatPercent(assumptions.near_term_growth)} near-term growth`}
          reference={metrics.current_fcf_margin}
          referenceLabel="Current FCF margin"
          referenceCaption="last 3 fiscal years, revenue-weighted"
        />
      </div>

      <p className={`mt-4 text-sm font-medium ${readout.accent}`}>{readout.text}</p>
      <p className="mt-2 text-[11px] leading-snug text-muted">
        A DCF can&apos;t settle what a stock is worth. This reframes the question from &quot;is the model right&quot; to
        &quot;are the market&apos;s implied assumptions plausible for this company&quot;.
      </p>
    </motion.div>
  );
}
