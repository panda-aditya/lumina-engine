import { describe, expect, it } from "vitest";
import {
  displayName,
  formatCompactCurrency,
  formatHeadlinePrice,
  formatOrdinal,
  formatPercent,
  formatPrice,
  formatShares,
  formatSignedPercent,
} from "@/lib/format";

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

  it("formats ordinals, including the teens", () => {
    expect([1, 2, 3, 4, 11, 12, 13, 21, 22, 59, 100, 101, 111].map(formatOrdinal)).toEqual([
      "1st",
      "2nd",
      "3rd",
      "4th",
      "11th",
      "12th",
      "13th",
      "21st",
      "22nd",
      "59th",
      "100th",
      "101st",
      "111th",
    ]);
  });
});

describe("headlines", () => {
  it("rounds to whole dollars, keeping cents under $10", () => {
    expect(formatHeadlinePrice(139.49)).toBe("$139");
    expect(formatHeadlinePrice(1096.73)).toBe("$1,097");
    expect(formatHeadlinePrice(4.25)).toBe("$4.25");
    expect(formatHeadlinePrice(0)).toBe("$0");
  });

  it("turns SEC names into everyday names", () => {
    expect(displayName("Apple Inc.")).toBe("Apple");
    expect(displayName("AMAZON.COM, INC.")).toBe("Amazon");
    expect(displayName("COSTCO WHOLESALE CORP /NEW")).toBe("Costco Wholesale");
    expect(displayName("MICROSOFT CORP")).toBe("Microsoft");
    expect(displayName("NVIDIA CORP")).toBe("NVIDIA");
    expect(displayName("NIKE, Inc.")).toBe("NIKE");
    expect(displayName("UBER TECHNOLOGIES, INC.")).toBe("Uber Technologies");
    expect(displayName("Datadog, Inc.")).toBe("Datadog");
    expect(displayName("SNOWFLAKE INC.")).toBe("Snowflake");
    expect(displayName("Demo SaaS Co.")).toBe("Demo SaaS");
  });
});
