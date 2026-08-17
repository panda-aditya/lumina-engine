/**
 * lib/preview.ts
 *
 * Zero-latency slider feedback: while the debounced backend call is in
 * flight (or hasn't fired yet), this computes a *rough client-side
 * estimate* of how the valuation shifts, by rescaling the last confirmed
 * backend response using closed-form DCF sensitivities — not by
 * re-running cohort decay or Monte Carlo in the browser.
 *
 * This is deliberately an approximation, not a re-implementation of the
 * backend's math, and every value produced here is tagged `isEstimate:
 * true` so the UI can visually distinguish "live preview" from
 * "confirmed" (see the pulsing dot in MetricsGrid/FanChart). Two of the
 * three sliders have a exact analytical basis; the third is a documented
 * heuristic:
 *
 * - Target FCF Margin: FCF = revenue * margin in every projected year, so
 *   enterprise value scales ~linearly with margin, holding revenue fixed.
 *   This is exact for a fixed revenue trajectory.
 * - Terminal Growth: terminal value = terminal_fcf / (wacc - g), so its
 *   sensitivity to g is exact; we blend it against enterprise value using
 *   a documented estimate of the terminal value's typical ~65% share of a
 *   5-year SaaS DCF (this share varies by company; it is an approximation).
 * - Gross Churn: changes the entire cohort/MRR trajectory, which this
 *   preview cannot recompute without the backend. We apply a documented,
 *   conservative elasticity as a rough stand-in pending the confirmed
 *   response.
 */

import { AssumptionInputs, FanChartPoint, ValuationResponse } from "@/types";

const TERMINAL_VALUE_SHARE_ESTIMATE = 0.65;
const CHURN_ELASTICITY_ESTIMATE = -2.2;

// Clamp the combined multiplier to a sane range so a fast, large drag
// can't produce an absurd preview before the real numbers land.
const MIN_MULTIPLIER = 0.15;
const MAX_MULTIPLIER = 4.0;

export interface PreviewResult {
  baseCaseValuePerShare: number;
  fanChart: FanChartPoint[];
  isEstimate: boolean;
}

export function computeOptimisticPreview(
  confirmed: ValuationResponse,
  confirmedAssumptions: AssumptionInputs,
  rawAssumptions: AssumptionInputs
): PreviewResult {
  const marginBase = Math.max(confirmedAssumptions.target_fcf_margin, 0.01);
  const marginFactor = 1 + (rawAssumptions.target_fcf_margin - confirmedAssumptions.target_fcf_margin) / marginBase;

  const wacc = confirmed.wacc.wacc;
  const g0 = confirmedAssumptions.terminal_growth;
  const g1 = rawAssumptions.terminal_growth;
  const terminalFactor = (wacc - g0) / Math.max(wacc - g1, 0.001);
  const growthFactor = 1 + TERMINAL_VALUE_SHARE_ESTIMATE * (terminalFactor - 1);

  const churnDelta = rawAssumptions.gross_churn_annual - confirmedAssumptions.gross_churn_annual;
  const churnFactor = 1 + CHURN_ELASTICITY_ESTIMATE * churnDelta;

  const rawMultiplier = marginFactor * growthFactor * churnFactor;
  const multiplier = Math.min(Math.max(rawMultiplier, MIN_MULTIPLIER), MAX_MULTIPLIER);

  const assumptionsUnchanged =
    rawAssumptions.target_fcf_margin === confirmedAssumptions.target_fcf_margin &&
    rawAssumptions.gross_churn_annual === confirmedAssumptions.gross_churn_annual &&
    rawAssumptions.terminal_growth === confirmedAssumptions.terminal_growth;

  return {
    baseCaseValuePerShare: confirmed.base_case_value_per_share * multiplier,
    fanChart: confirmed.fan_chart.map((point) => ({
      ...point,
      value_per_share: point.value_per_share * multiplier,
    })),
    isEstimate: !assumptionsUnchanged,
  };
}
