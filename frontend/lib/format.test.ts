import { describe, expect, it } from "vitest";
import { formatCompactCurrency, formatPercent, formatPrice, formatShares, formatSignedPercent } from "@/lib/format";

describe("format", () => {
  it("formats prices, including negative values", () => {
    expect(formatPrice(33.034)).toBe("$33.03");
    expect(formatPrice(-21.5)).toBe("-$21.50");
  });

  it("formats compact currency across scales", () => {
    expect(formatCompactCurrency(3.4e12)).toBe("$3.40T");
    expect(formatCompactCurrency(15.27e9)).toBe("$15.27B");
    expect(formatCompactCurrency(-897.04e6)).toBe("-$897.0M");
    expect(formatCompactCurrency(910)).toBe("$910");
  });

  it("formats percentages and share counts", () => {
    expect(formatPercent(0.304)).toBe("30.4%");
    expect(formatSignedPercent(-0.764)).toBe("-76.4%");
    expect(formatSignedPercent(0.05)).toBe("+5.0%");
    expect(formatShares(14.72e9)).toBe("14.72B");
    expect(formatShares(375e6)).toBe("375.0M");
  });
});
