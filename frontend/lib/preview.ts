/**
 * lib/preview.ts
 *
 * Instant slider feedback while the debounced backend call is pending.
 *
 * The backend returns, with every valuation, the assumptions it actually
 * used and the derivative of value per share with respect to each slider
 * (`sensitivities`, computed from the same DCF). The preview is a
 * first-order estimate from those:
 *
 *   value ≈ confirmed value + Σ sensitivity_i × (slider_i − confirmed_i)
 *
 * It is exact for the target margin (value is linear in it) and a close
 * approximation for small growth and terminal-growth moves. The shift is
 * applied to the value before it is floored at zero (equity value ÷ shares,
 * which can be negative), and the result floored again. Switching the
 * market-signal mode moves the default growth and the equity risk premium;
 * the premium's effect is first-order too, so it is only a rough estimate
 * until the backend answers. Every
 * previewed figure is flagged `isEstimate` so the UI marks it with "~".
 * The baseline is the response's own `assumptions`, so a stale response
 * can never be shown as if it matched the current sliders.
 */

import { AssumptionInputs, FanChartPoint, ValuationResponse } from "@/types";

export interface ResolvedAssumptions {
  near_term_growth: number;
  target_fcf_margin: number;
  terminal_growth: number;
  treat_sbc_as_expense: boolean;
}

export interface PreviewResult {
  baseCaseValuePerShare: number;
  fanChart: FanChartPoint[];
  isEstimate: boolean;
}

const EPSILON = 1e-9;

/** The default near-term growth under the requested market-signal mode.
 * The response reports growth with and without the market multiple, so
 * switching modes needs no round trip. */
export function defaultGrowth(inputs: AssumptionInputs, confirmed: ValuationResponse): number {
  const signals = confirmed.market_signals;
  const mode = inputs.sentiment_mode ?? "apply";
  if (!signals || mode === signals.mode) return confirmed.company_defaults.near_term_growth;
  return mode === "apply" && signals.growth_with_market !== null
    ? signals.growth_with_market
    : signals.growth_without_market;
}

/** How far the equity risk premium moves when the requested market-signal
 * mode differs from the confirmed one: the market's nowcast in "apply"
 * mode, the constant in "inform" mode. */
export function equityRiskPremiumShift(inputs: AssumptionInputs, confirmed: ValuationResponse): number {
  const signals = confirmed.market_signals;
  const signal = signals?.equity_risk_premium;
  const mode = inputs.sentiment_mode ?? "apply";
  if (!signal || mode === signals.mode) return 0;
  const target = mode === "apply" && signal.nowcast !== null ? signal.nowcast : signal.constant;
  return target - confirmed.wacc.equity_risk_premium;
}

/** Slider values with unset (null) assumptions filled in from the company's defaults. */
export function resolveAssumptions(inputs: AssumptionInputs, confirmed: ValuationResponse): ResolvedAssumptions {
  return {
    near_term_growth: inputs.near_term_growth ?? defaultGrowth(inputs, confirmed),
    target_fcf_margin: inputs.target_fcf_margin ?? confirmed.company_defaults.target_fcf_margin,
    terminal_growth: inputs.terminal_growth,
    treat_sbc_as_expense: inputs.treat_sbc_as_expense,
  };
}

export function computeOptimisticPreview(confirmed: ValuationResponse, inputs: AssumptionInputs): PreviewResult {
  const applied = confirmed.assumptions;
  const unchanged = {
    baseCaseValuePerShare: confirmed.base_case_value_per_share,
    fanChart: confirmed.fan_chart,
  };

  // Toggling SBC changes the company's FCF history (and its default
  // margin), which no local derivative captures: wait for the backend.
  if (inputs.treat_sbc_as_expense !== applied.treat_sbc_as_expense) {
    return { ...unchanged, isEstimate: true };
  }

  const raw = resolveAssumptions(inputs, confirmed);
  const deltas = {
    near_term_growth: raw.near_term_growth - applied.near_term_growth,
    target_fcf_margin: raw.target_fcf_margin - applied.target_fcf_margin,
    terminal_growth: raw.terminal_growth - applied.terminal_growth,
    equity_risk_premium: equityRiskPremiumShift(inputs, confirmed),
  };
  const isEstimate = Object.values(deltas).some((d) => Math.abs(d) > EPSILON);
  if (!isEstimate) return { ...unchanged, isEstimate: false };

  const s = confirmed.sensitivities;
  const shift =
    s.near_term_growth * deltas.near_term_growth +
    s.target_fcf_margin * deltas.target_fcf_margin +
    s.terminal_growth * deltas.terminal_growth +
    (s.equity_risk_premium ?? 0) * deltas.equity_risk_premium;

  return {
    baseCaseValuePerShare: Math.max(unflooredValuePerShare(confirmed) + shift, 0),
    fanChart: confirmed.fan_chart.map((point) => ({
      ...point,
      value_per_share: Math.max(point.value_per_share + shift, 0),
    })),
    isEstimate: true,
  };
}

/** Value per share before the floor at zero: equity value ÷ diluted shares. */
function unflooredValuePerShare(confirmed: ValuationResponse): number {
  const p = confirmed.pipeline;
  return p && p.diluted_shares > 0 ? p.equity_value / p.diluted_shares : confirmed.base_case_value_per_share;
}

export function marginOfSafety(valuePerShare: number, price: number): number {
  return price ? (valuePerShare - price) / price : 0;
}
