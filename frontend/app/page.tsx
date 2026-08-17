/**
 * app/page.tsx
 *
 * Main dashboard: ControlPanel sidebar + a main column of MetricsGrid,
 * CalculationStepper, and FanChart. Neither `cik` nor API keys are part
 * of the request from here — the backend resolves CIK automatically from
 * the ticker, and reads Alpha Vantage/FRED keys from its own environment
 * (see backend/.env.example). The frontend never sees or sends a key at
 * all; ControlPanel just displays whether the backend has them configured
 * (via GET /api/config).
 *
 * State flow for the assumption sliders:
 * - `assumptions` (raw): updates the instant a slider moves. Drives the
 *   zero-latency client-side preview (lib/preview.ts) shown everywhere
 *   immediately, and the sliders' own numeric readouts.
 * - `debouncedAssumptions` (300ms via useDebouncedValue): drives the SWR
 *   key, so the real backend recalculation only fires once dragging
 *   pauses. `keepPreviousData` keeps the last confirmed response visible
 *   (rather than flashing a loading state) while a new one resolves.
 */

"use client";

import { useState } from "react";
import useSWR from "swr";
import { motion } from "framer-motion";
import Dashboard from "@/components/Dashboard";
import { fetchValuation } from "@/lib/api";
import { computeOptimisticPreview } from "@/lib/preview";
import { useDebouncedValue } from "@/hooks/useDebouncedValue";
import { AssumptionInputs, ValuationRequest } from "@/types";

const DEFAULT_ASSUMPTIONS: AssumptionInputs = {
  target_fcf_margin: 0.25,
  gross_churn_annual: 0.07,
  terminal_growth: 0.03,
};

const FIXED_REQUEST_FIELDS = {
  expansion_revenue_annual: 0.17,
  new_logo_growth_rate_annual: 0.18,
  cac: 14_000,
  arpu_annual: 38_000,
  gross_margin: 0.8,
  n_trials: 5000,
  projection_months: 60,
};

function buildRequest(assumptions: AssumptionInputs): ValuationRequest {
  return { ...FIXED_REQUEST_FIELDS, ...assumptions };
}

export default function Home() {
  const [ticker, setTicker] = useState("DDOG");
  const [assumptions, setAssumptions] = useState<AssumptionInputs>(DEFAULT_ASSUMPTIONS);

  const debouncedAssumptions = useDebouncedValue(assumptions, 300);
  const debouncedTicker = useDebouncedValue(ticker, 400);

  const {
    data: confirmed,
    error,
    isValidating,
  } = useSWR(
    debouncedTicker ? [debouncedTicker, debouncedAssumptions] : null,
    ([t, a]: [string, AssumptionInputs]) => fetchValuation(t, buildRequest(a)),
    { keepPreviousData: true, dedupingInterval: 0 }
  );

  const preview = confirmed ? computeOptimisticPreview(confirmed, debouncedAssumptions, assumptions) : null;
  const isEstimate = preview?.isEstimate ?? false;

  return (
    <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.4 }}>
      <Dashboard
        ticker={ticker}
        onTickerChange={setTicker}
        assumptions={assumptions}
        onAssumptionsChange={setAssumptions}
        confirmed={confirmed ?? null}
        preview={preview}
        isEstimate={isEstimate}
        isValidating={isValidating}
        error={error ? "Failed to reach the valuation API." : null}
      />
    </motion.div>
  );
}
