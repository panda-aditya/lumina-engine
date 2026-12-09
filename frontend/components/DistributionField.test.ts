import { describe, expect, it } from "vitest";
import { layoutField } from "@/components/DistributionField";

const ACCENT = "var(--color-accent)";
const UNLIT = "#171a18";
const lit = (pins: string[]) => pins.filter((p) => p !== UNLIT).length;

describe("distribution field", () => {
  it("peaks at the median and marks the price", () => {
    const { columns, at } = layoutField(80.95, 138.54, 209.14, 349.46);
    expect(columns).toHaveLength(72);
    const medianCols = columns.filter((pins) => pins.every((p) => p === ACCENT));
    expect(medianCols).toHaveLength(1);
    expect(lit(medianCols[0])).toBe(Math.max(...columns.map(lit)));
    const priceCol = Math.round(at(349.46) * 71);
    expect(columns[priceCol].slice(0, 6).every((p) => p === ACCENT)).toBe(true);
    expect(at(349.46)).toBeGreaterThan(at(209.14));
  });

  it("keeps a full median column when most trials are at zero", () => {
    const { columns } = layoutField(0, 0, 41.2, 282.53);
    const accentHeights = columns.map((pins) => pins.filter((p) => p === ACCENT).length);
    expect(Math.max(...accentHeights)).toBe(24);
  });
});
