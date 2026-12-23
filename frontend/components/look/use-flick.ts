import { useEffect, useRef, useState } from 'react';

/** Left is `no` (Not today), right is `yes` (Wear this). */
export type Side = 'no' | 'yes';

const PASSES = 110;
const SHOWS = 30;
// Less than this is a tap that wobbled.
const STARTS = 8;

/** A sideways drag. Up and down stay with the browser, which cancels the pointer when it scrolls. */
export function useFlick({ enabled, onFlick, onLean }: { enabled: boolean; onFlick?: (side: Side) => void; onLean?: (side: Side | null) => void }) {
  const start = useRef<{ x: number; pointer: number } | null>(null);
  const [moved, setMoved] = useState<number | null>(null);
  const lean: Side | null = moved === null || Math.abs(moved) <= SHOWS ? null : moved < 0 ? 'no' : 'yes';
  useEffect(() => { onLean?.(lean); }, [lean, onLean]);

  const end = () => {
    start.current = null;
    setMoved(null);
  };

  return {
    moved,
    lean,
    handlers: {
      onPointerDown: (event: React.PointerEvent) => {
        if (!enabled || !event.isPrimary || event.button !== 0 || (event.target as Element).closest('a, button')) return;
        start.current = { x: event.clientX, pointer: event.pointerId };
      },
      onPointerMove: (event: React.PointerEvent) => {
        if (start.current?.pointer !== event.pointerId) return;
        const distance = event.clientX - start.current.x;
        if (moved === null) {
          if (Math.abs(distance) < STARTS) return;
          event.currentTarget.setPointerCapture?.(event.pointerId);
        }
        setMoved(distance);
      },
      onPointerUp: (event: React.PointerEvent) => {
        if (start.current?.pointer !== event.pointerId) return;
        const distance = event.clientX - start.current.x;
        end();
        if (Math.abs(distance) > PASSES) onFlick?.(distance < 0 ? 'no' : 'yes');
      },
      onPointerCancel: end,
    },
  };
}
