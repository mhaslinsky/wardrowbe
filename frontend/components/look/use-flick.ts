import { useEffect, useRef, useState } from 'react';

/** Left is `no` (Not today), right is `yes` (Wear this). */
export type Side = 'no' | 'yes';

const PASSES = 110;
const SHOWS = 30;
// Less than this is a tap that wobbled.
const STARTS = 8;

/** The side an arrow key maps to on a focused picture. With a modifier the arrow is the browser's, such as Back. */
export function flickKey(event: React.KeyboardEvent): Side | null {
  if (event.target !== event.currentTarget || (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight')) return null;
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return null;
  event.preventDefault();
  if (event.repeat) return null;
  return event.key === 'ArrowLeft' ? 'no' : 'yes';
}

/** A sideways drag. Up and down stay with the browser, which cancels the pointer when it scrolls. */
export function useFlick({ target, enabled, onFlick, onLean }: {
  /** The outfit in front. A drag belongs to the one it began on. */
  target?: string;
  enabled: boolean;
  onFlick?: (side: Side, target: string) => void;
  onLean?: (side: Side | null) => void;
}) {
  const start = useRef<{ x: number; pointer: number; target: string } | null>(null);
  const [drag, setDrag] = useState<{ distance: number; target: string } | null>(null);
  const moved = drag && drag.target === target ? drag.distance : null;
  const lean: Side | null = moved === null || Math.abs(moved) <= SHOWS ? null : moved < 0 ? 'no' : 'yes';
  useEffect(() => { onLean?.(lean); }, [lean, onLean]);

  const end = () => {
    start.current = null;
    setDrag(null);
  };

  return {
    moved,
    lean,
    handlers: {
      onPointerDown: (event: React.PointerEvent) => {
        // A second finger is a pinch.
        if (!event.isPrimary) return end();
        if (!enabled || !target || event.button !== 0 || (event.target as Element).closest('a, button')) return;
        start.current = { x: event.clientX, pointer: event.pointerId, target };
      },
      onPointerMove: (event: React.PointerEvent) => {
        if (start.current?.pointer !== event.pointerId) return;
        const distance = event.clientX - start.current.x;
        if (!drag) {
          if (Math.abs(distance) < STARTS) return;
          event.currentTarget.setPointerCapture?.(event.pointerId);
        }
        setDrag({ distance, target: start.current.target });
      },
      onPointerUp: (event: React.PointerEvent) => {
        if (start.current?.pointer !== event.pointerId) return;
        const distance = event.clientX - start.current.x;
        const began = start.current.target;
        end();
        if (Math.abs(distance) > PASSES) onFlick?.(distance < 0 ? 'no' : 'yes', began);
      },
      onPointerCancel: end,
    },
  };
}
