/**
 * lib/api.ts
 *
 * Thin client for the FastAPI backend. `fetchValuation` hits the single
 * `/api/valuation/{ticker}` endpoint; the ControlPanel calls this on every
 * slider change (debounced — see hooks/useDebouncedValue.ts) rather than
 * the frontend doing any valuation math itself.
 */

import { ConfigStatus, ValuationRequest, ValuationResponse } from "@/types";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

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
  signal?: AbortSignal
): Promise<ValuationResponse> {
  const res = await fetch(`${API_BASE_URL}/api/valuation/${encodeURIComponent(ticker)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
    signal,
  });

  if (!res.ok) {
    const detail = await res.json().catch(() => null);
    throw new ApiError(detail?.detail ?? `Request failed with status ${res.status}`, res.status);
  }

  return res.json();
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
