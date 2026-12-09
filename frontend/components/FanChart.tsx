/**
 * components/FanChart.tsx
 *
 * Monte Carlo value-per-share distribution: a horizontal percentile-band
 * chart (P10-P90 outer, P25-P75 inner) in the bone ink, the median in the accent,
 * with a dashed muted line marking the current market price (a neutral
 * fact, not a judgment, so it stays uncolored). Gridlines, axis lines and
 * tick borders are removed per the minimalist direction.
 *
 * With WebGL it is drawn in 3D (components/PinChart.tsx, lib/pins/shapes.ts
 * bandShape): the P10-P90 and P25-P75 bands as two terraces of pins, the
 * median a ridge in the accent and the price a line of accent pins. The
 * Recharts bar below is the version for devices without WebGL.
 *
 * Implemented as a single-category stacked BarChart: the output is a
 * distribution of today's value per share, not a trajectory over years.
 * Values can be negative (heavy net debt), so the bars are drawn relative
 * to the axis minimum and the tick labels shifted back.
 */

"use client";

import { Bar, BarChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { motion } from "framer-motion";
import { useMemo } from "react";
import PinChart from "@/components/PinChart";
import { bandShape } from "@/lib/pins/shapes";
import { useNarrow } from "@/lib/pins/support";
import { FanChartPoint, MonteCarloSummary } from "@/types";
import { useAnimatedNumber } from "@/hooks/useAnimatedNumber";
import { formatPercent } from "@/lib/format";

interface FanChartProps {
  fanChart: FanChartPoint[];
  currentPrice: number;
  monteCarlo: MonteCarloSummary;
  projectionYears: number;
  isEstimate: boolean;
}

const PERCENTILES = ["P10", "P25", "P50", "P75", "P90"] as const;

function percentileValue(fanChart: FanChartPoint[], key: string): number {
  return fanChart.find((p) => p.percentile === key)?.value_per_share ?? 0;
}

function formatCurrency(value: number): string {
  const sign = value < 0 ? "-" : "";
  return `${sign}$${Math.abs(value).toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
}

function PercentileTooltip({ active, fanChart }: { active?: boolean; fanChart: FanChartPoint[] }) {
  if (!active) return null;
  return (
    <div className="border border-border bg-canvas px-3 py-2 text-xs">
      {PERCENTILES.map((key) => (
        <div key={key} className="flex items-center justify-between gap-4 text-muted">
          <span>{key}</span>
          <span className="font-data text-ink">{formatCurrency(percentileValue(fanChart, key))}</span>
        </div>
      ))}
    </div>
  );
}

export default function FanChart({ fanChart, currentPrice, monteCarlo, projectionYears, isEstimate }: FanChartProps) {
  const [p10, p25, p50, p75, p90] = PERCENTILES.map((key) => percentileValue(fanChart, key));
  const animatedP50 = useAnimatedNumber(p50);
  const narrow = useNarrow();
  const shape = useMemo(
    () => (fanChart.length ? bandShape(fanChart, currentPrice, narrow) : null),
    [fanChart, currentPrice, narrow],
  );

  const axisMin = Math.min(0, p10, currentPrice) * 1.15;
  const axisMax = Math.max(p90, currentPrice) * 1.15;

  const chartData = [
    {
      name: "Value per share",
      base: p10 - axisMin,
      outerLower: p25 - p10,
      inner: p75 - p25,
      outerUpper: p90 - p75,
    },
  ];

  return (
    <div className="card rounded-2xl p-6">
      <div className="flex items-baseline justify-between gap-4">
        <div>
          <h2 className="font-data text-xs font-normal uppercase tracking-[0.08em] text-muted">
            Monte Carlo Value Distribution
          </h2>
          <p className="mt-1 text-xs text-muted">
            {monteCarlo.n_trials.toLocaleString()} scenarios of the {projectionYears}-year DCF, varying near-term growth
            (σ {formatPercent(monteCarlo.growth_sd)}), target margin (σ {formatPercent(monteCarlo.margin_sd)}), beta (σ{" "}
            {monteCarlo.beta_sd.toFixed(2)}) and terminal growth (σ {formatPercent(monteCarlo.terminal_growth_sd, 2)})
          </p>
        </div>
        <div className="shrink-0 text-right">
          <motion.div animate={{ opacity: isEstimate ? 0.7 : 1 }} className="font-data text-2xl font-semibold text-ink">
            {isEstimate && <span className="text-muted">~</span>}
            {formatCurrency(animatedP50)}
          </motion.div>
          <div className="text-xs text-muted">median (P50){isEstimate ? " · estimating" : ""}</div>
        </div>
      </div>

      <div className="mt-5">
        <PinChart
          shape={shape}
          name="Percentile bands"
          height="clamp(260px, 26vw, 340px)"
          dim={isEstimate}
          fallback={
            <div style={{ height: 160 }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData} layout="vertical" margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
                  <XAxis
                    type="number"
                    domain={[0, Math.ceil(axisMax - axisMin)]}
                    tickFormatter={(v: number) => formatCurrency(v + axisMin)}
                    tickLine={false}
                    axisLine={false}
                    tick={{ fill: "var(--color-muted)", fontSize: 11 }}
                  />
                  <YAxis type="category" dataKey="name" hide />
                  <Tooltip
                    content={({ active }) => <PercentileTooltip active={active} fanChart={fanChart} />}
                    cursor={{ fill: "rgba(23,22,15,0.03)" }}
                  />
                  <Bar dataKey="base" stackId="fan" fill="transparent" isAnimationActive animationDuration={500} />
                  <Bar
                    dataKey="outerLower"
                    stackId="fan"
                    fill="var(--color-ink)"
                    fillOpacity={0.08}
                    isAnimationActive
                    animationDuration={500}
                    radius={[6, 0, 0, 6]}
                  />
                  <Bar
                    dataKey="inner"
                    stackId="fan"
                    fill="var(--color-ink)"
                    fillOpacity={0.22}
                    isAnimationActive
                    animationDuration={500}
                  />
                  <Bar
                    dataKey="outerUpper"
                    stackId="fan"
                    fill="var(--color-ink)"
                    fillOpacity={0.08}
                    isAnimationActive
                    animationDuration={500}
                    radius={[0, 6, 6, 0]}
                  />
                  <ReferenceLine x={p50 - axisMin} stroke="var(--color-accent)" strokeWidth={2} />
                  <ReferenceLine
                    x={currentPrice - axisMin}
                    stroke="var(--color-muted)"
                    strokeWidth={1.5}
                    strokeDasharray="4 4"
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          }
        />
      </div>
      <div className="mt-2 flex flex-wrap gap-x-6 gap-y-1 text-xs text-muted">
        {(["P10", "P25", "P75", "P90"] as const).map((key) => (
          <span key={key}>
            {key} <span className="font-data text-ink">{formatCurrency(percentileValue(fanChart, key))}</span>
          </span>
        ))}
        <span className="ml-auto flex items-center gap-1.5">
          <span className="h-px w-3 border-t border-dashed border-muted" /> current price {formatCurrency(currentPrice)}
        </span>
      </div>
    </div>
  );
}
