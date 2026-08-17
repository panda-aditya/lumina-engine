/**
 * components/ControlPanel.tsx
 *
 * Sliders for Target FCF Margin, Gross Churn, and Terminal Growth, plus
 * the Ticker Symbol input. CIK is no longer a field here — the backend
 * resolves it automatically from the ticker.
 *
 * API keys are NOT entered here anymore. They live in the backend's own
 * environment (see backend/.env.example) — this panel just shows whether
 * the backend has them configured, via GET /api/config, so "why is this
 * demo data" is always answerable without the user needing to manage
 * secrets in the browser at all.
 *
 * Every slider drag updates parent state immediately (driving the
 * zero-latency preview in page.tsx), while the backend recalculation is
 * debounced 300ms — see hooks/useDebouncedValue.ts.
 */

"use client";

import useSWR from "swr";
import { motion } from "framer-motion";
import { fetchConfigStatus } from "@/lib/api";
import { AssumptionInputs } from "@/types";

interface ControlPanelProps {
  values: AssumptionInputs;
  onChange: (next: AssumptionInputs) => void;
  ticker: string;
  onTickerChange: (next: string) => void;
  isRecalculating: boolean;
}

interface SliderConfig {
  key: keyof AssumptionInputs;
  label: string;
  min: number;
  max: number;
  step: number;
  format: (v: number) => string;
  helpText: string;
}

const SLIDERS: SliderConfig[] = [
  {
    key: "target_fcf_margin",
    label: "Target FCF Margin",
    min: -0.1,
    max: 0.45,
    step: 0.005,
    format: (v) => `${(v * 100).toFixed(1)}%`,
    helpText: "Steady-state free cash flow margin the model ramps toward.",
  },
  {
    key: "gross_churn_annual",
    label: "Gross Churn Rate",
    min: 0.0,
    max: 0.3,
    step: 0.005,
    format: (v) => `${(v * 100).toFixed(1)}%`,
    helpText: "Annual logo churn — drives the cohort retention curve.",
  },
  {
    key: "terminal_growth",
    label: "Terminal Growth Rate",
    min: 0.0,
    max: 0.05,
    step: 0.001,
    format: (v) => `${(v * 100).toFixed(1)}%`,
    helpText: "Perpetuity growth rate used in the DCF terminal value.",
  },
];

function StatusDot({ configured }: { configured: boolean }) {
  return (
    <span
      className="h-1.5 w-1.5 rounded-full"
      style={{ background: configured ? "var(--color-positive)" : "var(--color-muted)" }}
    />
  );
}

export default function ControlPanel({ values, onChange, ticker, onTickerChange, isRecalculating }: ControlPanelProps) {
  // Rarely changes, so a long refresh interval is plenty — this just
  // reflects whatever's in the backend's .env at startup.
  const { data: configStatus } = useSWR("config-status", () => fetchConfigStatus(), {
    refreshInterval: 60_000,
  });

  function handleSliderChange(key: keyof AssumptionInputs, raw: string) {
    onChange({ ...values, [key]: parseFloat(raw) });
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
        <motion.span
          animate={{ opacity: isRecalculating ? 1 : 0.3 }}
          transition={{ duration: 0.2 }}
          className="flex items-center gap-1.5 text-[10px] uppercase tracking-wide"
          style={{ color: "var(--color-accent-a)" }}
        >
          <motion.span
            animate={isRecalculating ? { scale: [1, 1.4, 1] } : { scale: 1 }}
            transition={{ duration: 1, repeat: isRecalculating ? Infinity : 0 }}
            className="h-1.5 w-1.5 rounded-full"
            style={{ backgroundColor: "var(--color-accent-a)" }}
          />
          Live
        </motion.span>
      </div>

      <label className="mt-4 flex flex-col gap-1.5">
        <span className="text-xs text-muted">Ticker Symbol</span>
        <input
          value={ticker}
          onChange={(e) => onTickerChange(e.target.value.toUpperCase())}
          className="font-data rounded-lg border border-border bg-canvas px-3 py-2 text-sm text-ink outline-none transition-colors focus:border-[var(--color-accent-a)]"
          placeholder="DDOG"
          spellCheck={false}
        />
        <span className="text-[11px] text-muted">CIK resolves automatically — no lookup needed.</span>
      </label>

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
              <StatusDot configured={configStatus.fred_configured} />
              <span className="text-ink">FRED</span>
              <span className="text-muted">{configStatus.fred_configured ? "configured" : "not set"}</span>
            </div>
          </div>
        ) : (
          <div className="mt-2 text-xs text-muted">Checking…</div>
        )}
        <p className="mt-2 text-[11px] leading-snug text-muted">
          Keys live in the backend&apos;s <code className="font-data">.env</code> file, not here — see{" "}
          <code className="font-data">backend/.env.example</code>.
        </p>
      </div>

      <div className="mt-6 h-px w-full bg-border" />

      <div className="mt-6 flex flex-col gap-6">
        {SLIDERS.map((slider) => {
          const value = values[slider.key];
          const fillPercent = ((value - slider.min) / (slider.max - slider.min)) * 100;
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
                  {slider.format(value)}
                </motion.span>
              </div>
              <input
                type="range"
                min={slider.min}
                max={slider.max}
                step={slider.step}
                value={value}
                onChange={(e) => handleSliderChange(slider.key, e.target.value)}
                style={{ ["--slider-fill" as string]: `${fillPercent}%` }}
                className="mt-3"
                aria-label={slider.label}
              />
              <p className="mt-2 text-[11px] leading-snug text-muted">{slider.helpText}</p>
            </div>
          );
        })}
      </div>
    </motion.div>
  );
}
