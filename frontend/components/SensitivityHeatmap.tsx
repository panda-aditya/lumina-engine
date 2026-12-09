/**
 * components/SensitivityHeatmap.tsx
 *
 * A DCF's headline number is acutely sensitive to the (WACC - terminal
 * growth) spread — this grid makes that sensitivity visible instead of
 * presenting the single center-case number as more certain than it is.
 *
 * Drawn twice: in 3D (components/PinChart.tsx, lib/pins/shapes.ts
 * sensitivityShape), one block of pins per combination, its height the
 * value per share, with the price as a glass plane the blocks would have to
 * reach; and as the table below it, which carries the exact numbers.
 *
 * Colour (lib/pins/shapes.ts cellColour): lightness follows the value across
 * this grid's own range, dark for its lowest cell and light for its highest,
 * so neighbouring cells always look different; the hue says which side of
 * the price a cell is on, steel blue below and ember orange at or above it.
 */

"use client";

import { useMemo } from "react";
import PinChart from "@/components/PinChart";
import { cellColour, sensitivityAxes, sensitivityShape } from "@/lib/pins/shapes";
import { useNarrow } from "@/lib/pins/support";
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

const near = (a: number, b: number) => Math.abs(a - b) < 1e-9;

export default function SensitivityHeatmap({
  grid,
  currentPrice,
  centerWacc,
  centerTerminalGrowth,
}: SensitivityHeatmapProps) {
  const narrow = useNarrow();
  const ax = useMemo(() => sensitivityAxes(grid), [grid]);
  const shape = useMemo(
    () => sensitivityShape(grid, currentPrice, centerWacc, centerTerminalGrowth, narrow),
    [grid, currentPrice, centerWacc, centerTerminalGrowth, narrow],
  );
  if (ax.waccs.length === 0 || ax.growths.length === 0) return null;

  const anyAbove = grid.some((p) => p.value_per_share >= currentPrice);
  const ramp = (side: "above" | "below") =>
    `linear-gradient(90deg, ${[0, 0.25, 0.5, 0.75, 1]
      .map((t) => cellColour(ax.min + t * (ax.max - ax.min), ax.min, ax.max, currentPrice, side).background)
      .join(", ")})`;

  return (
    <div className="card rounded-2xl p-6">
      <h2 className="font-data text-xs font-normal uppercase tracking-[0.08em] text-muted">
        Sensitivity: WACC &times; Terminal Growth
      </h2>
      <p className="mt-1 text-xs text-muted">
        Value per share across nearby discount rates (across) and terminal growth rates (down). Each block&apos;s height
        is its value;{" "}
        {shape?.plane
          ? "the glass plane is the price, so a block that reaches it agrees with the market."
          : `the price, ${formatCurrency(currentPrice)}, is far above every block.`}
      </p>

      <div className="mt-5">
        <PinChart shape={shape} name="Value per share" height="clamp(320px, 34vw, 460px)" fallback={null} />
      </div>

      <div className="mt-6 overflow-x-auto">
        <table className="w-full border-separate border-spacing-[2px] text-xs">
          <thead>
            <tr>
              <th className="w-20 p-1.5 text-left text-xs font-normal text-muted">g \ WACC</th>
              {ax.waccs.map((w) => (
                <th
                  key={w}
                  className="font-data p-1.5 text-center text-xs font-medium"
                  style={{ color: near(w, centerWacc) ? "var(--color-accent)" : "var(--color-muted)" }}
                >
                  {(w * 100).toFixed(1)}%
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {ax.growths.map((g) => (
              <tr key={g}>
                <td
                  className="font-data p-1.5 text-xs font-medium"
                  style={{ color: near(g, centerTerminalGrowth) ? "var(--color-accent)" : "var(--color-muted)" }}
                >
                  {(g * 100).toFixed(1)}%
                </td>
                {ax.waccs.map((w) => {
                  const point = ax.at(w, g);
                  const isCenter = near(w, centerWacc) && near(g, centerTerminalGrowth);
                  const c =
                    point && Number.isFinite(point.value_per_share)
                      ? cellColour(point.value_per_share, ax.min, ax.max, currentPrice)
                      : null;
                  return (
                    <td
                      key={w}
                      className={`font-data p-2 text-center ${isCenter ? "font-semibold" : ""}`}
                      style={{
                        background: c?.background ?? "transparent",
                        color: c?.color ?? "var(--color-muted)",
                        boxShadow: isCenter
                          ? "inset 0 0 0 2px var(--color-accent), inset 0 0 0 4px #0b0c0b"
                          : undefined,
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

      <div className="mt-4 flex flex-wrap items-center gap-x-6 gap-y-2 text-xs text-muted">
        <span className="flex items-center gap-2">
          <span className="font-data text-ink">{formatCurrency(ax.min)}</span>
          <span className="h-2.5 w-28" style={{ background: ramp("below") }} aria-hidden="true" />
          <span className="font-data text-ink">{formatCurrency(ax.max)}</span>
          <span>below the price</span>
        </span>
        {anyAbove && (
          <span className="flex items-center gap-2">
            <span className="h-2.5 w-16" style={{ background: ramp("above") }} aria-hidden="true" />
            <span>at or above the price</span>
          </span>
        )}
        <span>
          Price <span className="font-data text-ink">{formatCurrency(currentPrice)}</span> · outlined: the model&apos;s
          central case
        </span>
      </div>
    </div>
  );
}
