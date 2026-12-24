'use client';

import { Check } from 'lucide-react';
import { CHART_COLORS, tileInk } from '@/components/look/closet/color-moods';
import { useClothingColors } from '@/lib/hooks/use-translated-constants';
import { cn } from '@/lib/utils';

/** Every color as a tile with its name. The chosen ones carry a check. */
export function ColorChart({ labelledBy, selected, onToggle }: {
  labelledBy: string;
  selected: readonly string[];
  onToggle: (color: string) => void;
}) {
  const colorNames = useClothingColors();
  const nameOf = (color: string) => colorNames.find((one) => one.value === color)?.name ?? color;
  return (
    <div role="group" aria-labelledby={labelledBy} className="grid grid-cols-6 border-y">
      {CHART_COLORS.map((color) => {
        const on = selected.includes(color.value);
        const { dark, plate } = tileInk(color.hex);
        return (
          <button
            key={color.value}
            type="button"
            title={nameOf(color.value)}
            aria-pressed={on}
            onClick={() => onToggle(color.value)}
            className={cn(
              'relative flex h-[50px] min-w-0 items-end px-0.5 [overflow-wrap:anywhere] pb-[5px] text-left text-[10px] font-medium uppercase tracking-tighter leading-[11px] focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-4',
              dark ? 'text-photo-ink' : 'text-photo-paper',
            )}
            style={{ backgroundColor: color.hex }}
          >
            {plate ? <span className="max-w-full bg-photo-paper px-0.5 text-photo-ink">{nameOf(color.value)}</span> : nameOf(color.value)}
            {on && <Check aria-hidden strokeWidth={3} className="absolute right-1.5 top-1.5 h-4 w-4" />}
          </button>
        );
      })}
    </div>
  );
}
