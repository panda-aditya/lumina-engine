/**
 * app/page.tsx
 *
 * Main dashboard: state and data fetching. The backend resolves the CIK
 * from the ticker and reads API keys from its own environment, so the
 * request carries only the ticker and the assumptions.
 *
 * Assumption state:
 * - `assumptions` updates the instant a slider moves. `null` for growth or
 *   margin means "use the company's own default", which the backend
 *   derives from its filings and reports back in `company_defaults`.
 * - `debouncedAssumptions` (300 ms) is the SWR key, so the backend only
 *   recalculates once dragging pauses. `keepPreviousData` keeps the last
 *   response on screen meanwhile, and lib/preview.ts estimates the effect
 *   of the slider move from that response's own sensitivities.
 *
 * The ticker is committed on Enter (not on every keystroke), so typing
 * "MSFT" doesn't spend market-data quota on "M" and "MS" along the way.
 * It is kept in the address (?ticker=MSFT), so a link opens on that company.
 */

"use client";

import { useEffect, useState } from "react";
import useSWR from "swr";
import { motion } from "framer-motion";
import Dashboard from "@/components/Dashboard";
import { ApiError, STATIC_MODE, fetchSnapshotIndex, fetchValuation, loadVisitorKey, saveVisitorKey } from "@/lib/api";
import { computeOptimisticPreview } from "@/lib/preview";
import { useDebouncedValue } from "@/hooks/useDebouncedValue";
import { AssumptionInputs } from "@/types";

const DEFAULT_ASSUMPTIONS: AssumptionInputs = {
  near_term_growth: null,
  target_fcf_margin: null,
  terminal_growth: 0.025,
  treat_sbc_as_expense: true,
  sentiment_mode: "apply",
};

const N_TRIALS = 5000;

function errorMessage(error: unknown): string | null {
  if (!error) return null;
  if (error instanceof ApiError) return error.message;
  return "Couldn't reach the valuation API. Is the backend running?";
}

export default function Home() {
  // The static site opens on its first snapshot; the app on DDOG.
  const [chosenTicker, setTicker] = useState(STATIC_MODE ? "" : "DDOG");
  const { data: snapshotIndex } = useSWR(STATIC_MODE ? "snapshot-index" : null, () => fetchSnapshotIndex());
  const ticker = chosenTicker || snapshotIndex?.tickers[0] || "";

  useEffect(() => {
    // The address is state outside React (and absent from the prerendered
    // page), so it is read once after mounting.
    const fromAddress = new URLSearchParams(window.location.search).get("ticker")?.trim().toUpperCase();
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (fromAddress) setTicker(fromAddress);
  }, []);

  const [assumptions, setAssumptions] = useState<AssumptionInputs>(DEFAULT_ASSUMPTIONS);
  const debouncedAssumptions = useDebouncedValue(assumptions, 300);
  // A visitor's own market-data key, for when the backend has none (lib/api.ts).
  // Read once on mount; on the server (static prerender) there is no storage.
  const [visitorKey, setVisitorKey] = useState<string | null>(loadVisitorKey);

  function handleVisitorKeyChange(key: string | null) {
    saveVisitorKey(key);
    setVisitorKey(key);
  }

  const {
    data: confirmed,
    error,
    isValidating,
  } = useSWR(
    // In static mode only the market-signal mode selects a different snapshot.
    ticker
      ? [
          "valuation",
          ticker,
          STATIC_MODE
            ? {
                ...DEFAULT_ASSUMPTIONS,
                sentiment_mode: assumptions.sentiment_mode,
              }
            : debouncedAssumptions,
          visitorKey,
        ]
      : null,
    ([, t, a, key]: [string, string, AssumptionInputs, string | null]) =>
      fetchValuation(t, { ...a, n_trials: N_TRIALS }, undefined, key),
    { keepPreviousData: true, dedupingInterval: 0, revalidateOnFocus: false },
  );

  // A previous ticker's response stays on screen while the new one loads;
  // it must not be used to preview (or label) the new ticker.
  const current = confirmed && confirmed.ticker === ticker ? confirmed : null;
  const preview = current ? computeOptimisticPreview(current, assumptions) : null;

  function handleTickerSubmit(next: string) {
    const normalized = next.trim().toUpperCase();
    if (!normalized || normalized === ticker) return;
    setTicker(normalized);
    const address = new URL(window.location.href);
    address.searchParams.set("ticker", normalized);
    window.history.replaceState(null, "", address);
    // Company-specific defaults belong to the old company: start fresh.
    setAssumptions(DEFAULT_ASSUMPTIONS);
  }

  return (
    <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.4 }}>
      <Dashboard
        ticker={ticker}
        onTickerSubmit={handleTickerSubmit}
        assumptions={assumptions}
        onAssumptionsChange={setAssumptions}
        onResetAssumptions={() => setAssumptions(DEFAULT_ASSUMPTIONS)}
        confirmed={current}
        preview={preview}
        isEstimate={preview?.isEstimate ?? false}
        isValidating={isValidating}
        error={errorMessage(error)}
        visitorKey={visitorKey}
        onVisitorKeyChange={handleVisitorKeyChange}
      />
    </motion.div>
  );
}
