/**
 * components/FanChart.tsx
 *
 * Monte Carlo intrinsic-value distribution: a vertical percentile-band
 * chart (P10-P90 outer, P25-P75 inner) in the near-black primary accent,
 * with a dashed muted line marking the current market price (a neutral
 * fact, not a judgment, so it stays uncolored). Gridlines, axis lines,
 * and tick borders are removed per the minimalist direction.
 *
 * Implemented as a single-category stacked BarChart rather than a
 * time-series area chart: the Monte Carlo output is a distribution at
 * one point in time (5-year DCF value), not a trajectory over years.
 */

"use client";

import { Bar, BarChart, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { motion } from "framer-motion";
import { FanChartPoint } from "@/types";
import { useAnimatedNumber } from "@/hooks/useAnimatedNumber";

interface FanChartProps {
  fanChart: FanChartPoint[];
  currentPrice: number;
  isEstimate: boolean;
}

function percentileValue(fanChart: FanChartPoint[], key: string): number {
  return fanChart.find((p) => p.percentile === key)?.value_per_share ?? 0;
}

function formatCurrency(value: number): string {
  return `$${value.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
}

interface TooltipPayloadItem {
  dataKey?: string;
  value?: number;
}

function CustomTooltip({ active, payload }: { active?: boolean; payload?: TooltipPayloadItem[] }) {
  if (!active || !payload?.length) return null;
  const labels: Record<string, string> = {
    base: "P10",
    outerLower: "P10 – P25",
    inner: "P25 – P75",
    outerUpper: "P75 – P90",
  };
  return (
    <div className="card rounded-lg px-3 py-2 text-xs">
      {payload
        .filter((entry) => entry.dataKey && entry.dataKey !== "base")
        .map((entry) => (
          <div key={entry.dataKey} className="flex items-center justify-between gap-4 text-muted">
            <span>{labels[entry.dataKey as string] ?? entry.dataKey}</span>
            <span className="font-data text-ink">{formatCurrency(entry.value ?? 0)}</span>
          </div>
        ))}
    </div>
  );
}

export default function FanChart({ fanChart, currentPrice, isEstimate }: FanChartProps) {
  const p10 = percentileValue(fanChart, "P10");
  const p25 = percentileValue(fanChart, "P25");
  const p50 = percentileValue(fanChart, "P50");
  const p75 = percentileValue(fanChart, "P75");
  const p90 = percentileValue(fanChart, "P90");

  const animatedP50 = useAnimatedNumber(p50);

  const chartData = [
    {
      name: "Intrinsic Value",
      base: p10,
      outerLower: p25 - p10,
      inner: p75 - p25,
      outerUpper: p90 - p75,
    },
  ];

  return (
    <div className="card rounded-2xl p-6">
      <div className="flex items-baseline justify-between">
        <div>
          <h2 className="text-sm font-semibold text-ink">Monte Carlo Intrinsic Value Distribution</h2>
          <p className="mt-1 text-[11px] text-muted">
            P10 – P90 across randomized NRR, growth, beta-driven WACC, and terminal growth
          </p>
        </div>
        <div className="text-right">
          <motion.div
            animate={{ opacity: isEstimate ? 0.7 : 1 }}
            className="font-data text-2xl font-semibold text-ink"
          >
            {formatCurrency(animatedP50)}
          </motion.div>
          <div className="text-[11px] text-muted">median (P50){isEstimate ? " · estimating" : ""}</div>
        </div>
      </div>

      <div className="mt-5" style={{ height: 300 }}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={chartData} layout="vertical" margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
            <XAxis
              type="number"
              domain={[0, (dataMax: number) => Math.ceil((dataMax + p10) * 1.15)]}
              tickFormatter={formatCurrency}
              tickLine={false}
              axisLine={false}
              tick={{ fill: "var(--color-muted)", fontSize: 11 }}
            />
            <YAxis type="category" dataKey="name" hide />
            <Tooltip content={<CustomTooltip />} cursor={{ fill: "rgba(23,22,15,0.03)" }} />
            <Bar dataKey="base" stackId="fan" fill="transparent" isAnimationActive animationDuration={500}>
              <Cell />
            </Bar>
            <Bar
              dataKey="outerLower"
              stackId="fan"
              fill="var(--color-ink)"
              fillOpacity={0.08}
              isAnimationActive
              animationDuration={500}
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
            <ReferenceLine x={p50} stroke="var(--color-accent)" strokeWidth={2} />
            <ReferenceLine x={currentPrice} stroke="var(--color-muted)" strokeWidth={1.5} strokeDasharray="4 4" />
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div className="mt-2 flex flex-wrap gap-x-6 gap-y-1 text-[11px] text-muted">
        <span>
          P10 <span className="font-data text-ink">{formatCurrency(p10)}</span>
        </span>
        <span>
          P25 <span className="font-data text-ink">{formatCurrency(p25)}</span>
        </span>
        <span>
          P75 <span className="font-data text-ink">{formatCurrency(p75)}</span>
        </span>
        <span>
          P90 <span className="font-data text-ink">{formatCurrency(p90)}</span>
        </span>
        <span className="ml-auto flex items-center gap-1.5">
          <span className="h-px w-3 border-t border-dashed border-muted" /> current price {formatCurrency(currentPrice)}
        </span>
      </div>
    </div>
  );
}
