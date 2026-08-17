/**
 * hooks/useLocalStorageState.ts
 *
 * Persists a string to localStorage across sessions — used for the
 * Alpha Vantage / FRED API key fields so they don't need retyping on
 * every reload. SSR-safe: reads from localStorage only after mount, so
 * server-rendered and first-client-render markup match (no hydration
 * mismatch), then syncs to the stored value.
 */

import { useEffect, useState } from "react";

export function useLocalStorageState(key: string, initialValue: string = "") {
  const [value, setValue] = useState(initialValue);

  useEffect(() => {
    try {
      const stored = localStorage.getItem(key);
      // This synchronizes React state with an external system (localStorage)
      // read once on mount — exactly the case the rule's own guidance
      // describes as acceptable, not a cascading-render risk.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      if (stored !== null) setValue(stored);
    } catch {
      // localStorage can throw in privacy modes — falls back to in-memory state.
    }
  }, [key]);

  function update(next: string) {
    setValue(next);
    try {
      localStorage.setItem(key, next);
    } catch {
      // Ignore — value still works for this session via React state.
    }
  }

  return [value, update] as const;
}
