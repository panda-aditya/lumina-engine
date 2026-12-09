/**
 * components/RevenueTrajectoryChart.tsx
 *
 * The company's reported revenue history flowing into the model's forward
 * projection: its recent growth (the recency-weighted growth anchor,
 * backend `compute_growth_anchor`, from which the default growth is set
 * by base rates) and where the model takes it. Reported bars are bone,
 * projected bars the site's pin grey, separated by a dashed line at
 * "today".
 *
 * With WebGL it is drawn in 3D (components/PinChart.tsx, lib/pins/shapes.ts
 * revenueShape): one block of pins per year, reported years bone and
 * projected years grey, a line of accent pins at today. The Recharts bars
 * are the version for devices without WebGL; a table carries the numbers
 * for screen readers.
 */

"use client";

import { Bar, BarChart, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useMemo } from "react";
import PinChart from "@/components/PinChart";
import { formatCompactCurrency, formatPercent } from "@/lib/format";
import { revenueShape } from "@/lib/pins/shapes";
import { useNarrow } from "@/lib/pins/support";
import { TrajectoryPoint } from "@/types";

interface RevenueTrajectoryChartProps {
  trajectory: TrajectoryPoint[];
  growthAnchor: number;
  historicalRevenueCagr: number;
}

function formatCurrency(value: number): string {
  return formatCompactCurrency(value, 0);
}

interface TooltipPayloadItem {
  payload?: TrajectoryPoint;
}

function CustomTooltip({ active, payload }: { active?: boolean; payload?: TooltipPayloadItem[] }) {
  if (!active || !payload?.length) return null;
  const point = payload[0].payload;
  if (!point) return null;
  return (
    <div className="border border-border bg-canvas px-3 py-2 text-xs">
      <div className="text-muted">
        {point.year_label} {point.is_projected ? "(projected)" : "(actual)"}
      </div>
      <div className="font-data mt-0.5 text-ink">Revenue {formatCompactCurrency(point.revenue)}</div>
      {point.free_cash_flow !== null && (
        <div className="font-data mt-0.5 text-muted">
          FCF {formatCompactCurrency(point.free_cash_flow)} ({formatPercent(point.free_cash_flow / point.revenue)})
        </div>
      )}
    </div>
  );
}

export default function RevenueTrajectoryChart({
  trajectory,
  growthAnchor,
  historicalRevenueCagr,
}: RevenueTrajectoryChartProps) {
  const lastHistoricalIndex = trajectory.filter((p) => !p.is_projected).length - 1;
  const todayLabel = trajectory[lastHistoricalIndex]?.year_label;
  const narrow = useNarrow();
  const shape = useMemo(() => revenueShape(trajectory, narrow), [trajectory, narrow]);

  return (
    <div className="card rounded-2xl p-6">
      <div className="flex items-baseline justify-between">
        <div>
          <h2 className="font-data text-xs font-normal uppercase tracking-[0.08em] text-muted">Revenue Trajectory</h2>
          <p className="mt-1 text-xs text-muted">Reported history flowing into the model&apos;s forward projection</p>
        </div>
        <div className="text-right">
          <div className="font-data text-lg font-semibold text-ink">{formatPercent(growthAnchor)}</div>
          <div className="text-xs text-muted">
            recent growth (weighted) · CAGR {formatPercent(historicalRevenueCagr)}
          </div>
        </div>
      </div>

      <div className="mt-5">
        <PinChart
          shape={shape}
          name="Revenue by year"
          height="clamp(300px, 30vw, 420px)"
          fallback={
            <div style={{ height: 280 }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={trajectory} margin={{ top: 8, right: 8, bottom: 8, left: 8 }}>
                  <XAxis
                    dataKey="year_label"
                    tickLine={false}
                    axisLine={false}
                    tick={{ fill: "var(--color-muted)", fontSize: 11 }}
                    interval={0}
                  />
                  <YAxis
                    tickFormatter={formatCurrency}
                    tickLine={false}
                    axisLine={false}
                    tick={{ fill: "var(--color-muted)", fontSize: 11 }}
                    width={56}
                  />
                  <Tooltip content={<CustomTooltip />} cursor={{ fill: "rgba(128,128,128,0.06)" }} />
                  {todayLabel && (
                    <ReferenceLine x={todayLabel} stroke="var(--color-muted)" strokeDasharray="4 4" strokeWidth={1} />
                  )}
                  <Bar dataKey="revenue" radius={[4, 4, 0, 0]} isAnimationActive animationDuration={500}>
                    {trajectory.map((point, i) => (
                      <Cell
                        key={i}
                        fill={point.is_projected ? "var(--pin-light)" : "var(--color-ink)"}
                        fillOpacity={point.is_projected ? 0.7 : 0.9}
                      />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          }
        />
      </div>
      <table className="sr-only">
        <caption>Revenue and free cash flow by year</caption>
        <thead>
          <tr>
            <th scope="col">Year</th>
            <th scope="col">Revenue</th>
            <th scope="col">Free cash flow</th>
            <th scope="col">Reported or projected</th>
          </tr>
        </thead>
        <tbody>
          {trajectory.map((p) => (
            <tr key={p.year_label}>
              <th scope="row">{p.year_label}</th>
              <td>{formatCompactCurrency(p.revenue)}</td>
              <td>{p.free_cash_flow === null ? "not reported" : formatCompactCurrency(p.free_cash_flow)}</td>
              <td>{p.is_projected ? "projected" : "reported"}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <div className="mt-2 flex items-center gap-4 text-xs text-muted">
        <span className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-sm" style={{ background: "var(--color-ink)", opacity: 0.85 }} /> Reported
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-sm" style={{ background: "var(--pin-light)", opacity: 0.7 }} /> Projected
        </span>
      </div>
    </div>
  );
}
