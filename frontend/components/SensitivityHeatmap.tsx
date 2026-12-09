/**
 * components/SensitivityHeatmap.tsx
 *
 * A DCF's headline number is acutely sensitive to the (WACC - terminal
 * growth) spread — this grid makes that sensitivity visible instead of
 * presenting the single center-case number as more certain than it is.
 * Cells brighten as each combination's value nears the current price and
 * turn solid at or above it, so the grid also answers "how far would the
 * assumptions need to move for the model to agree with the market."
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

/** One hue, by lightness: the nearer a value is to the price, the brighter the cell; at or above the price it is solid
 * bone with dark figures. No green and red: the site has one accent, kept for the central case. */
export function cellColor(valuePerShare: number, currentPrice: number): { background: string; color: string } {
  if (!currentPrice || !Number.isFinite(valuePerShare)) {
    return { background: "transparent", color: "var(--color-muted)" };
  }
  const ratio = valuePerShare / currentPrice;
  if (ratio >= 1) return { background: "var(--color-ink)", color: "var(--color-canvas)" };
  const strength = Math.max(0, ratio) * 0.42 + 0.04;
  return {
    background: `color-mix(in srgb, var(--color-ink) ${(strength * 100).toFixed(0)}%, transparent)`,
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
      <h2 className="font-data text-xs font-normal uppercase tracking-[0.08em] text-muted">Sensitivity: WACC &times; Terminal Growth</h2>
      <p className="mt-1 text-xs text-muted">
        Value per share across nearby discount rates (across) and terminal growth rates (down). The nearer a value is to
        the price, the brighter its cell; solid cells are at or above the price.
      </p>

      <div className="mt-5 overflow-x-auto">
        <table className="w-full border-separate border-spacing-[2px] text-xs">
          <thead>
            <tr>
              <th className="w-20 p-1.5 text-left text-xs font-normal text-muted">g \ WACC</th>
              {waccValues.map((w) => (
                <th
                  key={w}
                  className="font-data p-1.5 text-center text-xs font-medium"
                  style={{
                    color: Math.abs(w - centerWacc) < 1e-9 ? "var(--color-accent)" : "var(--color-muted)",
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
                  className="font-data p-1.5 text-xs font-medium"
                  style={{
                    color: Math.abs(g - centerTerminalGrowth) < 1e-9 ? "var(--color-accent)" : "var(--color-muted)",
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
                      className={`font-data p-2 text-center ${isCenter ? "font-semibold" : ""}`}
                      style={{
                        ...style,
                        boxShadow: isCenter ? "inset 0 0 0 2px var(--color-accent)" : undefined,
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

      <p className="mt-3 text-xs text-muted">
        Price <span className="font-data text-ink">{formatCurrency(currentPrice)}</span> · the outlined cell is the
        model&apos;s central case
      </p>
    </div>
  );
}
