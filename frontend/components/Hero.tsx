/**
 * components/Hero.tsx
 *
 * Floating pill nav over a soft pastel gradient atmosphere, with a
 * headline that is not marketing copy — it morphs into the model's
 * actual verdict once a valuation loads (company + implied value +
 * margin of safety), in the same type treatment reserved for a tagline
 * in the idle state.
 */

"use client";

import { motion, AnimatePresence } from "framer-motion";
import { ValuationResponse } from "@/types";
import { PreviewResult } from "@/lib/preview";
import { useAnimatedNumber } from "@/hooks/useAnimatedNumber";
import ThemeToggle from "@/components/ThemeToggle";

interface HeroProps {
  confirmed: ValuationResponse | null;
  preview: PreviewResult | null;
  isEstimate: boolean;
}

function formatCurrency(value: number): string {
  return `$${value.toFixed(2)}`;
}

export default function Hero({ confirmed, preview, isEstimate }: HeroProps) {
  const headlineValue = preview?.baseCaseValuePerShare ?? confirmed?.base_case_value_per_share ?? 0;
  const animatedValue = useAnimatedNumber(headlineValue);

  const marginOfSafety = confirmed
    ? isEstimate && headlineValue
      ? (headlineValue - confirmed.company_current_price) / confirmed.company_current_price
      : confirmed.implied_margin_of_safety
    : 0;
  const animatedMargin = useAnimatedNumber(marginOfSafety * 100);

  const anyDemoData = confirmed
    ? confirmed.demo_mode.financials || confirmed.demo_mode.market_data || confirmed.demo_mode.risk_free_rate
    : false;
  const marginColorClass = marginOfSafety >= 0 ? "text-positive" : "text-negative";

  const demoReasonMessages: Record<string, string> = {
    no_api_key: "Demo data — no API key configured in the backend's .env",
    rate_limited: "Demo data — Alpha Vantage rate limit reached, try again shortly",
    invalid_response: "Demo data — Alpha Vantage returned an unexpected response",
    request_failed: "Demo data — couldn't reach the live data provider",
    fetch_failed: "Demo data — couldn't reach SEC EDGAR",
    no_usable_facts: "Demo data — SEC EDGAR has no usable filings for this company",
  };
  const activeReason = confirmed?.demo_mode.market_data_reason ?? confirmed?.demo_mode.financials_reason ?? null;
  const demoMessage = activeReason ? demoReasonMessages[activeReason] ?? "Demo data active" : "Demo data active";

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
          {anyDemoData ? demoMessage : "Live SEC EDGAR + market data"}
          {confirmed && " · Monte Carlo, 5,000 trials"}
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
                {confirmed.ticker} implied intrinsic value
              </p>
              <h1 className="font-data mt-2 text-6xl font-semibold tracking-tight text-ink sm:text-7xl">
                {isEstimate && <span className="text-muted">~</span>}
                {formatCurrency(animatedValue)}
              </h1>
              <p className={`font-data mt-3 text-lg font-medium ${marginColorClass}`}>
                {animatedMargin >= 0 ? "+" : ""}
                {animatedMargin.toFixed(1)}% vs. current price of {formatCurrency(confirmed.company_current_price)}
              </p>
              {confirmed.price_as_of_date && (
                <p className="mt-1.5 text-xs text-muted">
                  Price as of {confirmed.price_as_of_date} — Alpha Vantage&apos;s free tier reflects the latest daily
                  close, not real-time intraday data.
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
                Cohort-driven MRR trajectory, CAPM-derived WACC, and a Monte Carlo DCF —
                for public SaaS equities that traditional multiples mis-price.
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
            {confirmed ? "View pipeline" : "Enter a ticker below"} &rarr;
          </a>
          <a href="#distribution" className="underline-hover text-sm font-medium text-muted hover:text-ink">
            See distribution
          </a>
        </motion.div>
      </div>
    </div>
  );
}
