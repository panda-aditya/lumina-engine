import { describe, expect, it } from "vitest";
import { computeOptimisticPreview, marginOfSafety, resolveAssumptions } from "@/lib/preview";
import { AssumptionInputs, ValuationResponse } from "@/types";

const DEFAULTS: AssumptionInputs = {
  near_term_growth: null,
  target_fcf_margin: null,
  terminal_growth: 0.025,
  treat_sbc_as_expense: true,
};

// Only the fields the preview reads; the rest of the response is irrelevant here.
const confirmed = {
  base_case_value_per_share: 100,
  fan_chart: [
    { percentile: "P10", value_per_share: 70 },
    { percentile: "P50", value_per_share: 100 },
    { percentile: "P90", value_per_share: 140 },
  ],
  assumptions: {
    near_term_growth: 0.2,
    near_term_growth_source: "base_rate",
    target_fcf_margin: 0.15,
    target_fcf_margin_source: "current",
    terminal_growth: 0.025,
    projection_years: 7,
    projection_years_source: "adaptive",
    treat_sbc_as_expense: true,
    n_trials: 5000,
  },
  company_defaults: {
    near_term_growth: 0.2,
    target_fcf_margin: 0.15,
    target_fcf_margin_source: "current",
    projection_years: 7,
  },
  sensitivities: {
    near_term_growth: 150,
    target_fcf_margin: 400,
    terminal_growth: 2000,
  },
} as unknown as ValuationResponse;

describe("defaultGrowth", () => {
  const withSignals = {
    ...confirmed,
    market_signals: {
      mode: "apply",
      growth_with_market: 0.2,
      growth_without_market: 0.12,
      applied: true,
    },
  } as unknown as ValuationResponse;

  it("keeps the confirmed default in the confirmed mode", () => {
    expect(resolveAssumptions(DEFAULTS, withSignals).near_term_growth).toBe(0.2);
  });

  it("switches to the growth without the market multiple in inform mode, with no round trip", () => {
    const inform: AssumptionInputs = { ...DEFAULTS, sentiment_mode: "inform" };
    expect(resolveAssumptions(inform, withSignals).near_term_growth).toBe(0.12);
    expect(computeOptimisticPreview(withSignals, inform).baseCaseValuePerShare).toBeCloseTo(100 - 150 * 0.08);
  });

  it("also moves the equity risk premium back to the constant in inform mode", () => {
    const withPremium = {
      ...withSignals,
      wacc: { equity_risk_premium: 0.04 },
      sensitivities: { ...confirmed.sensitivities, equity_risk_premium: -900 },
      market_signals: {
        ...withSignals.market_signals,
        equity_risk_premium: { constant: 0.055, nowcast: 0.04, applied: true },
      },
    } as unknown as ValuationResponse;
    const inform: AssumptionInputs = { ...DEFAULTS, sentiment_mode: "inform" };
    expect(computeOptimisticPreview(withPremium, inform).baseCaseValuePerShare).toBeCloseTo(
      100 - 150 * 0.08 - 900 * 0.015,
    );
    expect(computeOptimisticPreview(withPremium, DEFAULTS).isEstimate).toBe(false);
  });
});

describe("computeOptimisticPreview", () => {
  it("is not an estimate when the sliders match the response's assumptions", () => {
    const preview = computeOptimisticPreview(confirmed, DEFAULTS);
    expect(preview.isEstimate).toBe(false);
    expect(preview.baseCaseValuePerShare).toBe(100);
  });

  it("applies the backend's sensitivities to each slider move", () => {
    const preview = computeOptimisticPreview(confirmed, {
      ...DEFAULTS,
      target_fcf_margin: 0.17, // +2 points x 400 = +8
      near_term_growth: 0.19, // -1 point x 150 = -1.5
      terminal_growth: 0.03, // +0.5 points x 2000 = +10
    });
    expect(preview.isEstimate).toBe(true);
    expect(preview.baseCaseValuePerShare).toBeCloseTo(116.5, 10);
    expect(preview.fanChart.map((p) => p.value_per_share)).toEqual(
      [86.5, 116.5, 156.5].map((v) => expect.closeTo(v, 10)),
    );
  });

  it("measures moves from the assumptions the response was computed with, not from the request", () => {
    // The response used an explicit 25% margin; resetting the slider (null)
    // means the company default of 15%: a 10-point move down.
    const explicit = {
      ...confirmed,
      assumptions: {
        ...confirmed.assumptions,
        target_fcf_margin: 0.25,
        target_fcf_margin_source: "user",
      },
    } as ValuationResponse;
    const preview = computeOptimisticPreview(explicit, DEFAULTS);
    expect(preview.isEstimate).toBe(true);
    expect(preview.baseCaseValuePerShare).toBeCloseTo(60, 10);
  });

  it("moves a value floored at zero from where it really is, and floors the result", () => {
    // Equity of -$500 over 100 shares: -$5 a share, shown as $0.
    const belowZero = {
      ...confirmed,
      base_case_value_per_share: 0,
      fan_chart: [
        { percentile: "P10", value_per_share: 0 },
        { percentile: "P90", value_per_share: 3 },
      ],
      pipeline: { equity_value: -500, diluted_shares: 100 },
    } as unknown as ValuationResponse;
    const small = computeOptimisticPreview(belowZero, { ...DEFAULTS, target_fcf_margin: 0.16 }); // +$4
    expect(small.baseCaseValuePerShare).toBe(0);
    expect(small.fanChart[0].value_per_share).toBeCloseTo(4);
    expect(small.fanChart[1].value_per_share).toBeCloseTo(7);
    const large = computeOptimisticPreview(belowZero, { ...DEFAULTS, target_fcf_margin: 0.17 }); // +$8
    expect(large.baseCaseValuePerShare).toBeCloseTo(3);
    const lower = computeOptimisticPreview(belowZero, { ...DEFAULTS, target_fcf_margin: 0.13 }); // -$8
    expect(lower.fanChart.map((p) => p.value_per_share)).toEqual([0, 0]);
  });

  it("waits for the backend when the SBC treatment changes", () => {
    const preview = computeOptimisticPreview(confirmed, {
      ...DEFAULTS,
      treat_sbc_as_expense: false,
    });
    expect(preview.isEstimate).toBe(true);
    expect(preview.baseCaseValuePerShare).toBe(100);
  });
});

describe("resolveAssumptions", () => {
  it("fills unset sliders with the company's defaults", () => {
    expect(resolveAssumptions(DEFAULTS, confirmed)).toEqual({
      near_term_growth: 0.2,
      target_fcf_margin: 0.15,
      terminal_growth: 0.025,
      treat_sbc_as_expense: true,
    });
    expect(resolveAssumptions({ ...DEFAULTS, near_term_growth: 0.05 }, confirmed).near_term_growth).toBe(0.05);
  });
});

describe("marginOfSafety", () => {
  it("is measured from the value shown against the price", () => {
    expect(marginOfSafety(120, 100)).toBeCloseTo(0.2);
    expect(marginOfSafety(80, 100)).toBeCloseTo(-0.2);
    expect(marginOfSafety(80, 0)).toBe(0);
  });
});
