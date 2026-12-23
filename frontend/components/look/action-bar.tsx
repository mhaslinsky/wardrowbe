'use client';

import Link from 'next/link';
import { useRef } from 'react';
import { cn } from '@/lib/utils';

export interface BarAction {
  label: React.ReactNode;
  href?: string;
  onClick?: () => void;
  disabled?: boolean;
  /** The filled one. */
  main?: boolean;
  accent?: boolean;
  /** What a press is about. A release after it has changed does nothing. */
  of?: string;
}

// Chrome sends no click for a tap that follows a flick within 300 ms, so a touch acts when the finger lifts.
// The click that may still come can land on the neighbor, once a button is gone, so the whole bar shares the guard.
const CLICK_OF_A_LIFT = 700;

interface Guard {
  lifted: number;
  pressed?: { button: EventTarget; of?: string };
}

function Action({ label, href, onClick, disabled, main, accent, of, guard }: BarAction & { guard?: React.MutableRefObject<Guard> }) {
  const style = cn(
    'flex min-w-0 flex-1 items-center justify-center gap-2 border-t px-2 font-title text-action uppercase disabled:text-muted-foreground',
    main && 'border-primary bg-primary text-primary-foreground disabled:opacity-50 disabled:text-primary-foreground',
    accent && 'text-highlight disabled:text-muted-foreground',
  );
  if (href && !disabled) {
    return <Link href={href} onClick={onClick} className={style}>{label}</Link>;
  }
  const press = (event: React.PointerEvent) => {
    if (guard && event.button === 0) guard.current.pressed = { button: event.currentTarget, of };
  };
  const lift = (event: React.PointerEvent<HTMLButtonElement>) => {
    if (!guard || disabled || event.button !== 0 || (event.pointerType !== 'touch' && event.pointerType !== 'pen')) return;
    const { pressed } = guard.current;
    if (pressed?.button !== event.currentTarget || pressed.of !== of) return;
    const box = event.currentTarget.getBoundingClientRect();
    if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) return;
    guard.current.lifted = event.timeStamp;
    onClick?.();
  };
  const click = (event: React.MouseEvent) => {
    // A keyboard or screen reader click carries no count.
    if (guard && event.detail !== 0) {
      const { lifted, pressed } = guard.current;
      if (event.timeStamp - lifted <= CLICK_OF_A_LIFT) return;
      if (pressed?.button === event.currentTarget && pressed.of !== of) return;
    }
    onClick?.();
  };
  return <button type="button" onPointerDown={press} onPointerUp={lift} onClick={click} disabled={disabled} className={style}>{label}</button>;
}

/** `data-action-bar` makes the page and floating notices leave room for it (globals.css). */
export function ActionBar({ first, middle, second, className, flicked }: {
  first?: BarAction;
  middle?: BarAction;
  second?: BarAction;
  className?: string;
  /** The bar stands under a picture that is flicked. */
  flicked?: boolean;
}) {
  const state = useRef<Guard>({ lifted: -Infinity });
  const guard = flicked ? state : undefined;
  if (!first && !second && !middle) return null;
  return (
    <div data-action-bar className={cn(// On a computer no places bar sits below, so this one takes the inset itself.
      'fixed inset-x-0 bottom-[var(--places)] z-40 flex h-14 bg-background lg:bottom-0 lg:h-[calc(3.5rem+env(safe-area-inset-bottom))] lg:pb-[env(safe-area-inset-bottom)] pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)]', className)}>
      {first && <Action {...first} guard={guard} />}
      {middle && <Action {...middle} guard={guard} />}
      {second && <Action {...second} guard={guard} />}
    </div>
  );
}
