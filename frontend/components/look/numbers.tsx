import { TrendingUp } from 'lucide-react';
import { HEADING } from '@/components/settings/rows';
import { colorSwatch } from '@/lib/colors';
import { cn } from '@/lib/utils';

export interface BigNumber {
  label: string;
  value: string | number;
  note: string;
  /** Marks a number that is on the good side. */
  up?: boolean;
}

export function NumberGrid({ numbers }: { numbers: BigNumber[] }) {
  return (
    <dl className="grid grid-cols-2 border-t lg:grid-cols-4">
      {numbers.map(({ label, value, note, up }) => (
        <div key={label} className="row-span-3 grid min-w-0 grid-cols-1 grid-rows-subgrid border-b py-4 pr-4">
          <dt className={cn(HEADING, 'hyphens-auto break-words')}>{label}</dt>
          <dd className="pt-2 font-title text-display">{value}</dd>
          <dd className="flex items-center gap-1 pt-1 text-sm text-muted-foreground">
            {up && <TrendingUp aria-hidden="true" className="h-3 w-3 shrink-0 text-success" />}
            {note}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** A clothing color beside its name, or alone with a label. */
export function Swatch({ color, label }: { color: string; label?: string }) {
  return (
    <span
      role={label ? 'img' : undefined}
      aria-label={label}
      title={label}
      className="inline-block h-3.5 w-3.5 shrink-0 border border-muted-foreground/50"
      style={{ backgroundColor: colorSwatch(color) }}
    />
  );
}

/** One line of a bar chart. The value is always written out, so the bar itself is for the eye only. */
export function BarRow({ label, value, share, filled = 1, color, words, bad }: {
  label: string;
  value: string;
  /** Length of the bar, 0 to 1. */
  share: number;
  /** How much of the bar is dark, 0 to 1. */
  filled?: number;
  color?: string;
  /** Gives the value room for words. */
  words?: boolean;
  bad?: boolean;
}) {
  const percent = (part: number) => `${Math.min(Math.max(part, 0), 1) * 100}%`;
  return (
    <li className={cn('grid min-h-9 break-inside-avoid items-center gap-3 py-1', words ? 'grid-cols-3' : 'grid-cols-[minmax(0,1fr)_minmax(0,1fr)_4rem] sm:grid-cols-[minmax(0,2fr)_minmax(0,3fr)_4.5rem]')}>
      <span className="flex min-w-0 items-center gap-2 text-text leading-tight">
        {color && <Swatch color={color} />}
        <span className="min-w-0 hyphens-auto break-words">{label}</span>
      </span>
      <span aria-hidden="true">
        <span className="block h-1.5 bg-input" style={{ width: percent(share) }}>
          <span className={cn('block h-full', bad ? 'bg-danger' : 'bg-foreground')} style={{ width: percent(filled) }} />
        </span>
      </span>
      <span className="min-w-0 break-words text-right text-sm tabular-nums text-muted-foreground">{value}</span>
    </li>
  );
}
