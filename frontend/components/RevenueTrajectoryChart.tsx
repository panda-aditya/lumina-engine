/**
 * components/RevenueTrajectoryChart.tsx
 *
 * The company's actual reported revenue history flowing directly into the
 * model's forward projection — a single connected view of where the
 * historical-CAGR growth anchor came from (see backend's
 * `compute_historical_revenue_cagr`) and where the model projects from
 * there. This is the visual answer to "why does this company's growth
 * assumption look the way it does": historical bars are solid, projected
 * bars are the accent color with a lighter fill, separated by a dashed
 * reference line marking "today."
 */

"use client";

import { Bar, BarChart, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { TrajectoryPoint } from "@/types";

interface RevenueTrajectoryChartProps {
  trajectory: TrajectoryPoint[];
  historicalRevenueCagr: number;
}

function formatCurrency(value: number): string {
  if (Math.abs(value) >= 1_000_000_000) return `$${(value / 1_000_000_000).toFixed(1)}B`;
  if (Math.abs(value) >= 1_000_000) return `$${(value / 1_000_000).toFixed(0)}M`;
  return `$${value.toLocaleString()}`;
}

interface TooltipPayloadItem {
  payload?: TrajectoryPoint;
}

function CustomTooltip({ active, payload }: { active?: boolean; payload?: TooltipPayloadItem[] }) {
  if (!active || !payload?.length) return null;
  const point = payload[0].payload;
  if (!point) return null;
  return (
    <div className="card rounded-lg px-3 py-2 text-xs">
      <div className="text-muted">
        {point.year_label} {point.is_projected ? "(projected)" : "(actual)"}
      </div>
      <div className="font-data mt-0.5 text-ink">{formatCurrency(point.revenue)}</div>
    </div>
  );
}

export default function RevenueTrajectoryChart({ trajectory, historicalRevenueCagr }: RevenueTrajectoryChartProps) {
  const lastHistoricalIndex = trajectory.filter((p) => !p.is_projected).length - 1;
  const todayLabel = trajectory[lastHistoricalIndex]?.year_label;

  return (
    <div className="card rounded-2xl p-6">
      <div className="flex items-baseline justify-between">
        <div>
          <h2 className="text-sm font-semibold text-ink">Revenue Trajectory</h2>
          <p className="mt-1 text-[11px] text-muted">Reported history flowing into the model&apos;s forward projection</p>
        </div>
        <div className="text-right">
          <div className="font-data text-lg font-semibold text-ink">{(historicalRevenueCagr * 100).toFixed(1)}%</div>
          <div className="text-[11px] text-muted">historical CAGR</div>
        </div>
      </div>

      <div className="mt-5" style={{ height: 280 }}>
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
                  fill={point.is_projected ? "var(--color-accent-a)" : "var(--color-ink)"}
                  fillOpacity={point.is_projected ? 0.35 : 0.85}
                />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div className="mt-2 flex items-center gap-4 text-[11px] text-muted">
        <span className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-sm" style={{ background: "var(--color-ink)", opacity: 0.85 }} /> Reported
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-sm" style={{ background: "var(--color-accent-a)", opacity: 0.5 }} /> Projected
        </span>
      </div>
    </div>
  );
}
