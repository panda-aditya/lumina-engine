/**
 * components/DistributionField.tsx
 *
 * The Monte Carlo result drawn as a field of pins, in the "density" shape
 * adityapanda.dev uses for Lumina: each column is a slice of value per
 * share, and the taller the column, the more trials land there. The median
 * and the current price are the two things to look at, so they alone are in
 * the accent colour; everything else is the site's pin greys.
 *
 * The response carries percentiles, not every trial, so the shape is a
 * split normal fitted to them: centred on the median, with its left and
 * right widths set so that 10% of trials fall below P10 and 10% above P90.
 * The caption says so. Values may be zero or negative (a company whose
 * cash flow after stock-based pay is negative), so the scale is linear.
 *
 * With WebGL the field is 3D (components/PinChart.tsx): a ridge of pins whose
 * height is that fitted density, with terraces where the real percentiles
 * fall (the middle 80% and the middle half of trials). This flat SVG is
 * the first paint and the version for devices without WebGL.
 */

"use client";

import { useMemo } from "react";
import PinChart from "@/components/PinChart";
import { distributionShape } from "@/lib/pins/shapes";
import { useNarrow } from "@/lib/pins/support";
import { FanChartPoint } from "@/types";

interface DistributionFieldProps {
  fanChart: FanChartPoint[];
  currentPrice: number;
  nTrials: number;
  isEstimate: boolean;
}

const COLS = 72;
const ROWS = 24;
const PIN_W = 3;
const PIN_H = 19;
const GAP = 6;
const WIDTH = 1352;
const HEIGHT = ROWS * (PIN_H + GAP) - GAP;
const PRICE_PINS = 6;
const Z90 = 1.2816; // standard-normal 90th percentile

const SHADES = ["#3a3e39", "#61665f", "#8a9086"];
const UNLIT = "#171a18";
const ACCENT = "var(--color-accent)";

function pct(fanChart: FanChartPoint[], key: string): number {
  return fanChart.find((p) => p.percentile === key)?.value_per_share ?? 0;
}

/** Centre a label on its column; near either edge, start or end it at the column so it stays inside the field. */
function edgeSafe(x: number): React.CSSProperties {
  if (x > 0.85) return { right: `${Math.max(0, 1 - x) * 100}%`, transform: "translateX(6px)" };
  if (x < 0.15) return { left: `${x * 100}%`, transform: "translateX(-6px)" };
  return { left: `${x * 100}%`, transform: "translateX(-50%)" };
}

function dollars(value: number): string {
  const sign = value < 0 ? "-" : "";
  return `${sign}$${Math.round(Math.abs(value)).toLocaleString("en-US")}`;
}

export interface FieldLayout {
  /** per column, per row (bottom first): a fill colour */
  columns: string[][];
  /** horizontal position, 0..1, of a value on the axis */
  at: (value: number) => number;
}

/** Pure layout, exported for tests. */
export function layoutField(p10: number, p50: number, p90: number, price: number): FieldLayout {
  const span = Math.max(p90 - p10, Math.abs(p50) * 0.2, 1);
  const left = Math.max((p50 - p10) / Z90, span / 40);
  const right = Math.max((p90 - p50) / Z90, span / 40);
  let lo = Math.min(p10 - 1.1 * (p50 - p10), price);
  let hi = Math.max(p90 + 1.1 * (p90 - p50), price);
  if (hi - lo < span) [lo, hi] = [p50 - span, p50 + span];
  const pad = (hi - lo) * 0.04;
  lo -= pad;
  hi += pad;
  const step = (hi - lo) / COLS;
  const column = (v: number) => Math.min(COLS - 1, Math.max(0, Math.floor((v - lo) / step)));
  const medianCol = column(p50);
  const priceCol = column(price);

  const columns: string[][] = [];
  for (let c = 0; c < COLS; c++) {
    const v = lo + step * (c + 0.5);
    // The median's own column is the peak, whichever side of the median its centre falls.
    const z = c === medianCol ? 0 : (v - p50) / (v < p50 ? left : right);
    const lit = Math.round(Math.exp(-0.5 * z * z) * ROWS);
    const pins: string[] = [];
    for (let r = 0; r < ROWS; r++) {
      if (c === priceCol && r < PRICE_PINS) pins.push(ACCENT);
      else if (r >= lit) pins.push(UNLIT);
      else if (c === medianCol) pins.push(ACCENT);
      else pins.push(SHADES[Math.min(2, Math.floor((r / lit) * 3))]);
    }
    columns.push(pins);
  }
  return { columns, at: (v) => (column(v) * ((WIDTH - PIN_W) / (COLS - 1)) + PIN_W / 2) / WIDTH };
}

interface Label {
  key: string;
  text: string;
  x: number;
  accent: boolean;
}

export default function DistributionField({ fanChart, currentPrice, nTrials, isEstimate }: DistributionFieldProps) {
  const narrow = useNarrow();
  const shape = useMemo(
    () => (fanChart.length ? distributionShape(fanChart, currentPrice, narrow) : null),
    [fanChart, currentPrice, narrow],
  );
  if (!fanChart.length) return null;
  const [p10, p50, p90] = ["P10", "P50", "P90"].map((k) => pct(fanChart, k));
  const summary =
    `Value per share across ${nTrials.toLocaleString("en-US")} trials: median ${dollars(p50)}, ` +
    `80% between ${dollars(p10)} and ${dollars(p90)}; the price is ${dollars(currentPrice)}.`;
  return (
    <figure className="m-0" aria-label={summary}>
      <PinChart
        shape={shape}
        name="Value distribution"
        height="clamp(340px, 36vw, 540px)"
        bloom
        dim={isEstimate}
        fallback={
          <FlatField fanChart={fanChart} currentPrice={currentPrice} isEstimate={isEstimate} summary={summary} />
        }
      />
      <figcaption className="mt-5 text-xs uppercase text-muted">
        {nTrials.toLocaleString("en-US")} trials · height is how many land at each value, a shape fitted to their 10th,
        50th and 90th percentiles · steps mark the middle 80% and the middle half
      </figcaption>
    </figure>
  );
}

/** The flat field: first paint, and devices without WebGL. */
function FlatField({
  fanChart,
  currentPrice,
  isEstimate,
  summary,
}: {
  fanChart: FanChartPoint[];
  currentPrice: number;
  isEstimate: boolean;
  summary: string;
}) {
  const [p10, p50, p90] = ["P10", "P50", "P90"].map((k) => pct(fanChart, k));
  const { columns, at } = layoutField(p10, p50, p90, currentPrice);
  const xStep = (WIDTH - PIN_W) / (COLS - 1);

  const median: Label = { key: "p50", text: `Median ${dollars(p50)}`, x: at(p50), accent: true };
  const price: Label = { key: "price", text: `Price ${dollars(currentPrice)}`, x: at(currentPrice), accent: true };
  // The price label moves above the field when it would collide with the median's.
  const priceOnTop = Math.abs(price.x - median.x) < 0.18;
  const bottom: Label[] = [median, ...(priceOnTop ? [] : [price])];
  for (const [key, value] of [
    ["P10", p10],
    ["P90", p90],
  ] as const) {
    const x = at(value);
    if ([median, price].every((l) => Math.abs(l.x - x) >= 0.12)) {
      bottom.push({ key, text: `${key} ${dollars(value)}`, x, accent: false });
    }
  }

  return (
    <div className={`transition-opacity ${isEstimate ? "opacity-70" : ""}`}>
      <div className="relative" style={{ paddingTop: priceOnTop ? 28 : 0 }}>
        {priceOnTop && (
          <span
            className="font-data absolute top-0 whitespace-nowrap text-xs"
            style={{ ...edgeSafe(price.x), color: ACCENT }}
          >
            {price.text}
          </span>
        )}
        <svg className="field block h-auto w-full" viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={summary}>
          {columns.map((pins, c) =>
            pins.map((fill, r) => (
              <rect
                key={`${c}-${r}`}
                x={c * xStep}
                y={HEIGHT - PIN_H - r * (PIN_H + GAP)}
                width={PIN_W}
                height={PIN_H}
                rx={1.5}
                style={{ fill }}
              />
            )),
          )}
        </svg>
        <div className="relative mt-3 h-5" aria-hidden="true">
          {bottom.map((l) => (
            <span
              key={l.key}
              className={`font-data absolute top-0 whitespace-nowrap text-xs ${
                l.accent ? "" : "hidden text-muted sm:inline"
              }`}
              style={{ ...edgeSafe(l.x), color: l.accent ? ACCENT : undefined }}
            >
              {l.text}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}
