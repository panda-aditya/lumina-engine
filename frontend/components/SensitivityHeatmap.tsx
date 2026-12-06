/**
 * components/SensitivityHeatmap.tsx
 *
 * A DCF's headline number is acutely sensitive to the (WACC - terminal
 * growth) spread — this grid makes that sensitivity visible instead of
 * presenting the single center-case number as more certain than it is.
 * Cells are colored by how far each combination's implied value sits
 * from the current market price: green where the model would call the
 * stock undervalued under that combination, red where overvalued —
 * so the grid also visually answers "how much would my assumptions need
 * to shift for the model to agree with the market."
 *
 * Rendered as a plain CSS grid rather than a Recharts chart type — there's
 * no native heatmap primitive in Recharts, and a grid of colored cells
 * renders more crisply for this than forcing it through a chart component.
 */

"use client";

import { SensitivityPoint } from "@/types";

interface SensitivityHeatmapProps {
  grid: SensitivityPoint[];
  currentPrice: number;
  centerWacc: number;
  centerTerminalGrowth: number;
}

function formatCurrency(value: number): string {
  return `${value < 0 ? "-" : ""}$${Math.abs(value).toFixed(0)}`;
}

function cellColor(valuePerShare: number, currentPrice: number): { background: string; color: string } {
  if (!currentPrice || !Number.isFinite(valuePerShare)) {
    return { background: "transparent", color: "var(--color-muted)" };
  }
  const delta = (valuePerShare - currentPrice) / currentPrice;
  const intensity = Math.min(Math.abs(delta), 1) * 0.5; // cap opacity so extreme cells stay readable
  const hue = delta >= 0 ? "var(--color-positive)" : "var(--color-negative)";
  return {
    background: `color-mix(in srgb, ${hue} ${(intensity * 100).toFixed(0)}%, transparent)`,
    color: "var(--color-ink)",
  };
}

export default function SensitivityHeatmap({
  grid,
  currentPrice,
  centerWacc,
  centerTerminalGrowth,
}: SensitivityHeatmapProps) {
  const waccValues = [...new Set(grid.map((p) => p.wacc))].sort((a, b) => a - b);
  const growthValues = [...new Set(grid.map((p) => p.terminal_growth))].sort((a, b) => a - b);

  function findPoint(wacc: number, growth: number): SensitivityPoint | undefined {
    return grid.find((p) => Math.abs(p.wacc - wacc) < 1e-9 && Math.abs(p.terminal_growth - growth) < 1e-9);
  }

  if (waccValues.length === 0 || growthValues.length === 0) return null;

  return (
    <div className="card rounded-2xl p-6">
      <h2 className="text-sm font-semibold text-ink">Sensitivity: WACC &times; Terminal Growth</h2>
      <p className="mt-1 text-[11px] text-muted">
        Implied value per share across nearby discount-rate and terminal-growth combinations — green where the model
        would call the stock undervalued, red where overvalued, relative to the current price
      </p>

      <div className="mt-5 overflow-x-auto">
        <table className="w-full border-separate border-spacing-[3px] text-xs">
          <thead>
            <tr>
              <th className="w-20 p-1.5 text-left text-[10px] font-normal text-muted">g \ WACC</th>
              {waccValues.map((w) => (
                <th
                  key={w}
                  className="font-data p-1.5 text-center text-[10px] font-medium"
                  style={{
                    color: Math.abs(w - centerWacc) < 1e-9 ? "var(--color-accent-a)" : "var(--color-muted)",
                  }}
                >
                  {(w * 100).toFixed(1)}%
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {growthValues.map((g) => (
              <tr key={g}>
                <td
                  className="font-data p-1.5 text-[10px] font-medium"
                  style={{
                    color: Math.abs(g - centerTerminalGrowth) < 1e-9 ? "var(--color-accent-a)" : "var(--color-muted)",
                  }}
                >
                  {(g * 100).toFixed(1)}%
                </td>
                {waccValues.map((w) => {
                  const point = findPoint(w, g);
                  const isCenter = Math.abs(w - centerWacc) < 1e-9 && Math.abs(g - centerTerminalGrowth) < 1e-9;
                  const style = point
                    ? cellColor(point.value_per_share, currentPrice)
                    : {
                        background: "transparent",
                        color: "var(--color-muted)",
                      };
                  return (
                    <td
                      key={w}
                      className={`font-data rounded-md p-1.5 text-center ${isCenter ? "font-semibold" : ""}`}
                      style={{
                        ...style,
                        boxShadow: isCenter ? "inset 0 0 0 1.5px var(--color-accent-a)" : undefined,
                      }}
                    >
                      {point ? formatCurrency(point.value_per_share) : "—"}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <p className="mt-3 text-[11px] text-muted">
        Current price: <span className="font-data text-ink">{formatCurrency(currentPrice)}</span> · highlighted cell is
        the model&apos;s central-case assumption
      </p>
    </div>
  );
}
