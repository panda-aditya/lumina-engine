/**
 * components/ControlPanel.tsx
 *
 * Ticker input plus the assumption sliders: near-term revenue growth,
 * target FCF margin and terminal growth, and whether stock-based
 * compensation counts as a cost.
 *
 * Growth and margin start at the company's defaults (reported by the
 * backend in `company_defaults`): growth is what companies of its size and
 * recent growth typically did next year, the margin is its current one (or
 * the typical outcome when it isn't FCF-positive). An untouched slider is
 * `null` in state and shows the company default.
 * Moving it sets an explicit value; "Reset" returns to the defaults. The
 * slider range always includes the company default, however extreme.
 *
 * API keys are not entered here. They live in the backend's environment;
 * this panel only shows whether they're configured (GET /api/config).
 */

"use client";

import { FormEvent, useState } from "react";
import useSWR from "swr";
import { motion } from "framer-motion";
import { STATIC_MODE, fetchConfigStatus, fetchSnapshotIndex } from "@/lib/api";
import { resolveAssumptions } from "@/lib/preview";
import { formatPercent } from "@/lib/format";
import { AssumptionInputs, ValuationResponse } from "@/types";

interface ControlPanelProps {
  ticker: string;
  onTickerSubmit: (next: string) => void;
  values: AssumptionInputs;
  onChange: (next: AssumptionInputs) => void;
  onReset: () => void;
  confirmed: ValuationResponse | null;
  isRecalculating: boolean;
  visitorKey: string | null;
  onVisitorKeyChange: (key: string | null) => void;
}

const KEY_PATTERN = /^[A-Za-z0-9]{8,64}$/;

/** A visitor's own free Alpha Vantage key, offered only when the backend
 * has none. Kept in this tab's sessionStorage and sent in a request
 * header; the backend uses it for that request and never stores it. */
function VisitorKeyField({
  visitorKey,
  onChange,
}: {
  visitorKey: string | null;
  onChange: (key: string | null) => void;
}) {
  const [draft, setDraft] = useState("");
  const valid = KEY_PATTERN.test(draft.trim());

  if (visitorKey) {
    return (
      <div className="mt-2 flex items-center justify-between text-xs">
        <span className="text-ink">Using your key for this tab</span>
        <button type="button" className="text-muted underline hover:text-ink" onClick={() => onChange(null)}>
          Forget it
        </button>
      </div>
    );
  }
  return (
    <form
      className="mt-2 flex flex-col gap-1.5"
      onSubmit={(event) => {
        event.preventDefault();
        if (valid) onChange(draft.trim());
        setDraft("");
      }}
    >
      <label htmlFor="visitor-key" className="text-[11px] text-muted">
        No market-data key on this server. Use your own free{" "}
        <a
          className="underline hover:text-ink"
          href="https://www.alphavantage.co/support/#api-key"
          target="_blank"
          rel="noreferrer"
        >
          Alpha Vantage key
        </a>
        :
      </label>
      <div className="flex gap-2">
        <input
          id="visitor-key"
          type="password"
          autoComplete="off"
          spellCheck={false}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          className="font-data w-full rounded-md border border-border bg-surface px-2 py-1 text-xs text-ink"
          placeholder="your key"
        />
        <button
          type="submit"
          disabled={!valid}
          className="rounded-md bg-ink px-2 py-1 text-xs text-canvas disabled:opacity-40"
        >
          Use
        </button>
      </div>
      <span className="text-[11px] leading-snug text-muted">
        Kept only in this browser tab and sent for each valuation; the server never stores or logs it.
      </span>
    </form>
  );
}

type SliderKey = "near_term_growth" | "target_fcf_margin" | "terminal_growth";

interface SliderConfig {
  key: SliderKey;
  label: string;
  min: number;
  max: number;
  step: number;
  helpText: string;
  defaultCaption: (confirmed: ValuationResponse) => string;
}

const SLIDERS: SliderConfig[] = [
  {
    key: "near_term_growth",
    label: "Near-term Revenue Growth",
    min: -0.3,
    max: 0.8,
    step: 0.005,
    helpText: "Next year's growth; fades linearly to terminal growth by the end of the forecast.",
    defaultCaption: (c) =>
      c.market_signals.applied && c.market_signals.float_to_revenue !== null
        ? `Default ${formatPercent(c.company_defaults.near_term_growth)}: typical next year for its size, ` +
          `${formatPercent(c.metrics.growth_anchor)} recent growth and ` +
          `${c.market_signals.float_to_revenue.toFixed(1)}x market value / revenue`
        : `Default ${formatPercent(c.company_defaults.near_term_growth)}: typical next year for its size after ` +
          `${formatPercent(c.metrics.growth_anchor)} recent growth`,
  },
  {
    key: "target_fcf_margin",
    label: "Target FCF Margin",
    min: -0.3,
    max: 0.6,
    step: 0.005,
    helpText: "Free cash flow margin reached in the final forecast year, moving linearly from today's.",
    defaultCaption: (c) =>
      c.company_defaults.target_fcf_margin_source === "current"
        ? `Company default ${formatPercent(c.company_defaults.target_fcf_margin)} (current margin)`
        : `Default ${formatPercent(c.company_defaults.target_fcf_margin)}: typical five years on for companies not yet FCF-positive`,
  },
  {
    key: "terminal_growth",
    label: "Terminal Growth",
    min: -0.01,
    max: 0.05,
    step: 0.0025,
    helpText: "Perpetual growth after the forecast window (Gordon growth terminal value).",
    defaultCaption: () => "Default 2.5% (long-run nominal growth)",
  },
];

function StatusDot({ configured }: { configured: boolean }) {
  return (
    <span
      className="h-1.5 w-1.5 rounded-full"
      style={{
        background: configured ? "var(--color-positive)" : "var(--color-muted)",
      }}
    />
  );
}

export default function ControlPanel({
  ticker,
  onTickerSubmit,
  values,
  onChange,
  onReset,
  confirmed,
  isRecalculating,
  visitorKey,
  onVisitorKeyChange,
}: ControlPanelProps) {
  const [draftTicker, setDraftTicker] = useState(ticker);
  // A ticker set from outside (a link's ?ticker=) replaces the draft.
  const [shownTicker, setShownTicker] = useState(ticker);
  if (ticker !== shownTicker) {
    setShownTicker(ticker);
    setDraftTicker(ticker);
  }
  const { data: configStatus } = useSWR(STATIC_MODE ? null : "config-status", () => fetchConfigStatus(), {
    refreshInterval: 60_000,
  });
  const { data: snapshotIndex } = useSWR(STATIC_MODE ? "snapshot-index" : null, () => fetchSnapshotIndex());

  const resolved = confirmed ? resolveAssumptions(values, confirmed) : null;
  const isCustomized =
    values.near_term_growth !== null ||
    values.target_fcf_margin !== null ||
    values.terminal_growth !== 0.025 ||
    !values.treat_sbc_as_expense;

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    onTickerSubmit(draftTicker);
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4 }}
      className="card hover-glow rounded-2xl p-6"
    >
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold text-ink">Assumptions</h2>
        {!STATIC_MODE && (
          <motion.span
            animate={{ opacity: isRecalculating ? 1 : 0.3 }}
            transition={{ duration: 0.2 }}
            className="flex items-center gap-1.5 text-[10px] uppercase tracking-wide"
            style={{ color: "var(--color-accent-a)" }}
          >
            <motion.span
              animate={isRecalculating ? { scale: [1, 1.4, 1] } : { scale: 1 }}
              transition={{
                duration: 1,
                repeat: isRecalculating ? Infinity : 0,
              }}
              className="h-1.5 w-1.5 rounded-full"
              style={{ backgroundColor: "var(--color-accent-a)" }}
            />
            Live
          </motion.span>
        )}
      </div>

      {STATIC_MODE ? (
        <div className="mt-4 flex flex-col gap-1.5">
          <span id="company-label" className="text-xs text-muted">
            Company
          </span>
          <div role="group" aria-labelledby="company-label" className="flex flex-wrap gap-1.5">
            {(snapshotIndex?.tickers ?? []).map((t) => (
              <button
                key={t}
                type="button"
                aria-pressed={t === ticker}
                onClick={() => onTickerSubmit(t)}
                className={`font-data rounded-full border px-3 py-1 text-xs transition-colors ${
                  t === ticker
                    ? "border-transparent bg-primary text-primary-ink"
                    : "border-border bg-canvas text-ink hover:border-[var(--color-accent-a)]"
                }`}
              >
                {t}
              </button>
            ))}
          </div>
        </div>
      ) : (
        <form onSubmit={handleSubmit} className="mt-4 flex flex-col gap-1.5">
          <label htmlFor="ticker" className="text-xs text-muted">
            Ticker Symbol
          </label>
          <div className="flex gap-2">
            <input
              id="ticker"
              value={draftTicker}
              onChange={(e) => setDraftTicker(e.target.value.toUpperCase())}
              className="font-data min-w-0 flex-1 rounded-lg border border-border bg-canvas px-3 py-2 text-sm text-ink outline-none transition-colors focus:border-[var(--color-accent-a)]"
              placeholder="DDOG"
              maxLength={10}
              spellCheck={false}
              autoComplete="off"
            />
            <button
              type="submit"
              className="rounded-lg bg-primary px-3 py-2 text-xs font-medium text-primary-ink disabled:opacity-40"
              disabled={!draftTicker.trim() || draftTicker.trim() === ticker}
            >
              Value
            </button>
          </div>
          <span className="text-[11px] text-muted">Press Enter to load. CIK resolves automatically.</span>
        </form>
      )}

      {STATIC_MODE ? (
        <div className="mt-4 rounded-lg border border-border bg-canvas px-3 py-2.5 text-[11px] leading-snug text-muted">
          <div className="font-medium uppercase tracking-wide">Static snapshot</div>
          <p className="mt-1">
            Valued at default assumptions when this site was built
            {snapshotIndex ? ` (${snapshotIndex.generated_at.slice(0, 10)})` : ""}; moving a slider estimates the change
            in your browser. Run the app with its backend to value any US filer.
          </p>
        </div>
      ) : (
        <div className="mt-4 rounded-lg border border-border bg-canvas px-3 py-2.5">
          <div className="text-[11px] font-medium uppercase tracking-wide text-muted">Backend data sources</div>
          {configStatus ? (
            <div className="mt-2 flex flex-col gap-1.5 text-xs">
              <div className="flex items-center gap-2">
                <StatusDot configured={configStatus.alpha_vantage_configured} />
                <span className="text-ink">Alpha Vantage</span>
                <span className="text-muted">{configStatus.alpha_vantage_configured ? "configured" : "not set"}</span>
              </div>
              <div className="flex items-center gap-2">
                <StatusDot configured />
                <span className="text-ink">FRED</span>
                <span className="text-muted">
                  {configStatus.fred_configured ? "configured" : "public data, no key needed"}
                </span>
              </div>
              {!configStatus.alpha_vantage_configured && (
                <VisitorKeyField visitorKey={visitorKey} onChange={onVisitorKeyChange} />
              )}
            </div>
          ) : (
            <div className="mt-2 text-xs text-muted">Checking…</div>
          )}
          <p className="mt-2 text-[11px] leading-snug text-muted">
            The server&apos;s own keys live in the backend&apos;s <code className="font-data">.env</code> file — see{" "}
            <code className="font-data">backend/.env.example</code>.
          </p>
        </div>
      )}

      <div className="mt-6 h-px w-full bg-border" />

      {!resolved || !confirmed ? (
        <p className="mt-6 text-xs text-muted">Sliders unlock once a valuation loads.</p>
      ) : (
        <div className="mt-6 flex flex-col gap-6">
          {SLIDERS.map((slider) => {
            const value = resolved[slider.key];
            // Widen the range to include the company default, so it stays fixed while dragging.
            const companyDefault = slider.key === "terminal_growth" ? value : confirmed.company_defaults[slider.key];
            const min = Math.min(slider.min, Math.floor(Math.min(companyDefault, value) * 100) / 100);
            const max = Math.max(slider.max, Math.ceil(Math.max(companyDefault, value) * 100) / 100);
            const fillPercent = ((value - min) / (max - min)) * 100;
            return (
              <div key={slider.key}>
                <div className="flex items-baseline justify-between">
                  <span className="underline-hover text-sm text-ink">{slider.label}</span>
                  <motion.span
                    key={value}
                    initial={{ opacity: 0.4, y: -2 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.15 }}
                    className="font-data text-sm font-semibold text-ink"
                  >
                    {formatPercent(value)}
                  </motion.span>
                </div>
                <input
                  type="range"
                  min={min}
                  max={max}
                  step={slider.step}
                  value={value}
                  onChange={(e) =>
                    onChange({
                      ...values,
                      [slider.key]: parseFloat(e.target.value),
                    })
                  }
                  style={{ ["--slider-fill" as string]: `${fillPercent}%` }}
                  className="mt-3"
                  aria-label={slider.label}
                />
                <p className="mt-2 text-[11px] leading-snug text-muted">{slider.helpText}</p>
                <p className="mt-0.5 text-[11px] leading-snug text-muted">{slider.defaultCaption(confirmed)}</p>
              </div>
            );
          })}

          <label className="flex items-start gap-2.5 text-sm text-ink">
            <input
              type="checkbox"
              checked={values.treat_sbc_as_expense}
              onChange={(e) => onChange({ ...values, treat_sbc_as_expense: e.target.checked })}
              className="mt-1"
            />
            <span>
              Count stock-based compensation as a cost
              <span className="mt-0.5 block text-[11px] leading-snug text-muted">
                SBC is paid in dilution rather than cash; the model uses today&apos;s share count, so leaving it out
                would count that cost nowhere.
              </span>
            </span>
          </label>

          <div className="flex items-center justify-between text-[11px] text-muted">
            <span>{confirmed.assumptions.projection_years}-year forecast (set by growth)</span>
            <button
              type="button"
              onClick={onReset}
              disabled={!isCustomized}
              className="underline-hover text-ink disabled:cursor-default disabled:text-muted disabled:no-underline"
            >
              Reset to company defaults
            </button>
          </div>
        </div>
      )}
    </motion.div>
  );
}
