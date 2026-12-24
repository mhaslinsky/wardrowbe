'use client';

import { useTranslations } from 'next-intl';
import { Swatch } from '@/components/look/numbers';
import { WORD_BUTTON } from '@/components/settings/rows';
import { useColorLabel } from '@/lib/hooks/use-translated-constants';
import type { AvoidScope } from '@/lib/types';
import { cn } from '@/lib/utils';

/** Each color to avoid with where it counts. A tap switches it. */
export function AvoidScopes({ labelledBy, colors, scopes = {}, onChange }: {
  labelledBy: string;
  colors: readonly string[];
  scopes?: Record<string, AvoidScope>;
  onChange: (scopes: Record<string, AvoidScope>) => void;
}) {
  const t = useTranslations('settings.colors.scope');
  const colorLabel = useColorLabel();
  if (!colors.length) return null;
  // A color without a scope was just added, and the server starts those near the face.
  const current = Object.fromEntries(colors.map((color) => [color, scopes[color] ?? 'near_face']));
  return (
    <ul aria-labelledby={labelledBy} className="px-4 sm:px-0 lg:grid lg:grid-cols-2 lg:gap-x-8">
      {colors.map((color) => (
        <li key={color} className="border-b">
          <button
            type="button"
            onClick={() => onChange({ ...current, [color]: current[color] === 'near_face' ? 'everywhere' : 'near_face' })}
            className="flex min-h-12 w-full items-center justify-between gap-4 text-left"
          >
            <span className="flex min-w-0 items-center gap-2 text-text"><Swatch color={color} />{colorLabel(color)}</span>
            <span className={cn(WORD_BUTTON, 'shrink-0')}>{t(current[color])}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}
