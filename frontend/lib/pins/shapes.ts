/**
 * lib/pins/shapes.ts
 *
 * The charts as grids of pins: for each chart, a pure function from the valuation's numbers to pin heights,
 * colours, the pins in the accent, labels, and what the cursor reads at each pin. lib/pins/engine.ts draws them.
 * Kept free of three.js and the DOM, so they are cheap to test (shapes.test.ts) and to recompute on every
 * slider move.
 */

import type { FanChartPoint, SensitivityPoint, TrajectoryPoint } from "@/types";
import { formatCompactCurrency, formatPercent } from "@/lib/format";

export interface PinView {
  /** turn around the vertical axis, radians; 0 looks straight down the rows */
  azimuth: number;
  /** angle above the floor, radians */
  elevation: number;
  /** how far a drag may turn the view either side, radians */
  turn?: number;
  fov?: number;
  /** >1 stands further back */
  fit?: number;
  /** the tallest pin the view should allow for, world units */
  height?: number;
  /** where the camera looks, as a share of `height` */
  lookY?: number;
  panX?: number;
  panZ?: number;
}

export interface PinLabel {
  text: string;
  /** column and row the label sits on (fractions allowed) */
  i: number;
  j: number;
  /** height in world units; default: just above that pin */
  y?: number;
  accent?: boolean;
  minor?: boolean;
}

export interface PinShape {
  cols: number;
  rows: number;
  /** per pin, row by row: height in world units (a pin is one unit apart from the next) */
  height: Float32Array;
  /** per pin, sRGB 0..1; -1 leaves the pin in the field's own greys */
  color?: Float32Array;
  /** per pin, 0..1: how much of the accent it takes */
  mask?: Float32Array;
  /** pins coloured all the way down (blocks of colour) rather than rising from dark metal to a coloured top */
  solid?: boolean;
  /** a level plane, e.g. the price */
  plane?: { y: number; cols?: number; rows?: number } | null;
  labels?: PinLabel[];
  read?: (i: number, j: number) => string | null;
  view: PinView;
  /** radius of the cursor's light, in pins */
  light?: number;
}

/* ------------------------------------------------------------------------------------------------ */

const clamp = (v: number, a = 0, b = 1) => Math.min(b, Math.max(a, v));
const smoothstep = (a: number, b: number, v: number) => {
  const t = clamp((v - a) / (b - a));
  return t * t * (3 - 2 * t);
};
const hash = (x: number, y: number) => {
  const n = Math.sin(x * 127.1 + y * 311.7) * 43758.5453;
  return n - Math.floor(n);
};

export function dollars(value: number): string {
  const sign = value < 0 ? "-" : "";
  return `${sign}$${Math.round(Math.abs(value)).toLocaleString("en-US")}`;
}

export function pct(fanChart: FanChartPoint[], key: string): number {
  return fanChart.find((p) => p.percentile === key)?.value_per_share ?? 0;
}

const Z90 = 1.2816; // standard-normal 90th percentile

/** Standard normal CDF (Abramowitz-Stegun 7.1.26, |error| < 1.5e-7). */
function phi(z: number): number {
  const s = Math.sign(z),
    a = Math.abs(z) / Math.SQRT2,
    t = 1 / (1 + 0.3275911 * a);
  const erf =
    1 -
    ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-a * a);
  return 0.5 * (1 + s * erf);
}

export interface FittedDistribution {
  lo: number;
  hi: number;
  /** relative density at a value, 1 at the median */
  density: (v: number) => number;
  /** share of trials at or below a value */
  cdf: (v: number) => number;
}

/**
 * The response carries percentiles, not every trial, so the distribution is a split normal fitted to them:
 * centred on the median, its left and right widths set so that 10% of trials fall below P10 and 10% above
 * P90. The axis runs a little past both tails and always includes the price.
 */
export function fitDistribution(p10: number, p50: number, p90: number, price: number): FittedDistribution {
  const span = Math.max(p90 - p10, Math.abs(p50) * 0.2, 1);
  const left = Math.max((p50 - p10) / Z90, span / 40);
  const right = Math.max((p90 - p50) / Z90, span / 40);
  let lo = Math.min(p10 - 1.1 * (p50 - p10), price);
  let hi = Math.max(p90 + 1.1 * (p90 - p50), price);
  if (hi - lo < span) [lo, hi] = [p50 - span, p50 + span];
  // room past both ends, so nothing sits in the fade at the field's edges
  const pad = (hi - lo) * 0.1;
  lo -= pad;
  hi += pad;
  const sd = (v: number) => (v < p50 ? left : right);
  // half the trials on each side of the median, each half normal with its own width
  return {
    lo,
    hi,
    density: (v) => {
      const z = (v - p50) / sd(v);
      return Math.exp(-0.5 * z * z);
    },
    cdf: (v) => phi((v - p50) / sd(v)),
  };
}

/* ---------- colour: lightness for value, hue for which side of the price ---------- */

/** OKLCH to sRGB 0..1 (clamped). */
export function oklch(L: number, C: number, hDeg: number): [number, number, number] {
  const h = (hDeg * Math.PI) / 180,
    a = C * Math.cos(h),
    b = C * Math.sin(h);
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const s = (L - 0.0894841775 * a - 1.291485548 * b) ** 3;
  const lin = [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ];
  return lin.map((c) => {
    const v = clamp(c);
    return v <= 0.0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055;
  }) as [number, number, number];
}

/** WCAG relative luminance of an sRGB colour. */
export function luminance([r, g, b]: [number, number, number]): number {
  const f = (c: number) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
}

const css = ([r, g, b]: [number, number, number]) =>
  `rgb(${Math.round(r * 255)} ${Math.round(g * 255)} ${Math.round(b * 255)})`;

export interface CellColour {
  rgb: [number, number, number];
  background: string;
  color: string;
  /** at or above the price */
  above: boolean;
}

/**
 * A sensitivity cell's colour. Lightness follows the value across the grid's own range, from dark at its lowest
 * cell to light at its highest, so neighbouring cells always differ visibly however far they all are from the
 * price. The hue says which side of the price a cell is on: steel blue below it, ember orange at or above it.
 */
export function cellColour(
  value: number,
  min: number,
  max: number,
  price: number,
  /** for a legend: draw this side of the price whatever the value */
  side?: "above" | "below",
): CellColour {
  const t = max > min ? clamp((value - min) / (max - min)) : 0.5;
  const L = 0.5 + 0.44 * t;
  const above = side ? side === "above" : price > 0 && value >= price;
  const rgb = above ? oklch(L, 0.17 - 0.07 * t, 48) : oklch(L, 0.035 + 0.05 * t, 240);
  // figures in black or white, whichever stands out more (at least 4.5:1 on every step of both ramps)
  const y = luminance(rgb);
  return { rgb, background: css(rgb), color: (y + 0.05) / 0.05 > 1.05 / (y + 0.05) ? "#000" : "#fff", above };
}

/* ---------- 1. the hero: the Monte Carlo distribution as a ridge of pins ---------- */

export function distributionShape(fanChart: FanChartPoint[], price: number, narrow: boolean): PinShape {
  const [p10, p25, p50, p75, p90] = ["P10", "P25", "P50", "P75", "P90"].map((k) => pct(fanChart, k));
  const fit = fitDistribution(p10, p50, p90, price);
  const cols = narrow ? 52 : 88,
    rows = narrow ? 16 : 20,
    N = cols * rows;
  const step = (fit.hi - fit.lo) / cols;
  const col = (v: number) => clamp(Math.floor((v - fit.lo) / step), 0, cols - 1);
  const value = (i: number) => fit.lo + step * (i + 0.5);
  const medianCol = col(p50),
    priceCol = col(price);
  const HMAX = 4.2;
  const height = new Float32Array(N),
    mask = new Float32Array(N);
  for (let j = 0; j < rows; j++) {
    const zc = Math.abs((j - (rows - 1) / 2) / ((rows - 1) / 2));
    const band = 1 - smoothstep(0.42, 0.86, zc);
    for (let i = 0; i < cols; i++) {
      const id = j * cols + i,
        v = value(i);
      let h = i === medianCol ? 1 : fit.density(v);
      // steps at the real percentiles: the middle half of trials, and the middle 80%
      if (v >= p10 && v <= p90) h += 0.06;
      if (v >= p25 && v <= p75) h += 0.07;
      let y = 0.08 + 0.1 * hash(i * 1.37, j * 2.11) + band * HMAX * h;
      if (i === medianCol && band > 0.25) {
        mask[id] = 1;
        y += 0.3;
      }
      if (i === priceCol) {
        mask[id] = 1;
        y = Math.max(y, 0.7);
      }
      height[id] = y;
    }
  }
  const front = rows - 1;
  const labels: PinLabel[] = [{ text: `Median ${dollars(p50)}`, i: medianCol, j: (rows - 1) / 2, accent: true }];
  const near = (a: number, b: number) => Math.abs(a - b) < cols * 0.1;
  // a price near the median is labelled high above the ridge, so the two labels stack instead of colliding
  labels.push({
    text: `Price ${dollars(price)}`,
    i: priceCol,
    j: 1,
    y: near(priceCol, medianCol) ? HMAX + 1.6 : 1.1,
    accent: true,
  });
  for (const [k, v] of [
    ["P10", p10],
    ["P90", p90],
  ] as const)
    if (!narrow && !near(col(v), medianCol) && !near(col(v), priceCol))
      labels.push({ text: `${k} ${dollars(v)}`, i: col(v), j: front, y: 0.2, minor: true });

  return {
    cols,
    rows,
    height,
    mask,
    labels,
    light: narrow ? 2.2 : 2.8,
    read: (i) => {
      const v = value(i),
        p = Math.round(fit.cdf(v) * 100);
      if (i === priceCol)
        return `price ${dollars(price)} · ${p < 1 ? "below every" : p > 99 ? "above every" : `above ${p}% of`} trial`;
      if (i === medianCol) return `median ${dollars(p50)} · half the trials above, half below`;
      return `${dollars(v)} · ${p < 1 ? "under 1%" : p > 99 ? "over 99%" : `${p}%`} of trials at or below`;
    },
    view: {
      azimuth: -0.36,
      elevation: narrow ? 0.62 : 0.5,
      height: HMAX + 0.6,
      fit: narrow ? 1.0 : 0.94,
      lookY: 0.2,
      turn: 0.9,
    },
  };
}

/* ---------- 2. distribution, section 06: the percentile bands as terraces ---------- */

export function bandShape(fanChart: FanChartPoint[], price: number, narrow: boolean): PinShape {
  const [p10, p25, p50, p75, p90] = ["P10", "P25", "P50", "P75", "P90"].map((k) => pct(fanChart, k));
  const fit = fitDistribution(p10, p50, p90, price);
  const cols = narrow ? 44 : 70,
    rows = narrow ? 7 : 9,
    N = cols * rows;
  const step = (fit.hi - fit.lo) / cols;
  const col = (v: number) => clamp(Math.floor((v - fit.lo) / step), 0, cols - 1);
  const value = (i: number) => fit.lo + step * (i + 0.5);
  const medianCol = col(p50),
    priceCol = col(price);
  const height = new Float32Array(N),
    mask = new Float32Array(N);
  const tier = (v: number) => (v >= p25 && v <= p75 ? 2 : v >= p10 && v <= p90 ? 1 : 0);
  for (let j = 0; j < rows; j++)
    for (let i = 0; i < cols; i++) {
      const id = j * cols + i,
        edge = j === 0 || j === rows - 1;
      const t = tier(value(i));
      let y = t === 2 ? 2.2 : t === 1 ? 1.1 : 0.1 + 0.08 * hash(i, j);
      if (edge && t) y *= 0.82;
      if (i === medianCol) {
        mask[id] = 1;
        y = 3.1;
      }
      if (i === priceCol) {
        mask[id] = 1;
        y = Math.max(y, 0.55);
      }
      height[id] = y;
    }
  const labels: PinLabel[] = [
    { text: `Median ${dollars(p50)}`, i: medianCol, j: rows / 2, accent: true },
    {
      text: `Price ${dollars(price)}`,
      i: priceCol,
      j: 0,
      y: Math.abs(priceCol - medianCol) < cols * 0.12 ? 4.4 : 0.95,
      accent: true,
    },
  ];
  const taken = [medianCol, priceCol];
  for (const [k, v] of [
    ["P10", p10],
    ["P25", p25],
    ["P75", p75],
    ["P90", p90],
  ] as const) {
    const c = col(v);
    if (taken.every((t) => Math.abs(t - c) >= cols * (narrow ? 0.2 : 0.09))) {
      labels.push({ text: `${k} ${dollars(v)}`, i: c, j: rows - 1, y: 0.15, minor: true });
      taken.push(c);
    }
  }
  return {
    cols,
    rows,
    height,
    mask,
    labels,
    light: 2.2,
    read: (i) => {
      const v = value(i);
      if (i === priceCol) return `price ${dollars(price)}`;
      if (i === medianCol) return `median ${dollars(p50)}`;
      const t = tier(v);
      if (t === 2) return `P25 to P75 · ${dollars(p25)} to ${dollars(p75)} · the middle half of trials`;
      if (t === 1)
        return v < p50
          ? `P10 to P25 · ${dollars(p10)} to ${dollars(p25)} · 15% of trials`
          : `P75 to P90 · ${dollars(p75)} to ${dollars(p90)} · 15% of trials`;
      return v < p50
        ? `below P10 · under ${dollars(p10)} · 10% of trials`
        : `above P90 · over ${dollars(p90)} · 10% of trials`;
    },
    view: { azimuth: -0.42, elevation: 0.62, height: 3.4, fit: 0.86, lookY: 0.15, turn: 0.9 },
  };
}

/* ---------- 3. revenue, section 04: one block of pins per year ---------- */

const REPORTED: [number, number, number] = [0.89, 0.87, 0.82]; // bone
const PROJECTED: [number, number, number] = [0.5, 0.53, 0.49]; // the field's pin grey

export function revenueShape(trajectory: TrajectoryPoint[], narrow: boolean): PinShape | null {
  const n = trajectory.length;
  if (!n) return null;
  const bw = narrow ? 2 : 3,
    depth = narrow ? 4 : 5,
    gap = 1;
  const cols = n * (bw + gap) + gap,
    rows = depth + 2,
    N = cols * rows;
  const maxRev = Math.max(...trajectory.map((p) => p.revenue), 1);
  const HMAX = 4.4;
  const height = new Float32Array(N),
    color = new Float32Array(N * 3).fill(-1),
    mask = new Float32Array(N);
  const yearAt = (i: number) => {
    const k = Math.floor((i - gap) / (bw + gap)),
      within = (i - gap) % (bw + gap);
    return i >= gap && k < n && within < bw ? k : -1;
  };
  const reported = trajectory.filter((p) => !p.is_projected).length;
  const todayCol = reported > 0 && reported < n ? reported * (bw + gap) : -1;
  for (let j = 0; j < rows; j++)
    for (let i = 0; i < cols; i++) {
      const id = j * cols + i,
        k = yearAt(i),
        inside = j >= 1 && j <= depth;
      let y = 0.08 + 0.06 * hash(i * 2.3, j * 1.7);
      if (k >= 0 && inside) {
        const p = trajectory[k];
        y = Math.max(0.15, (p.revenue / maxRev) * HMAX);
        const c = p.is_projected ? PROJECTED : REPORTED;
        color.set(c, id * 3);
      }
      if (i === todayCol) {
        mask[id] = 1;
        y = 0.3;
      }
      height[id] = y;
    }
  const labels: PinLabel[] = [];
  const centre = (k: number) => gap + k * (bw + gap) + (bw - 1) / 2;
  trajectory.forEach((p, k) => {
    if (!narrow || k % 2 === 0 || k === n - 1)
      labels.push({ text: p.year_label, i: centre(k), j: rows - 1, y: 0.05, minor: true });
  });
  const valueAt = (k: number, accent = false) => ({
    text: formatCompactCurrency(trajectory[k].revenue, 0),
    i: centre(k),
    j: 1,
    y: Math.max(0.15, (trajectory[k].revenue / maxRev) * HMAX) + 0.35,
    accent,
  });
  labels.push(valueAt(0));
  if (reported > 1) labels.push(valueAt(reported - 1));
  if (n - 1 !== reported - 1) labels.push(valueAt(n - 1));
  if (todayCol > 0) labels.push({ text: "Today", i: todayCol, j: 0, y: 0.5, accent: true });

  return {
    cols,
    rows,
    height,
    color,
    mask,
    labels,
    light: 2.4,
    read: (i) => {
      const k = yearAt(i);
      if (k < 0) return i === todayCol ? "today: reported to the left, projected to the right" : null;
      const p = trajectory[k];
      const fcf =
        p.free_cash_flow !== null
          ? ` · FCF ${formatCompactCurrency(p.free_cash_flow)} (${formatPercent(p.free_cash_flow / p.revenue)})`
          : "";
      return `${p.year_label} · revenue ${formatCompactCurrency(p.revenue)}${fcf} · ${p.is_projected ? "projected" : "reported"}`;
    },
    view: { azimuth: -0.36, elevation: 0.42, height: HMAX + 0.4, fit: 1, lookY: 0.3, turn: 0.9 },
  };
}

/* ---------- 4. sensitivity, section 07: WACC x terminal growth as blocks, the price as a plane ---------- */

export interface SensitivityAxes {
  waccs: number[];
  growths: number[];
  at: (w: number, g: number) => SensitivityPoint | undefined;
  min: number;
  max: number;
}

export function sensitivityAxes(grid: SensitivityPoint[]): SensitivityAxes {
  const waccs = [...new Set(grid.map((p) => p.wacc))].sort((a, b) => a - b);
  const growths = [...new Set(grid.map((p) => p.terminal_growth))].sort((a, b) => a - b);
  const values = grid.map((p) => p.value_per_share).filter(Number.isFinite);
  return {
    waccs,
    growths,
    at: (w, g) => grid.find((p) => Math.abs(p.wacc - w) < 1e-9 && Math.abs(p.terminal_growth - g) < 1e-9),
    min: values.length ? Math.min(...values) : 0,
    max: values.length ? Math.max(...values) : 0,
  };
}

export function sensitivityShape(
  grid: SensitivityPoint[],
  price: number,
  centerWacc: number,
  centerGrowth: number,
  narrow: boolean,
): PinShape | null {
  const ax = sensitivityAxes(grid);
  const nw = ax.waccs.length,
    ng = ax.growths.length;
  if (!nw || !ng) return null;
  const bw = narrow ? 3 : 4,
    gap = 1;
  const cols = nw * (bw + gap) + gap,
    rows = ng * (bw + gap) + gap,
    N = cols * rows;
  const HMAX = 4.2;
  // Heights share one scale with the price plane when the price is within reach; when it is far above every cell,
  // the cells keep the full height (so their differences show) and the plane is left out.
  const showPlane = price > 0 && price <= ax.max * 1.8;
  const top = Math.max(ax.max, showPlane ? price : 0, 1e-9);
  const hOf = (v: number) => Math.max(0.12, (v / top) * HMAX);
  const cellAt = (i: number, j: number) => {
    const a = Math.floor((i - gap) / (bw + gap)),
      b = Math.floor((j - gap) / (bw + gap));
    const ia = (i - gap) % (bw + gap),
      jb = (j - gap) % (bw + gap);
    return i >= gap && j >= gap && a < nw && b < ng && ia < bw && jb < bw ? [a, b] : null;
  };
  const isCentre = (a: number, b: number) =>
    Math.abs(ax.waccs[a] - centerWacc) < 1e-9 && Math.abs(ax.growths[b] - centerGrowth) < 1e-9;
  const height = new Float32Array(N),
    color = new Float32Array(N * 3).fill(-1),
    mask = new Float32Array(N);
  for (let j = 0; j < rows; j++)
    for (let i = 0; i < cols; i++) {
      const id = j * cols + i,
        c = cellAt(i, j);
      let y = 0.06 + 0.05 * hash(i * 1.9, j * 3.1);
      if (c) {
        const p = ax.at(ax.waccs[c[0]], ax.growths[c[1]]);
        if (p && Number.isFinite(p.value_per_share)) {
          y = hOf(p.value_per_share);
          color.set(cellColour(p.value_per_share, ax.min, ax.max, price).rgb, id * 3);
        }
      } else {
        // the ring of floor pins around the central case
        for (const [di, dj] of [
          [-1, 0],
          [1, 0],
          [0, -1],
          [0, 1],
          [-1, -1],
          [1, 1],
          [-1, 1],
          [1, -1],
        ]) {
          const n = cellAt(i + di, j + dj);
          if (n && isCentre(n[0], n[1])) {
            mask[id] = 1;
            y = 0.22;
            break;
          }
        }
      }
      height[id] = y;
    }
  const centre = (k: number) => gap + k * (bw + gap) + (bw - 1) / 2;
  const labels: PinLabel[] = [];
  ax.waccs.forEach((w, a) =>
    labels.push({
      text: `${(w * 100).toFixed(1)}%`,
      i: centre(a),
      j: rows - 0.4,
      y: 0.05,
      minor: true,
      accent: Math.abs(w - centerWacc) < 1e-9,
    }),
  );
  ax.growths.forEach((g, b) =>
    labels.push({
      text: `g ${(g * 100).toFixed(1)}%`,
      i: -0.9,
      j: centre(b),
      y: 0.05,
      minor: true,
      accent: Math.abs(g - centerGrowth) < 1e-9,
    }),
  );
  const ca = ax.waccs.findIndex((w) => Math.abs(w - centerWacc) < 1e-9),
    cb = ax.growths.findIndex((g) => Math.abs(g - centerGrowth) < 1e-9);
  const cp = ca >= 0 && cb >= 0 ? ax.at(ax.waccs[ca], ax.growths[cb]) : undefined;
  if (cp)
    labels.push({
      text: dollars(cp.value_per_share),
      i: centre(ca),
      j: centre(cb),
      y: hOf(cp.value_per_share) + 0.3,
      accent: true,
    });
  if (showPlane) labels.push({ text: `Price ${dollars(price)}`, i: cols - 0.5, j: 0, y: hOf(price), accent: true });

  return {
    cols,
    rows,
    height,
    color,
    mask,
    solid: true,
    plane: showPlane ? { y: hOf(price) } : null,
    labels,
    light: 2.4,
    read: (i, j) => {
      const c = cellAt(i, j);
      if (!c) return null;
      const p = ax.at(ax.waccs[c[0]], ax.growths[c[1]]);
      if (!p) return null;
      const ratio = price > 0 ? ` · ${Math.round((p.value_per_share / price) * 100)}% of the price` : "";
      return `WACC ${(p.wacc * 100).toFixed(1)}% · terminal growth ${(p.terminal_growth * 100).toFixed(1)}% · ${dollars(p.value_per_share)}${ratio}`;
    },
    view: { azimuth: -0.62, elevation: 0.66, height: HMAX, fit: 1, lookY: 0.12, turn: 1.1 },
  };
}
