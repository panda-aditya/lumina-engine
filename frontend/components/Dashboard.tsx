/**
 * components/Dashboard.tsx
 *
 * Page layout, in the shape of an entry on adityapanda.dev:
 *
 * - the site's header, then the headline (Hero) and the company picker;
 * - the distribution as a full-width field of pins;
 * - a long document: the assumptions sit in a sticky aside on the left,
 *   and the analysis runs down the right in numbered sections, each a
 *   hairline panel: 01 Value, 02 What the price implies, 03 Market
 *   signals, 04 Revenue, 05 From revenue to value, 06 Distribution,
 *   07 Sensitivity;
 * - "Next company", like "Next in the index", then the disclaimer.
 *
 * Presentation only; state and fetching live in app/page.tsx.
 */

"use client";

import { motion } from "framer-motion";
import useSWR from "swr";
import { AssumptionInputs, ValuationResponse } from "@/types";
import { PreviewResult, marginOfSafety } from "@/lib/preview";
import { STATIC_MODE, fetchSnapshotIndex } from "@/lib/api";
import Hero, { REPO_URL, SiteHeader, WRITE_UP_URL } from "@/components/Hero";
import ControlPanel from "@/components/ControlPanel";
import MetricsGrid from "@/components/MetricsGrid";
import CalculationStepper from "@/components/CalculationStepper";
import DistributionField from "@/components/DistributionField";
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

function Section({ id, n, title, children }: { id: string; n: number; title: string; children: React.ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-h`} className="pt-[clamp(44px,6vw,72px)] first:pt-0">
      <h2 id={`${id}-h`} className="doc-h">
        <i aria-hidden="true">{String(n).padStart(2, "0")}</i>
        {title}
      </h2>
      <div className="mt-6">{children}</div>
    </section>
  );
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

  const { data: snapshotIndex } = useSWR(STATIC_MODE ? "snapshot-index" : null, () => fetchSnapshotIndex());
  const tickers = snapshotIndex?.tickers ?? [];
  const nextTicker = tickers.length > 1 ? tickers[(tickers.indexOf(ticker) + 1) % tickers.length] : null;

  return (
    <div className="flex min-h-screen flex-col">
      <SiteHeader />
      <Hero
        ticker={ticker}
        onTickerSubmit={onTickerSubmit}
        confirmed={confirmed}
        headlineValue={headlineValue}
        marginOfSafety={safetyMargin}
        isEstimate={isEstimate}
      />

      {error && (
        <p role="alert" className="mx-auto w-full max-w-[1440px] px-[var(--pad)] pb-10 text-base">
          <span className="font-data mr-3 text-xs uppercase tracking-[0.08em] text-accent">Error</span>
          {error}
        </p>
      )}
      {!error && !confirmed && (
        <p className="mx-auto w-full max-w-[1440px] px-[var(--pad)] pb-10 font-data text-xs uppercase tracking-[0.08em] text-muted">
          {ticker ? `Loading ${ticker}…` : "Enter a ticker to get started."}
        </p>
      )}

      {confirmed && (
        <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.5 }}>
          <div className="mx-auto w-full max-w-[1440px] px-[var(--pad)] pb-20">
            <DistributionField
              fanChart={fanChart}
              currentPrice={confirmed.company_current_price}
              nTrials={confirmed.monte_carlo.n_trials}
              isEstimate={isEstimate}
            />
          </div>
        </motion.div>
      )}

      <main id="overview" className="border-t border-border">
        <div className="mx-auto flex w-full max-w-[1440px] flex-wrap items-start gap-x-[clamp(32px,5vw,88px)] gap-y-12 px-[var(--pad)] py-[clamp(56px,8vw,110px)]">
          <aside className="w-full lg:sticky lg:top-24 lg:w-[300px] lg:shrink-0">
            <ControlPanel
              values={assumptions}
              onChange={onAssumptionsChange}
              onReset={onResetAssumptions}
              confirmed={confirmed}
              isRecalculating={isValidating || (isEstimate && !STATIC_MODE)}
              visitorKey={visitorKey}
              onVisitorKeyChange={onVisitorKeyChange}
            />
          </aside>

          {confirmed && (
            <div className="min-w-0 flex-[999_1_560px]">
              <Section id="value" n={1} title="Value">
                <MetricsGrid
                  headlineValuePerShare={headlineValue}
                  currentPrice={confirmed.company_current_price}
                  marginOfSafety={safetyMargin}
                  wacc={confirmed.wacc}
                  crossCheck={confirmed.cross_check}
                  isEstimate={isEstimate}
                />
                <div className="mt-6">
                  <DataNotes warnings={confirmed.data_warnings} />
                </div>
              </Section>
              <Section id="implied" n={2} title="What the price implies">
                <MarketExpectations
                  ticker={confirmed.ticker}
                  expectations={confirmed.market_expectations}
                  metrics={confirmed.metrics}
                  assumptions={confirmed.assumptions}
                  isEstimate={isEstimate && !STATIC_MODE}
                />
              </Section>
              <Section id="signals" n={3} title="Market signals">
                <MarketSignals
                  signals={confirmed.market_signals}
                  mode={assumptions.sentiment_mode ?? "apply"}
                  onModeChange={(mode) => onAssumptionsChange({ ...assumptions, sentiment_mode: mode })}
                  growthIsUserSet={assumptions.near_term_growth !== null}
                />
              </Section>
              <Section id="trajectory" n={4} title="Revenue">
                <RevenueTrajectoryChart
                  trajectory={confirmed.trajectory}
                  growthAnchor={confirmed.metrics.growth_anchor}
                  historicalRevenueCagr={confirmed.metrics.historical_revenue_cagr}
                />
              </Section>
              <Section id="pipeline" n={5} title="From revenue to value">
                <CalculationStepper
                  pipeline={confirmed.pipeline}
                  wacc={confirmed.wacc}
                  assumptions={confirmed.assumptions}
                  valuePerShare={headlineValue}
                  isEstimate={isEstimate}
                />
              </Section>
              <Section id="distribution" n={6} title="Distribution">
                <FanChart
                  fanChart={fanChart}
                  currentPrice={confirmed.company_current_price}
                  monteCarlo={confirmed.monte_carlo}
                  projectionYears={confirmed.assumptions.projection_years}
                  isEstimate={isEstimate}
                />
              </Section>
              <Section id="sensitivity" n={7} title="Sensitivity">
                <SensitivityHeatmap
                  grid={confirmed.sensitivity_grid}
                  currentPrice={confirmed.company_current_price}
                  centerWacc={confirmed.wacc.wacc}
                  centerTerminalGrowth={confirmed.assumptions.terminal_growth}
                />
              </Section>
            </div>
          )}
        </div>
      </main>

      {nextTicker && nextTicker !== ticker && (
        <a
          className="next"
          href={`?ticker=${nextTicker}`}
          onClick={(event) => {
            event.preventDefault();
            onTickerSubmit(nextTicker);
            window.scrollTo({ top: 0 });
          }}
        >
          <small>Next company</small>
          <b>{nextTicker}</b>
          <i aria-hidden="true">→</i>
        </a>
      )}

      <footer className="mt-auto border-t border-border">
        <div className="mx-auto flex w-full max-w-[1440px] flex-wrap items-baseline justify-between gap-x-10 gap-y-4 px-[var(--pad)] py-8 text-sm leading-relaxed text-muted">
          <p className="max-w-[80ch]">
            <span className="text-ink">For education and research only, not investment advice.</span> Valuations are
            model estimates from public data (SEC filings, Alpha Vantage prices, FRED rates, Aswath Damodaran&apos;s
            equity risk premium) and can be wrong or out of date. Do your own research before making any investment
            decision.
          </p>
          <p className="flex gap-6">
            <a className="hl" href={WRITE_UP_URL}>
              Write-up
            </a>
            <a className="hl" href={REPO_URL} target="_blank" rel="noopener noreferrer">
              Source code ↗
            </a>
          </p>
        </div>
      </footer>
    </div>
  );
}
