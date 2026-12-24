import { useId } from 'react';
import { Label } from '@/components/ui/label';
import { useScrollToHash } from '@/lib/hooks/use-scroll-to-hash';
import { cn } from '@/lib/utils';

export const HEADING = 'text-label uppercase text-muted-foreground';
/** A control at the right end of a row: the row's line is its only edge. */
export const FIELD = 'h-11 [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none rounded-none border-0 bg-transparent px-0 text-right text-text focus-visible:ring-inset focus-visible:ring-offset-0';
export const SELECT = cn(FIELD, 'w-auto max-w-[65%] shrink-0 gap-2 focus:ring-inset focus:ring-offset-0 [&>span]:text-right');
export const WIDE_SELECT = cn(SELECT, 'w-full max-w-full text-left [&>span]:text-left');
/** The browser's own select, for the end of a row. */
export const SELECT_BOX = 'h-11 min-w-0 max-w-[60%] bg-background text-right text-text';
/** A field under its label, for text that can be long. */
export const WIDE_FIELD = cn(FIELD, 'text-left');
/** Makes a switch 44 px tall to the finger. */
export const SWITCH = "relative after:absolute after:inset-x-0 after:-inset-y-3 after:content-['']";
export const WORD_BUTTON = 'flex min-h-11 items-center gap-2 font-title text-action uppercase text-highlight disabled:text-muted-foreground';

/** One part of a settings page. A page with a single part needs no heading. */
export function SettingsPart({ id = '', title, hint, children, ...rest }: {
  id?: string;
  title?: string;
  hint?: string;
  children: React.ReactNode;
  'data-posthog-measurements'?: boolean;
}) {
  const heading = useId();
  const part = useScrollToHash<HTMLElement>(id);
  return (
    <section {...rest} id={id || undefined} ref={part} aria-labelledby={title && heading} className="min-w-0 scroll-mt-16 lg:scroll-mt-32">
      {title && <h2 id={heading} className={cn(HEADING, 'pb-2')}>{title}</h2>}
      {hint && <p className="pb-2 text-sm text-muted-foreground">{hint}</p>}
      <div className="border-t">{children}</div>
    </section>
  );
}

/** The label on the left and its control on the right, with a line below. */
export function SettingsRow({ label, htmlFor, wide, children }: {
  label: string;
  htmlFor?: string;
  /** Puts the control under the label. */
  wide?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div className={cn('border-b', wide ? 'pt-2' : 'flex min-h-14 items-center justify-between gap-4 py-1')}>
      <Label htmlFor={htmlFor} className={cn('min-w-0 break-words font-normal', wide ? 'text-sm text-muted-foreground' : 'text-text')}>{label}</Label>
      {children}
    </div>
  );
}
