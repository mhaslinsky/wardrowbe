import Link from 'next/link';
import { cn } from '@/lib/utils';

export interface BarAction {
  label: React.ReactNode;
  href?: string;
  onClick?: () => void;
  disabled?: boolean;
  /** The filled one. */
  main?: boolean;
}

function Action({ label, href, onClick, disabled, main }: BarAction) {
  const style = cn(
    'flex min-w-0 flex-1 items-center justify-center gap-2 border-t px-2 font-title text-action uppercase disabled:text-muted-foreground',
    main && 'border-primary bg-primary text-primary-foreground disabled:opacity-50 disabled:text-primary-foreground',
  );
  if (href && !disabled) {
    return <Link href={href} onClick={onClick} className={style}>{label}</Link>;
  }
  return <button type="button" onClick={onClick} disabled={disabled} className={style}>{label}</button>;
}

/** `data-action-bar` makes the page and floating notices leave room for it (globals.css). */
export function ActionBar({ first, second, className }: { first?: BarAction; second?: BarAction; className?: string }) {
  if (!first && !second) return null;
  return (
    <div data-action-bar className={cn('fixed inset-x-0 bottom-[var(--places)] z-40 flex h-14 bg-background pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)]', className)}>
      {first && <Action {...first} />}
      {second && <Action {...second} />}
    </div>
  );
}
