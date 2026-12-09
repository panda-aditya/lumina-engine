/**
 * components/CalculationStepper.tsx
 *
 * The valuation, step by step, with the backend's real intermediate
 * figures (`PipelineBreakdown`): revenue → free cash flow → present value
 * of the forecast → terminal value → equity bridge → value per share.
 * Numbering is earned: this is the actual order of the calculation.
 *
 * Figures from the last confirmed response; while a slider preview is
 * active they are dimmed and marked "~" until the backend confirms.
 */

"use client";

import { motion } from "framer-motion";
import { useAnimatedNumber } from "@/hooks/useAnimatedNumber";
import { formatCompactCurrency, formatPercent, formatPrice, formatShares } from "@/lib/format";
import { AppliedAssumptions, PipelineBreakdown, WACCBreakdown } from "@/types";

interface CalculationStepperProps {
  pipeline: PipelineBreakdown;
  wacc: WACCBreakdown;
  assumptions: AppliedAssumptions;
  valuePerShare: number;
  isEstimate: boolean;
}

function AnimatedFigure({ value, format }: { value: number; format: (v: number) => string }) {
  const animated = useAnimatedNumber(value);
  return <>{format(animated)}</>;
}

const SHARE_SOURCES: Record<PipelineBreakdown["shares_source"], string> = {
  sec_diluted: "diluted, latest filing",
  sec_cover_page: "cover page, latest filing",
  market_data: "market data",
};

export default function CalculationStepper({
  pipeline: p,
  wacc,
  assumptions,
  valuePerShare,
  isEstimate,
}: CalculationStepperProps) {
  const lastYear = p.base_fiscal_year + p.projection_years;
  // Growth spending the terminal value no longer needs, added to the final year's margin.
  const release = p.terminal_fcf_margin - assumptions.target_fcf_margin;
  const steps = [
    {
      n: "01",
      label: "Revenue",
      value: p.final_year_revenue,
      format: formatCompactCurrency,
      caption: `FY${p.base_fiscal_year} ${formatCompactCurrency(p.base_revenue)} → FY${lastYear}, starting at ${formatPercent(assumptions.near_term_growth)} growth`,
    },
    {
      n: "02",
      label: "Free Cash Flow",
      value: p.final_year_fcf,
      format: formatCompactCurrency,
      caption: `FY${lastYear}; margin ${formatPercent(p.starting_fcf_margin)} → ${formatPercent(assumptions.target_fcf_margin)}`,
    },
    {
      n: "03",
      label: "PV of Forecast",
      value: p.pv_fcf,
      format: formatCompactCurrency,
      caption: `${p.projection_years} years of FCF at ${formatPercent(wacc.wacc, 2)} WACC (mid-year)`,
    },
    {
      n: "04",
      label: "PV of Terminal Value",
      value: p.pv_terminal,
      format: formatCompactCurrency,
      caption:
        `${formatPercent(p.terminal_value_share, 0)} of enterprise value · ${formatPercent(assumptions.terminal_growth)} ` +
        `perpetual growth at a ${formatPercent(p.terminal_fcf_margin)} FCF margin` +
        (release > 0.0005 ? ` (${formatPercent(release)} of revenue no longer spent on growth)` : ""),
    },
    {
      n: "05",
      label: "Equity Value",
      value: p.equity_value,
      format: formatCompactCurrency,
      caption: `EV ${formatCompactCurrency(p.enterprise_value)} + cash ${formatCompactCurrency(p.cash_and_investments)} − debt ${formatCompactCurrency(p.total_debt)}${p.minority_interest ? ` − minority ${formatCompactCurrency(p.minority_interest)}` : ""}`,
    },
    {
      n: "06",
      label: "Per Share",
      value: valuePerShare,
      format: formatPrice,
      caption:
        `÷ ${formatShares(p.diluted_shares)} shares (${SHARE_SOURCES[p.shares_source]})` +
        (p.equity_value < 0 ? " · below zero, so $0: a share can't be worth less" : ""),
    },
  ];

  return (
    <div className="card rounded-2xl p-6">
      <div className="flex items-center justify-between">
        <h2 className="font-data text-xs font-normal uppercase tracking-[0.08em] text-muted">Valuation Pipeline</h2>
        <motion.span
          animate={{ opacity: isEstimate ? 1 : 0 }}
          transition={{ duration: 0.2 }}
          className="text-xs uppercase tracking-wide text-muted"
        >
          live estimate
        </motion.span>
      </div>

      <div className="mt-6 grid grid-cols-1 gap-6 sm:grid-cols-3">
        {steps.map((step) => (
          <div key={step.n} className="relative flex flex-col">
            <div className="flex items-center gap-2">
              <span className="font-data flex h-6 w-6 items-center justify-center rounded-full border border-border bg-canvas text-xs text-muted">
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
            <p className="font-data mt-1 text-xs leading-snug text-muted">{step.caption}</p>
          </div>
        ))}
      </div>

      {p.balance_sheet_as_of && (
        <p className="mt-5 text-xs text-muted">
          Balance sheet as of {p.balance_sheet_as_of}
          {p.shares_as_of ? ` · shares as of ${p.shares_as_of}` : ""}.
        </p>
      )}
    </div>
  );
}
