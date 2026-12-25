import { useLayoutEffect, useRef } from 'react';

// A little over the 300 ms in which Android takes two taps for a double tap.
export const DOUBLE_TAP = 350;

/** Drops a tap that began before the person could have seen what it lands on. Keyboard clicks pass. */
export function useTapGuard(shown: string) {
  const shownAt = useRef(-Infinity);
  const tappedAt = useRef(-Infinity);
  const press = useRef<{ at: number; early: boolean } | null>(null);
  useLayoutEffect(() => { shownAt.current = performance.now(); }, [shown]);

  const tooSoon = (at: number) => at - Math.max(shownAt.current, tappedAt.current) < DOUBLE_TAP;
  const onButton = (event: React.SyntheticEvent) => !!(event.target as Element).closest('a, button');
  const stale = () => !!press.current && (press.current.early || press.current.at < shownAt.current);

  return {
    onPointerDownCapture: (event: React.PointerEvent) => {
      if (!onButton(event)) return;
      const at = performance.now();
      press.current = { at, early: tooSoon(at) };
      if (!press.current.early) tappedAt.current = at;
    },
    onPointerUpCapture: (event: React.PointerEvent) => {
      if (onButton(event) && stale()) event.stopPropagation();
    },
    onClickCapture: (event: React.MouseEvent) => {
      if (event.detail === 0 || !onButton(event)) return;
      // A button that was off when it was pressed may report the click alone.
      const drop = press.current ? stale() : tooSoon(performance.now());
      press.current = null;
      if (!drop) return;
      event.preventDefault();
      event.stopPropagation();
    },
  };
}
