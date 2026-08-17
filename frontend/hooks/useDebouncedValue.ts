/**
 * hooks/useDebouncedValue.ts
 *
 * Debounces a rapidly-changing value (a slider being dragged) so the
 * backend is called once dragging pauses, not on every pixel of movement.
 * The backend itself responds in ~20ms (see backend/test_valuation.py and
 * the measured latency in main.py's cache design), so a short debounce
 * (150ms) is enough to keep the UI feeling instantaneous without firing
 * dozens of redundant requests per drag gesture.
 */

import { useEffect, useState } from "react";

export function useDebouncedValue<T>(value: T, delayMs: number = 150): T {
  const [debounced, setDebounced] = useState(value);

  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs);
    return () => clearTimeout(timer);
  }, [value, delayMs]);

  return debounced;
}
