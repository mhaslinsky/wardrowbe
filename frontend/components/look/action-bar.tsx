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
}

// Chrome sends no click for a tap that follows a flick within 300 ms, so a touch acts when the finger lifts.
// The click that may still come can land on the neighbor, once a button is gone, so the whole bar shares the guard.
const CLICK_OF_A_LIFT = 700;

function Action({ label, href, onClick, disabled, main, accent, lifted }: BarAction & { lifted?: React.MutableRefObject<number> }) {
  const style = cn(
    'flex min-w-0 flex-1 items-center justify-center gap-2 border-t px-2 font-title text-action uppercase disabled:text-muted-foreground',
    main && 'border-primary bg-primary text-primary-foreground disabled:opacity-50 disabled:text-primary-foreground',
    accent && 'text-highlight disabled:text-muted-foreground',
  );
  if (href && !disabled) {
    return <Link href={href} onClick={onClick} className={style}>{label}</Link>;
  }
  const lift = (event: React.PointerEvent<HTMLButtonElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const outside = event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom;
    if (!lifted || event.pointerType === 'mouse' || disabled || outside) return;
    lifted.current = event.timeStamp;
    onClick?.();
  };
  const click = (event: React.MouseEvent) => {
    if (!lifted || event.timeStamp - lifted.current > CLICK_OF_A_LIFT) onClick?.();
  };
  return <button type="button" onPointerUp={lift} onClick={click} disabled={disabled} className={style}>{label}</button>;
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
  const lifted = useRef(-Infinity);
  const guard = flicked ? lifted : undefined;
  if (!first && !second && !middle) return null;
  return (
    <div data-action-bar className={cn(// On a computer no places bar sits below, so this one takes the inset itself.
      'fixed inset-x-0 bottom-[var(--places)] z-40 flex h-14 bg-background lg:bottom-0 lg:h-[calc(3.5rem+env(safe-area-inset-bottom))] lg:pb-[env(safe-area-inset-bottom)] pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)]', className)}>
      {first && <Action {...first} lifted={guard} />}
      {middle && <Action {...middle} lifted={guard} />}
      {second && <Action {...second} lifted={guard} />}
    </div>
  );
}
