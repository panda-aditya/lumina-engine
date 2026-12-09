/**
 * components/Hero.tsx
 *
 * The top of the page, written like an entry on adityapanda.dev so the two
 * read as one site: the site's header (its mark and name lead home, with the
 * write-up and the code one click away), then a sentence for a headline
 * ("Apple is worth $139." with the accent full stop), the reverse DCF as
 * the lede, chips with the figures that matter, and the company picker.
 * The value and margin of safety come from Dashboard, so the headline and
 * the Value section always show the same numbers.
 */

"use client";

import { FormEvent, useState } from "react";
import useSWR from "swr";
import { ValuationResponse } from "@/types";
import { useAnimatedNumber } from "@/hooks/useAnimatedNumber";
import { displayName, formatHeadlinePrice, formatPercent, formatPrice, formatSignedPercent } from "@/lib/format";
import { STATIC_MODE, fetchSnapshotIndex } from "@/lib/api";

export const SITE_URL = "https://adityapanda.dev";
export const WRITE_UP_URL = "https://adityapanda.dev/projects/lumina-engine";
export const REPO_URL = "https://github.com/panda-aditya/lumina-engine";

const SECTIONS = [
  ["value", "Value"],
  ["trajectory", "Revenue"],
  ["pipeline", "Pipeline"],
  ["distribution", "Distribution"],
  ["sensitivity", "Sensitivity"],
] as const;

export function Mark() {
  return (
    <span className="mark" aria-hidden="true">
      {Array.from({ length: 9 }, (_, k) => (
        <i key={k} />
      ))}
    </span>
  );
}

/** The site's header: mark and name lead home, "/ Lumina" says where you are. */
export function SiteHeader() {
  return (
    <header className="sticky top-0 z-30 border-b border-border bg-canvas/85 backdrop-blur-md">
      <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-x-6 gap-y-2 px-[var(--pad)] py-3">
        <div className="flex items-center gap-3">
          <a href={SITE_URL} className="flex min-h-11 items-center gap-3 no-underline" aria-label="Aditya Panda, home">
            <Mark />
            <b className="text-base font-semibold tracking-[-0.01em]">Aditya Panda</b>
          </a>
          <span className="font-data text-xs uppercase tracking-[0.08em] text-muted">/ Lumina</span>
        </div>
        <nav aria-label="Sections" className="order-3 flex w-full gap-1.5 overflow-x-auto md:order-none md:w-auto">
          {SECTIONS.map(([id, label]) => (
            <a key={id} href={`#${id}`} className="pill shrink-0">
              {label}
            </a>
          ))}
        </nav>
        <nav aria-label="Elsewhere" className="flex items-center gap-2">
          <a href={WRITE_UP_URL} className="hl px-2">
            <span aria-hidden="true">←&nbsp;</span>Write-up
          </a>
          <a
            href={REPO_URL}
            className="pill min-h-11 px-4 text-ink"
            target="_blank"
            rel="noopener noreferrer"
            aria-label="Lumina on GitHub (opens in a new tab)"
          >
            GitHub ↗
          </a>
        </nav>
      </div>
    </header>
  );
}

interface HeroProps {
  ticker: string;
  onTickerSubmit: (next: string) => void;
  confirmed: ValuationResponse | null;
  headlineValue: number;
  marginOfSafety: number;
  isEstimate: boolean;
}

/** The reverse DCF in one line: the revenue growth the price needs, against the model's, over the same window. */
function ImpliedGrowth({ confirmed }: { confirmed: ValuationResponse }) {
  const e = confirmed.market_expectations;
  const price = formatPrice(confirmed.company_current_price);
  if (e.implied_revenue_growth === null) {
    return (
      <>
        At {price}, no revenue growth between −50% and +150% a year reproduces the price at the model&apos;s margins.
      </>
    );
  }
  return (
    <>
      At {price}, the price implies revenue growth of about {formatPercent(e.implied_revenue_growth)} a year for{" "}
      {e.window_years} years. The model, working from how similar companies actually grew, assumes{" "}
      {formatPercent(e.model_revenue_growth)}.
    </>
  );
}

function CompanyPicker({ ticker, onTickerSubmit }: { ticker: string; onTickerSubmit: (next: string) => void }) {
  const { data: snapshotIndex } = useSWR(STATIC_MODE ? "snapshot-index" : null, () => fetchSnapshotIndex());
  const [draft, setDraft] = useState(ticker);
  const [shown, setShown] = useState(ticker);
  if (ticker !== shown) {
    setShown(ticker);
    setDraft(ticker);
  }

  if (STATIC_MODE) {
    return (
      <div role="group" aria-labelledby="company-label" className="flex flex-wrap items-center gap-2">
        <span id="company-label" className="mr-2 font-data text-xs uppercase tracking-[0.08em] text-muted">
          Company
        </span>
        {(snapshotIndex?.tickers ?? []).map((t) => (
          <button
            key={t}
            type="button"
            aria-pressed={t === ticker}
            onClick={() => onTickerSubmit(t)}
            className="pill min-h-11 px-3.5"
          >
            {t}
          </button>
        ))}
      </div>
    );
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    onTickerSubmit(draft);
  }
  return (
    <form onSubmit={submit} className="flex flex-wrap items-center gap-2">
      <label htmlFor="ticker" className="mr-2 font-data text-xs uppercase tracking-[0.08em] text-muted">
        Ticker
      </label>
      <input
        id="ticker"
        value={draft}
        onChange={(e) => setDraft(e.target.value.toUpperCase())}
        className="font-data min-h-11 w-36 rounded-full border border-border bg-transparent px-4 text-sm text-ink outline-none focus:border-ink"
        placeholder="DDOG"
        maxLength={10}
        spellCheck={false}
        autoComplete="off"
      />
      <button type="submit" className="btn" disabled={!draft.trim() || draft.trim() === ticker}>
        Value <span aria-hidden="true">→</span>
      </button>
      <span className="w-full text-xs text-muted">Any US filer. Press Enter to load; the CIK resolves itself.</span>
    </form>
  );
}

function dataStatus(confirmed: ValuationResponse): string {
  const d = confirmed.demo_mode;
  if (d.risk_free_rate && !d.financials && !d.market_data) {
    return `Risk-free rate is a ${(confirmed.wacc.risk_free_rate * 100).toFixed(1)}% placeholder (FRED unavailable)`;
  }
  if (d.financials || d.market_data) {
    return STATIC_MODE ? "Demo data: built without live data for this company" : "Demo data: live data unavailable";
  }
  return STATIC_MODE ? "Snapshot of SEC filings and market data" : "Live SEC filings and market data";
}

export default function Hero({ ticker, onTickerSubmit, confirmed, headlineValue, marginOfSafety, isEstimate }: HeroProps) {
  const animatedValue = useAnimatedNumber(headlineValue);
  const p = (key: string) => confirmed?.fan_chart.find((x) => x.percentile === key)?.value_per_share ?? 0;

  return (
    <section className="mx-auto w-full max-w-[1440px] px-[var(--pad)] pb-16 pt-20 sm:pt-28" aria-labelledby="headline">
      {confirmed ? (
        <>
          <p className="kick">
            <span>
              <span className="n">Lumina</span> · {confirmed.ticker}
              {confirmed.price_as_of_date ? ` · price as of ${confirmed.price_as_of_date}` : ""}
            </span>
          </p>
          <h1 id="headline" className="display mt-5 max-w-[14ch] text-[clamp(46px,7vw,112px)]">
            {displayName(confirmed.company_name || confirmed.ticker)} is worth {isEstimate && "~"}
            {formatHeadlinePrice(animatedValue)}
            <b>.</b>
          </h1>
          <p className="mt-6 max-w-[56ch] text-[clamp(16px,1.25vw,19px)] leading-normal">
            <ImpliedGrowth confirmed={confirmed} />
          </p>
          <ul className="chips mt-7">
            <li className="hi">
              {formatSignedPercent(marginOfSafety)} vs price {formatPrice(confirmed.company_current_price)}
            </li>
            <li>
              P10–P90 {formatHeadlinePrice(p("P10"))}–{formatHeadlinePrice(p("P90"))}
            </li>
            <li>
              WACC {formatPercent(confirmed.wacc.wacc, 2)} · β {confirmed.wacc.beta.toFixed(2)}
            </li>
            <li>{confirmed.monte_carlo.n_trials.toLocaleString("en-US")} trials</li>
            <li>{dataStatus(confirmed)}</li>
          </ul>
        </>
      ) : (
        <>
          <p className="kick">
            <span>
              <span className="n">Lumina</span> · Valuation engine
            </span>
          </p>
          <h1 id="headline" className="display mt-5 max-w-[14ch] text-[clamp(46px,7vw,112px)]">
            Know what it&apos;s really worth<b>.</b>
          </h1>
          <p className="mt-6 max-w-[56ch] text-[clamp(16px,1.25vw,19px)] leading-normal">
            A free-cash-flow DCF built from a company&apos;s own SEC filings, with a market-implied reverse DCF and a
            Monte Carlo range, for US-listed operating companies.
          </p>
        </>
      )}
      <div className="mt-8">
        <CompanyPicker ticker={ticker} onTickerSubmit={onTickerSubmit} />
      </div>
    </section>
  );
}
