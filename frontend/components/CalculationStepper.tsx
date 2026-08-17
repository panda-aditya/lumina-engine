/**
 * components/CalculationStepper.tsx
 *
 * The signature element of this dashboard: a live, step-by-step breakdown
 * of the valuation pipeline — Starting MRR -> Cohort Decay -> FCF
 * Projection -> DCF Discounting -> Monte Carlo Distribution — with real
 * intermediate figures from the backend (see backend/main.py's
 * `PipelineBreakdown`), not illustrative placeholders. Numbering here is
 * earned: this genuinely is a fixed-order data pipeline, not a decorative
 * 01/02/03 treatment.
 *
 * Values animate smoothly toward each new number (useAnimatedNumber)
 * rather than snapping, and carry a small "~" + dimmed treatment while
 * `isEstimate` is true (the zero-latency client-side preview, ahead of
 * the debounced backend confirmation landing).
 */

"use client";

import { motion } from "framer-motion";
import { useAnimatedNumber } from "@/hooks/useAnimatedNumber";
import { PipelineBreakdown, WACCBreakdown } from "@/types";

interface CalculationStepperProps {
  pipeline: PipelineBreakdown;
  wacc: WACCBreakdown;
  baseCaseValuePerShare: number;
  fanChartSpread: { p10: number; p90: number };
  isEstimate: boolean;
}

function formatCompactCurrency(value: number): string {
  if (Math.abs(value) >= 1_000_000_000) return `$${(value / 1_000_000_000).toFixed(2)}B`;
  if (Math.abs(value) >= 1_000_000) return `$${(value / 1_000_000).toFixed(1)}M`;
  return `$${value.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
}

function AnimatedFigure({ value, format }: { value: number; format: (v: number) => string }) {
  const animated = useAnimatedNumber(value);
  return <>{format(animated)}</>;
}

export default function CalculationStepper({
  pipeline,
  wacc,
  baseCaseValuePerShare,
  fanChartSpread,
  isEstimate,
}: CalculationStepperProps) {
  const steps = [
    {
      n: "01",
      label: "Starting MRR",
      value: pipeline.starting_mrr,
      format: formatCompactCurrency,
      caption: "current book of business",
    },
    {
      n: "02",
      label: "Cohort Decay",
      value: pipeline.final_year_arr,
      format: formatCompactCurrency,
      caption: `projected Year-${pipeline.projection_years} ARR`,
    },
    {
      n: "03",
      label: "FCF Projection",
      value: pipeline.pv_fcf,
      format: formatCompactCurrency,
      caption: `PV of ${pipeline.projection_years}-year free cash flow`,
    },
    {
      n: "04",
      label: "DCF Discounting",
      value: baseCaseValuePerShare,
      format: (v: number) => `$${v.toFixed(2)}`,
      caption: `at ${(wacc.wacc * 100).toFixed(2)}% WACC · PV terminal ${formatCompactCurrency(pipeline.pv_terminal)}`,
    },
    {
      n: "05",
      label: "Monte Carlo Distribution",
      value: fanChartSpread.p90 - fanChartSpread.p10,
      format: (v: number) => `± ${formatCompactCurrency(v / 2)}`,
      caption: `P10 ${formatCompactCurrency(fanChartSpread.p10)} — P90 ${formatCompactCurrency(fanChartSpread.p90)}`,
    },
  ];

  return (
    <div className="card rounded-2xl p-6">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-medium text-ink">Valuation Pipeline</h2>
        <motion.span
          animate={{ opacity: isEstimate ? 1 : 0 }}
          transition={{ duration: 0.2 }}
          className="text-[11px] uppercase tracking-wide text-accent"
        >
          live estimate
        </motion.span>
      </div>

      <div className="relative mt-6 grid grid-cols-1 gap-4 sm:grid-cols-5 sm:gap-0">
        {/* connecting flow line, desktop only */}
        <div className="pointer-events-none absolute left-0 right-0 top-[22px] hidden h-px bg-border sm:block" />
        <motion.div
          className="pointer-events-none absolute top-[22px] hidden h-px bg-gradient-to-r from-accent/0 via-accent to-accent/0 sm:block"
          style={{ width: "20%" }}
          animate={{ left: ["0%", "80%"] }}
          transition={{ duration: 2.4, repeat: Infinity, ease: "linear" }}
        />

        {steps.map((step, i) => (
          <div key={step.n} className={`relative flex flex-col ${i > 0 ? "sm:pl-4" : ""} ${i < steps.length - 1 ? "sm:pr-4" : ""}`}>
            <div className="flex items-center gap-2">
              <span className="font-data flex h-6 w-6 items-center justify-center rounded-full border border-border bg-canvas text-[10px] text-muted">
                {step.n}
              </span>
              <span className="text-xs font-medium text-muted">{step.label}</span>
            </div>
            <div
              className={`font-data mt-3 text-xl font-semibold transition-opacity ${
                isEstimate ? "text-ink/60" : "text-ink"
              }`}
            >
              {isEstimate && <span className="text-muted">~</span>}
              <AnimatedFigure value={step.value} format={step.format} />
            </div>
            <p className="font-data mt-1 text-[11px] leading-snug text-muted">{step.caption}</p>
          </div>
        ))}
      </div>
    </div>
  );
}
