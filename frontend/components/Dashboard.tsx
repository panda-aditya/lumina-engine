/**
 * components/Dashboard.tsx
 *
 * Page layout: Hero (nav + verdict headline) on top, then the ControlPanel
 * sidebar (always visible: it owns the ticker input) beside the module
 * column, which renders once a valuation for the current ticker exists.
 * Presentation only; state and fetching live in app/page.tsx.
 */

"use client";

import { motion } from "framer-motion";
import { AssumptionInputs, ValuationResponse } from "@/types";
import { PreviewResult, marginOfSafety } from "@/lib/preview";
import { STATIC_MODE } from "@/lib/api";
import Hero from "@/components/Hero";
import ControlPanel from "@/components/ControlPanel";
import MetricsGrid from "@/components/MetricsGrid";
import CalculationStepper from "@/components/CalculationStepper";
import FanChart from "@/components/FanChart";
import RevenueTrajectoryChart from "@/components/RevenueTrajectoryChart";
import SensitivityHeatmap from "@/components/SensitivityHeatmap";
import MarketExpectations from "@/components/MarketExpectations";
import MarketSignals from "@/components/MarketSignals";
import DataNotes from "@/components/DataNotes";

interface DashboardProps {
  ticker: string;
  onTickerSubmit: (next: string) => void;
  assumptions: AssumptionInputs;
  onAssumptionsChange: (next: AssumptionInputs) => void;
  onResetAssumptions: () => void;
  confirmed: ValuationResponse | null;
  preview: PreviewResult | null;
  isEstimate: boolean;
  isValidating: boolean;
  error: string | null;
  visitorKey: string | null;
  onVisitorKeyChange: (key: string | null) => void;
}

export default function Dashboard({
  ticker,
  onTickerSubmit,
  assumptions,
  onAssumptionsChange,
  onResetAssumptions,
  confirmed,
  preview,
  isEstimate,
  isValidating,
  error,
  visitorKey,
  onVisitorKeyChange,
}: DashboardProps) {
  const headlineValue = preview?.baseCaseValuePerShare ?? confirmed?.base_case_value_per_share ?? 0;
  const fanChart = preview?.fanChart ?? confirmed?.fan_chart ?? [];
  // One definition everywhere: the headline (base case) value vs. price.
  const safetyMargin = confirmed ? marginOfSafety(headlineValue, confirmed.company_current_price) : 0;

  return (
    <div className="flex min-h-screen flex-col">
      <Hero confirmed={confirmed} headlineValue={headlineValue} marginOfSafety={safetyMargin} isEstimate={isEstimate} />

      <main id="overview" className="mx-auto w-full max-w-6xl px-4 py-8 sm:px-8">
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-[300px_1fr]">
          <div className="lg:sticky lg:top-6 lg:self-start">
            <ControlPanel
              ticker={ticker}
              onTickerSubmit={onTickerSubmit}
              values={assumptions}
              onChange={onAssumptionsChange}
              onReset={onResetAssumptions}
              confirmed={confirmed}
              isRecalculating={isValidating || (isEstimate && !STATIC_MODE)}
              visitorKey={visitorKey}
              onVisitorKeyChange={onVisitorKeyChange}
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
                {ticker ? `Loading ${ticker}…` : "Enter a ticker to get started."}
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
                  marginOfSafety={safetyMargin}
                  wacc={confirmed.wacc}
                  crossCheck={confirmed.cross_check}
                  isEstimate={isEstimate}
                />
                <DataNotes warnings={confirmed.data_warnings} />
                <MarketExpectations
                  ticker={confirmed.ticker}
                  expectations={confirmed.market_expectations}
                  metrics={confirmed.metrics}
                  assumptions={confirmed.assumptions}
                  isEstimate={isEstimate && !STATIC_MODE}
                />
                <div id="signals">
                  <MarketSignals
                    signals={confirmed.market_signals}
                    mode={assumptions.sentiment_mode ?? "apply"}
                    onModeChange={(mode) =>
                      onAssumptionsChange({
                        ...assumptions,
                        sentiment_mode: mode,
                      })
                    }
                    growthIsUserSet={assumptions.near_term_growth !== null}
                  />
                </div>
                <div id="trajectory">
                  <RevenueTrajectoryChart
                    trajectory={confirmed.trajectory}
                    growthAnchor={confirmed.metrics.growth_anchor}
                    historicalRevenueCagr={confirmed.metrics.historical_revenue_cagr}
                  />
                </div>
                <div id="pipeline">
                  <CalculationStepper
                    pipeline={confirmed.pipeline}
                    wacc={confirmed.wacc}
                    assumptions={confirmed.assumptions}
                    valuePerShare={headlineValue}
                    isEstimate={isEstimate}
                  />
                </div>
                <div id="distribution">
                  <FanChart
                    fanChart={fanChart}
                    currentPrice={confirmed.company_current_price}
                    monteCarlo={confirmed.monte_carlo}
                    projectionYears={confirmed.assumptions.projection_years}
                    isEstimate={isEstimate}
                  />
                </div>
                <div id="sensitivity">
                  <SensitivityHeatmap
                    grid={confirmed.sensitivity_grid}
                    currentPrice={confirmed.company_current_price}
                    centerWacc={confirmed.wacc.wacc}
                    centerTerminalGrowth={confirmed.assumptions.terminal_growth}
                  />
                </div>
              </motion.div>
            )}
          </div>
        </div>
      </main>

      <footer className="mt-auto border-t border-border">
        <div className="mx-auto w-full max-w-6xl px-4 py-6 text-xs leading-relaxed text-muted sm:px-8">
          <p>
            <span className="font-medium text-ink">For education and research only, not investment advice.</span>{" "}
            Valuations are model estimates from public data (SEC filings, Alpha Vantage prices, FRED rates, Aswath
            Damodaran&apos;s equity risk premium) and can be wrong or out of date. Do your own research before making
            any investment decision.
          </p>
          <p className="mt-2">
            <a
              href="https://github.com/panda-aditya/lumina-engine"
              className="underline decoration-border underline-offset-2 hover:text-ink"
              target="_blank"
              rel="noopener noreferrer"
            >
              Source code and methodology
            </a>
          </p>
        </div>
      </footer>
    </div>
  );
}
