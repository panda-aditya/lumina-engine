/**
 * lib/format.ts
 *
 * Number formatting shared by every component.
 */

export function formatPrice(value: number): string {
  const sign = value < 0 ? "-" : "";
  return `${sign}$${Math.abs(value).toFixed(2)}`;
}

/** $1.23T / $4.56B / $7.8M / $910 */
export function formatCompactCurrency(value: number, digits: number = 1): string {
  const abs = Math.abs(value);
  const sign = value < 0 ? "-" : "";
  if (abs >= 1e12) return `${sign}$${(abs / 1e12).toFixed(2)}T`;
  if (abs >= 1e9) return `${sign}$${(abs / 1e9).toFixed(digits + 1)}B`;
  if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(digits)}M`;
  return `${sign}$${abs.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
}

export function formatPercent(value: number, decimals: number = 1): string {
  return `${(value * 100).toFixed(decimals)}%`;
}

export function formatSignedPercent(value: number, decimals: number = 1): string {
  return `${value >= 0 ? "+" : ""}${(value * 100).toFixed(decimals)}%`;
}

export function formatShares(value: number): string {
  if (value >= 1e9) return `${(value / 1e9).toFixed(2)}B`;
  return `${(value / 1e6).toFixed(1)}M`;
}

/** Whole dollars for headlines: $139, $1,097; cents only under $10 ($4.25). */
export function formatHeadlinePrice(value: number): string {
  const sign = value < 0 ? "-" : "";
  const abs = Math.abs(value);
  if (abs < 10) return `${sign}$${abs.toFixed(2).replace(/\.00$/, "")}`;
  return `${sign}$${Math.round(abs).toLocaleString("en-US")}`;
}

// Brands written in capitals on purpose, which title-casing would spoil.
const KEEP_CAPS = new Set(["NVIDIA", "IBM", "AMD", "NIKE", "3M"]);

/**
 * A company's everyday name from its SEC name, for a sentence:
 * "COSTCO WHOLESALE CORP /NEW" -> "Costco Wholesale", "AMAZON.COM, INC." -> "Amazon", "Apple Inc." -> "Apple".
 */
export function displayName(secName: string): string {
  let name = secName
    .replace(/\s*\/[A-Z]{2,}\/?\s*$/i, "")
    .replace(/[,\s]+(inc|incorporated|corp|corporation|co|company|ltd|limited|plc|llc|lp)\.?$/i, "")
    .replace(/\.com$/i, "")
    .replace(/[,\s]+$/, "")
    .trim();
  if (!name) return secName.trim();
  const shouting = name === name.toUpperCase() && /[A-Z]{2}/.test(name);
  if (shouting && !KEEP_CAPS.has(name)) {
    name = name.toLowerCase().replace(/(^|[\s\-.])([a-z])/g, (_, sep: string, ch: string) => sep + ch.toUpperCase());
  }
  return name;
}

/** 1 -> "1st", 22 -> "22nd", 13 -> "13th" */
export function formatOrdinal(n: number): string {
  const lastTwo = n % 100;
  if (lastTwo >= 11 && lastTwo <= 13) return `${n}th`;
  return `${n}${{ 1: "st", 2: "nd", 3: "rd" }[n % 10] ?? "th"}`;
}
