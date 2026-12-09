import { describe, expect, it } from "vitest";
import {
  bandShape,
  cellColour,
  distributionShape,
  fitDistribution,
  luminance,
  revenueShape,
  sensitivityShape,
} from "./shapes";
import type { FanChartPoint, SensitivityPoint, TrajectoryPoint } from "@/types";

const fan = (p10: number, p25: number, p50: number, p75: number, p90: number): FanChartPoint[] =>
  (["P10", "P25", "P50", "P75", "P90"] as const).map((percentile, k) => ({
    percentile,
    value_per_share: [p10, p25, p50, p75, p90][k],
  }));
const AAPL = fan(80.9, 106.2, 138.5, 172.5, 209.1);
const contrast = (a: number, b: number) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
const BG = luminance([11 / 255, 12 / 255, 11 / 255]);

describe("fitDistribution", () => {
  it("puts 10%, 50% and 90% of trials at P10, the median and P90", () => {
    const f = fitDistribution(80.9, 138.5, 209.1, 349.5);
    expect(f.cdf(80.9)).toBeCloseTo(0.1, 2);
    expect(f.cdf(138.5)).toBeCloseTo(0.5, 6);
    expect(f.cdf(209.1)).toBeCloseTo(0.9, 2);
    expect(f.lo).toBeLessThan(80.9);
    expect(f.hi).toBeGreaterThan(349.5);
  });
});

describe("distributionShape", () => {
  const s = distributionShape(AAPL, 349.5, false);
  const mid = Math.floor(s.rows / 2);
  const row = Array.from({ length: s.cols }, (_, i) => s.height[mid * s.cols + i]);
  const peak = row.indexOf(Math.max(...row));

  it("peaks at the median, in the accent", () => {
    expect(s.mask![mid * s.cols + peak]).toBe(1);
    expect(s.read!(peak, mid)).toMatch(/^median \$139/);
  });

  it("marks the price with a line of accent pins on every row", () => {
    const priceCol = s.labels!.find((l) => l.text.startsWith("Price"))!.i;
    for (let j = 0; j < s.rows; j++) expect(s.mask![j * s.cols + priceCol]).toBe(1);
    expect(s.read!(priceCol, 0)).toMatch(/above (99|100)% of trial|above every trial/);
  });

  it("works for a value floored at zero (SNOW-like)", () => {
    const z = distributionShape(fan(0, 0, 0, 20, 41.2), 282.5, true);
    expect(z.height.every(Number.isFinite)).toBe(true);
  });
});

describe("bandShape", () => {
  it("is tallest at the median and steps down through the bands", () => {
    const s = bandShape(AAPL, 349.5, false);
    const mid = Math.floor(s.rows / 2);
    const h = (i: number) => s.height[mid * s.cols + i];
    const median = s.labels!.find((l) => l.text.startsWith("Median"))!.i;
    const heights = Array.from({ length: s.cols }, (_, i) => h(i));
    expect(h(median)).toBe(Math.max(...heights));
    expect(new Set(heights.map((v) => Math.round(v * 10))).size).toBeGreaterThanOrEqual(4);
  });
});

describe("revenueShape", () => {
  const t: TrajectoryPoint[] = [
    { year_label: "2024", revenue: 391e9, free_cash_flow: 108e9, is_projected: false },
    { year_label: "2025", revenue: 416e9, free_cash_flow: 99e9, is_projected: false },
    { year_label: "2026", revenue: 440e9, free_cash_flow: null, is_projected: true },
  ];
  it("draws one block per year, the tallest for the most revenue", () => {
    const s = revenueShape(t, false)!;
    const reads = new Set<string>();
    for (let i = 0; i < s.cols; i++) {
      const r = s.read!(i, 2);
      if (r && !r.startsWith("today")) reads.add(r.slice(0, 4));
    }
    expect([...reads]).toEqual(["2024", "2025", "2026"]);
    expect(Math.max(...s.height)).toBeCloseTo(4.4, 5);
    expect(s.read!(2, 2)).toContain("reported");
  });
});

describe("sensitivity colours", () => {
  it("get lighter with value on both sides of the price, with readable figures on every step", () => {
    for (const side of ["below", "above"] as const) {
      let last = -1;
      for (let k = 0; k <= 20; k++) {
        const c = cellColour(k, 0, 20, 10, side);
        const y = luminance(c.rgb);
        expect(y).toBeGreaterThan(last);
        last = y;
        const text = c.color === "#000" ? 0 : 1;
        expect(contrast(y, text)).toBeGreaterThanOrEqual(4.5);
        // the darkest cell still stands off the page
        expect(contrast(y, BG)).toBeGreaterThanOrEqual(3);
      }
    }
  });

  it("spreads the grid's own range, however far it is from the price", () => {
    const lo = luminance(cellColour(80, 80, 166, 349.5).rgb),
      hi = luminance(cellColour(166, 80, 166, 349.5).rgb);
    expect(contrast(lo, hi)).toBeGreaterThan(3);
  });

  it("adds the price plane only when the price is within reach of the blocks", () => {
    const grid: SensitivityPoint[] = [];
    for (const wacc of [0.08, 0.09, 0.1])
      for (const terminal_growth of [0.02, 0.025, 0.03])
        grid.push({ wacc, terminal_growth, value_per_share: 100 + wacc * 100 + terminal_growth * 1000 });
    expect(sensitivityShape(grid, 150, 0.09, 0.025, false)!.plane).not.toBeNull();
    expect(sensitivityShape(grid, 900, 0.09, 0.025, false)!.plane).toBeNull();
  });
});
