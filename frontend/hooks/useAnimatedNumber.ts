/**
 * hooks/useAnimatedNumber.ts
 *
 * Tweens a displayed number smoothly toward a new target whenever it
 * changes, instead of snapping — used for every live-updating figure
 * (calculation stepper values, headline value, fan chart median) so
 * slider-driven changes read as continuous motion, not a jump-cut.
 */

import { useEffect, useRef, useState } from "react";
import { animate } from "framer-motion";

export function useAnimatedNumber(target: number, durationSeconds: number = 0.5): number {
  const [display, setDisplay] = useState(target);
  const previousTarget = useRef(target);

  useEffect(() => {
    if (!Number.isFinite(target)) return;

    const controls = animate(previousTarget.current, target, {
      duration: durationSeconds,
      ease: "easeOut",
      onUpdate: (value) => setDisplay(value),
    });

    previousTarget.current = target;
    return () => controls.stop();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [target]);

  return display;
}
