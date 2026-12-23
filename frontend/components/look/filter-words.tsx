'use client';

import { useId } from 'react';
import { cn } from '@/lib/utils';

export const FILTER_HEADING = 'px-4 pb-1 pt-3 text-label uppercase text-muted-foreground';

export function FilterWords({ label, choices }: {
  label: string;
  choices: { key: string; name: string; on: boolean; pick: () => void }[];
}) {
  const heading = useId();
  return (
    <>
      <h2 id={heading} className={FILTER_HEADING}>{label}</h2>
      <div role="group" aria-labelledby={heading} className="flex flex-wrap gap-x-2 px-2">
        {choices.map((choice) => (
          <button
            key={choice.key}
            type="button"
            aria-pressed={choice.on}
            onClick={choice.pick}
            className={cn('min-h-11 min-w-11 px-2 text-action uppercase', choice.on ? 'font-bold text-highlight' : 'text-muted-foreground')}
          >
            <span className={cn('border-b-2 pb-[3px]', choice.on ? 'border-current' : 'border-transparent')}>{choice.name}</span>
          </button>
        ))}
      </div>
    </>
  );
}
