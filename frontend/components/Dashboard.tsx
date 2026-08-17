/**
 * components/Dashboard.tsx
 *
 * Page layout: Hero (nav + verdict headline) on top, then a sidebar
 * ControlPanel — which owns the ticker input and is always visible, since
 * the user needs it to enter a ticker before anything can load — beside a
 * stacked module column that only renders once a valuation exists.
 * Pure layout/presentation — state and data-fetching live in app/page.tsx.
 */

"use client";

import { motion } from "framer-motion";
import { AssumptionInputs, ValuationResponse } from "@/types";
import { PreviewResult } from "@/lib/preview";
import Hero from "@/components/Hero";
import ControlPanel from "@/components/ControlPanel";
import MetricsGrid from "@/components/MetricsGrid";
import CalculationStepper from "@/components/CalculationStepper";
import FanChart from "@/components/FanChart";
import RevenueTrajectoryChart from "@/components/RevenueTrajectoryChart";
import SensitivityHeatmap from "@/components/SensitivityHeatmap";
import MarketExpectations from "@/components/MarketExpectations";

interface DashboardProps {
  ticker: string;
  onTickerChange: (next: string) => void;
  assumptions: AssumptionInputs;
  onAssumptionsChange: (next: AssumptionInputs) => void;
  confirmed: ValuationResponse | null;
  preview: PreviewResult | null;
  isEstimate: boolean;
  isValidating: boolean;
  error: string | null;
}

export default function Dashboard({
  ticker,
  onTickerChange,
  assumptions,
  onAssumptionsChange,
  confirmed,
  preview,
  isEstimate,
  isValidating,
  error,
}: DashboardProps) {
  const headlineValue = preview?.baseCaseValuePerShare ?? confirmed?.base_case_value_per_share ?? 0;
  const fanChart = preview?.fanChart ?? confirmed?.fan_chart ?? [];
  const p10 = fanChart.find((p) => p.percentile === "P10")?.value_per_share ?? 0;
  const p90 = fanChart.find((p) => p.percentile === "P90")?.value_per_share ?? 0;

  const marginOfSafety = confirmed
    ? isEstimate && headlineValue
      ? (headlineValue - confirmed.company_current_price) / confirmed.company_current_price
      : confirmed.implied_margin_of_safety
    : null;

  return (
    <div className="flex min-h-screen flex-col">
      <Hero confirmed={confirmed} preview={preview} isEstimate={isEstimate} />

      <main id="overview" className="mx-auto w-full max-w-6xl px-4 py-8 sm:px-8">
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-[300px_1fr]">
          <div className="lg:sticky lg:top-6 lg:self-start">
            <ControlPanel
              ticker={ticker}
              onTickerChange={onTickerChange}
              values={assumptions}
              onChange={onAssumptionsChange}
              isRecalculating={isValidating || isEstimate}
            />
          </div>

          <div className="flex flex-col gap-6">
            {error && (
              <div className="card rounded-xl border-negative/30 bg-negative/5 px-4 py-3 text-sm text-negative">
                {error}
              </div>
            )}

            {!error && !confirmed && (
              <div className="card rounded-xl px-4 py-3 text-sm text-muted">
                {ticker ? "Loading valuation…" : "Enter a ticker to get started."}
              </div>
            )}

            {confirmed && (
              <motion.div
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.35 }}
                className="flex flex-col gap-6"
              >
                <MetricsGrid
                  headlineValuePerShare={headlineValue}
                  wacc={confirmed.wacc}
                  impliedMarginOfSafety={marginOfSafety ?? 0}
                  crossCheck={confirmed.cross_check}
                  isEstimate={isEstimate}
                />
                <MarketExpectations
                  ticker={confirmed.ticker}
                  impliedTerminalGrowth={confirmed.cross_check.implied_terminal_growth}
                  historicalRevenueCagr={confirmed.historical_financials.historical_revenue_cagr}
                  isEstimate={isEstimate}
                />
                <div id="trajectory">
                  <RevenueTrajectoryChart
                    trajectory={confirmed.trajectory}
                    historicalRevenueCagr={confirmed.historical_financials.historical_revenue_cagr}
                  />
                </div>
                <div id="pipeline">
                  <CalculationStepper
                    pipeline={confirmed.pipeline}
                    wacc={confirmed.wacc}
                    baseCaseValuePerShare={headlineValue}
                    fanChartSpread={{ p10, p90 }}
                    isEstimate={isEstimate}
                  />
                </div>
                <div id="distribution">
                  <FanChart fanChart={fanChart} currentPrice={confirmed.company_current_price} isEstimate={isEstimate} />
                </div>
                <div id="sensitivity">
                  <SensitivityHeatmap
                    grid={confirmed.sensitivity_grid}
                    currentPrice={confirmed.company_current_price}
                    centerWacc={confirmed.wacc.wacc}
                    centerTerminalGrowth={assumptions.terminal_growth}
                  />
                </div>
              </motion.div>
            )}
          </div>
        </div>
      </main>
    </div>
  );
}
