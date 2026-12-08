/**
 * components/Hero.tsx
 *
 * Floating pill nav over a soft pastel gradient atmosphere, with a
 * headline that is not marketing copy — it morphs into the model's
 * actual verdict once a valuation loads (company + implied value +
 * margin of safety), in the same type treatment reserved for a tagline
 * in the idle state. The value and margin of safety come from Dashboard,
 * so the hero and the metric cards always show the same numbers.
 */

"use client";

import { motion, AnimatePresence } from "framer-motion";
import { ValuationResponse } from "@/types";
import { useAnimatedNumber } from "@/hooks/useAnimatedNumber";
import { formatPercent, formatPrice as formatCurrency } from "@/lib/format";
import { STATIC_MODE } from "@/lib/api";
import ThemeToggle from "@/components/ThemeToggle";

interface HeroProps {
  confirmed: ValuationResponse | null;
  headlineValue: number;
  marginOfSafety: number;
  isEstimate: boolean;
}

/** The reverse DCF in one line: the revenue growth the price needs, against the model's, over the same
 * 10-year window. */
function ImpliedGrowth({ confirmed }: { confirmed: ValuationResponse }) {
  const e = confirmed.market_expectations;
  const strong = "font-data font-semibold text-ink";
  return (
    <p className="mx-auto mt-3 max-w-xl text-sm text-muted sm:text-base">
      {e.implied_revenue_growth === null ? (
        <>No revenue growth between −50% and +150% a year reproduces the price at the model&apos;s margins.</>
      ) : (
        <>
          The price implies revenue growth of about{" "}
          <span className={strong}>{formatPercent(e.implied_revenue_growth)}</span> a year for {e.window_years} years;
          the model assumes <span className={strong}>{formatPercent(e.model_revenue_growth)}</span>.
        </>
      )}
    </p>
  );
}

export default function Hero({ confirmed, headlineValue, marginOfSafety, isEstimate }: HeroProps) {
  const animatedValue = useAnimatedNumber(headlineValue);
  const animatedMargin = useAnimatedNumber(marginOfSafety * 100);

  const anyDemoData = confirmed
    ? confirmed.demo_mode.financials || confirmed.demo_mode.market_data || confirmed.demo_mode.risk_free_rate
    : false;
  const marginColorClass = marginOfSafety >= 0 ? "text-positive" : "text-negative";

  const demoReasonMessages: Record<string, string> = {
    no_api_key: "Demo data — no API key configured in the backend's .env",
    rate_limited: "Demo data — Alpha Vantage rate limit reached, try again shortly",
    premium_endpoint: "Demo data — Alpha Vantage's price endpoint needs a paid plan for this key",
    invalid_response: "Demo data — Alpha Vantage returned an unexpected response",
    request_failed: "Demo data — couldn't reach the live data provider",
    fetch_failed: "Demo data — couldn't reach SEC EDGAR",
    no_usable_facts: "Demo data — SEC EDGAR has no usable filings for this company",
  };
  const activeReason = confirmed?.demo_mode.market_data_reason ?? confirmed?.demo_mode.financials_reason ?? null;
  const onlyRateIsDemo =
    confirmed &&
    confirmed.demo_mode.risk_free_rate &&
    !confirmed.demo_mode.financials &&
    !confirmed.demo_mode.market_data;
  const demoMessage = onlyRateIsDemo
    ? `Live filings and prices · risk-free rate is a ${(confirmed.wacc.risk_free_rate * 100).toFixed(1)}% placeholder (FRED unavailable)`
    : STATIC_MODE
      ? "Demo data — this site was built without live data for this company"
      : activeReason
        ? (demoReasonMessages[activeReason] ?? "Demo data active")
        : "Demo data active";
  const liveMessage = STATIC_MODE ? "Snapshot of SEC EDGAR filings + market data" : "Live SEC EDGAR + market data";

  return (
    <div className="hero-atmosphere rounded-b-[2.5rem] px-4 pb-14 pt-5 sm:px-8 sm:pt-6">
      <motion.nav
        initial={{ opacity: 0, y: -8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.4 }}
        className="pill-nav mx-auto flex max-w-5xl items-center justify-between gap-4 px-5 py-3"
      >
        <div className="flex items-center gap-2">
          <span
            className="inline-block h-2 w-2 rounded-full"
            style={{
              background: "linear-gradient(135deg, var(--color-accent-a), var(--color-accent-c))",
            }}
          />
          <span className="text-sm font-semibold tracking-tight text-ink">Lumina Engine</span>
        </div>
        <div className="hidden items-center gap-6 text-sm text-muted sm:flex">
          <a href="#overview" className="underline-hover transition-colors hover:text-ink">
            Overview
          </a>
          <a href="#trajectory" className="underline-hover transition-colors hover:text-ink">
            Trajectory
          </a>
          <a href="#pipeline" className="underline-hover transition-colors hover:text-ink">
            Pipeline
          </a>
          <a href="#distribution" className="underline-hover transition-colors hover:text-ink">
            Distribution
          </a>
        </div>
        <ThemeToggle />
      </motion.nav>

      <div className="mx-auto mt-14 max-w-3xl text-center">
        <motion.div
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.1, duration: 0.4 }}
          className="mx-auto inline-flex items-center gap-2 rounded-full border border-border bg-card-veil px-3.5 py-1.5 text-xs text-muted"
        >
          <span className={`h-1.5 w-1.5 rounded-full ${anyDemoData ? "bg-[var(--color-accent-c)]" : "bg-positive"}`} />
          {anyDemoData ? demoMessage : liveMessage}
          {confirmed && ` · Monte Carlo, ${confirmed.monte_carlo.n_trials.toLocaleString()} trials`}
        </motion.div>

        <AnimatePresence mode="wait">
          {confirmed ? (
            <motion.div
              key="verdict"
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ duration: 0.35 }}
            >
              <p className="mt-5 text-sm font-medium uppercase tracking-[0.14em] text-muted">
                {confirmed.company_name ? `${confirmed.company_name} (${confirmed.ticker})` : confirmed.ticker} ·
                intrinsic value per share
              </p>
              <h1 className="font-data mt-2 text-6xl font-semibold tracking-tight text-ink sm:text-7xl">
                {isEstimate && <span className="text-muted">~</span>}
                {formatCurrency(animatedValue)}
              </h1>
              <p className={`font-data mt-3 text-base font-medium sm:text-lg ${marginColorClass}`}>
                {animatedMargin >= 0 ? "+" : ""}
                {animatedMargin.toFixed(1)}% vs. current price of {formatCurrency(confirmed.company_current_price)}
              </p>
              <ImpliedGrowth confirmed={confirmed} />
              {confirmed.price_as_of_date && (
                <p className="mt-1.5 text-xs text-muted">
                  {STATIC_MODE
                    ? `Price is the daily close on ${confirmed.price_as_of_date}, the latest when this site was built.`
                    : `Price as of ${confirmed.price_as_of_date} — Alpha Vantage's free tier reflects the latest daily close, not real-time intraday data.`}
                </p>
              )}
            </motion.div>
          ) : (
            <motion.div
              key="idle"
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.15, duration: 0.4 }}
            >
              <h1 className="mt-5 text-5xl font-semibold tracking-tight text-ink sm:text-6xl">
                Know what it&apos;s really worth.
              </h1>
              <p className="mx-auto mt-4 max-w-xl text-base text-muted">
                A free-cash-flow DCF built from a company&apos;s own SEC filings, with a market-implied reverse DCF and
                a Monte Carlo range — for US-listed operating companies.
              </p>
            </motion.div>
          )}
        </AnimatePresence>

        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.25, duration: 0.4 }}
          className="mt-7 flex items-center justify-center gap-4"
        >
          <a
            href="#pipeline"
            className="hover-glow rounded-full bg-primary px-6 py-2.5 text-sm font-medium text-primary-ink"
          >
            {confirmed ? "View pipeline" : STATIC_MODE ? "Pick a company below" : "Enter a ticker below"} &rarr;
          </a>
          <a href="#distribution" className="underline-hover text-sm font-medium text-muted hover:text-ink">
            See distribution
          </a>
        </motion.div>
      </div>
    </div>
  );
}
