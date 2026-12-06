/**
 * lib/api.ts
 *
 * Thin client for the FastAPI backend. `fetchValuation` hits the single
 * `/api/valuation/{ticker}` endpoint; the ControlPanel calls this on every
 * slider change (debounced — see hooks/useDebouncedValue.ts) rather than
 * the frontend doing any valuation math itself.
 *
 * Static mode (NEXT_PUBLIC_STATIC_SNAPSHOTS=1, the GitHub Pages build):
 * there is no backend. Valuations at default assumptions were computed by
 * the backend when the site was built (backend/scripts/build_snapshots.py)
 * and are read from /snapshots; slider moves are estimated locally
 * (lib/preview.ts).
 *
 * A visitor's own Alpha Vantage key (when the backend has none) is sent in
 * a header for that request only and kept in this browser tab's
 * sessionStorage, never in the URL or the request body.
 */

import { ConfigStatus, SentimentMode, ValuationRequest, ValuationResponse } from "@/types";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";
export const STATIC_MODE = process.env.NEXT_PUBLIC_STATIC_SNAPSHOTS === "1";
const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
export const MARKET_KEY_HEADER = "X-Alpha-Vantage-Key";
const VISITOR_KEY_STORAGE = "lumina.alphaVantageKey";

export interface SnapshotIndex {
  generated_at: string;
  tickers: string[];
}

type Snapshot = Record<SentimentMode, ValuationResponse>;

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
    this.name = "ApiError";
  }
}

export async function fetchValuation(
  ticker: string,
  request: ValuationRequest,
  signal?: AbortSignal,
  visitorKey?: string | null,
): Promise<ValuationResponse> {
  if (STATIC_MODE) return fetchSnapshot(ticker, request.sentiment_mode ?? "apply", signal);
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  if (visitorKey) headers[MARKET_KEY_HEADER] = visitorKey;
  const res = await fetch(`${API_BASE_URL}/api/valuation/${encodeURIComponent(ticker)}`, {
    method: "POST",
    headers,
    body: JSON.stringify(request),
    signal,
  });

  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new ApiError(errorDetail(body?.detail) ?? `Request failed with status ${res.status}`, res.status);
  }

  return res.json();
}

/** FastAPI sends `detail` as a string for HTTPException and as a list of
 * `{loc, msg}` objects for request-validation errors. */
function errorDetail(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as { loc?: unknown[]; msg?: string };
    const field = Array.isArray(first.loc) ? first.loc[first.loc.length - 1] : null;
    return `Invalid ${field ?? "request"}: ${first.msg ?? "validation failed"}`;
  }
  return null;
}

/** Whether the backend has live-data API keys configured — keys themselves
 * are never returned, just booleans. Used to show a real status indicator
 * in ControlPanel instead of asking the user to paste keys into the browser. */
export async function fetchConfigStatus(signal?: AbortSignal): Promise<ConfigStatus> {
  const res = await fetch(`${API_BASE_URL}/api/config`, { signal });
  if (!res.ok) {
    throw new ApiError(`Config status request failed with status ${res.status}`, res.status);
  }
  return res.json();
}

export async function fetchSnapshotIndex(signal?: AbortSignal): Promise<SnapshotIndex> {
  const res = await fetch(`${BASE_PATH}/snapshots/index.json`, { signal });
  if (!res.ok) throw new ApiError("This site's snapshots are missing.", res.status);
  return res.json();
}

async function fetchSnapshot(ticker: string, mode: SentimentMode, signal?: AbortSignal): Promise<ValuationResponse> {
  const res = await fetch(`${BASE_PATH}/snapshots/${encodeURIComponent(ticker)}.json`, { signal });
  if (!res.ok) {
    const index = await fetchSnapshotIndex(signal).catch(() => null);
    const list = index ? ` Available: ${index.tickers.join(", ")}.` : "";
    throw new ApiError(
      `This static demo has no snapshot for ${ticker}.${list} Run the app with its backend to value any US filer.`,
      404,
    );
  }
  const snapshot: Snapshot = await res.json();
  return snapshot[mode];
}

/** The visitor's own Alpha Vantage key, for this browser tab only. */
export function loadVisitorKey(): string | null {
  try {
    return window.sessionStorage.getItem(VISITOR_KEY_STORAGE);
  } catch {
    return null;
  }
}

export function saveVisitorKey(key: string | null): void {
  try {
    if (key) window.sessionStorage.setItem(VISITOR_KEY_STORAGE, key);
    else window.sessionStorage.removeItem(VISITOR_KEY_STORAGE);
  } catch {
    // Storage disabled: the key lasts until the page reloads.
  }
}
