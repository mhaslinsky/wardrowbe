'use client';

import { useEffect, useState } from 'react';
import { useTheme } from 'next-themes';
import { useTranslations } from 'next-intl';
import { Check } from 'lucide-react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { ACCENTS, DEFAULT_ACCENT, type AccentKey, chooseAccent, storedAccent } from '@/lib/look';
import { cn } from '@/lib/utils';

const MODES = ['light', 'dark', 'system'] as const;

function Choice({ group, value, checked, onChoose, label, swatch }: {
  group: string;
  value: string;
  checked: boolean;
  onChoose: () => void;
  label: string;
  swatch?: string;
}) {
  return (
    <label
      className={cn(
        'flex min-h-11 cursor-pointer items-center gap-2 rounded-md border px-3 py-2 text-sm has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring',
        checked && 'border-highlight bg-highlight-soft font-medium'
      )}
    >
      <input type="radio" className="sr-only" name={group} value={value} checked={checked} onChange={onChoose} />
      {swatch && <span aria-hidden="true" className="h-4 w-4 shrink-0 rounded-full" style={{ backgroundColor: swatch }} />}
      <span className="min-w-0 flex-1 break-words">{label}</span>
      <Check aria-hidden="true" className={cn('h-4 w-4 shrink-0', !checked && 'invisible')} />
    </label>
  );
}

export function LookSettings() {
  const t = useTranslations('settings.look');
  const { theme, resolvedTheme, setTheme } = useTheme();
  const [accent, setAccent] = useState<AccentKey>(DEFAULT_ACCENT);
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setAccent(storedAccent());
    setMounted(true);
  }, []);

  // The header button and other tabs change the mode too, so it is read and never copied.
  const mode = MODES.find((candidate) => mounted && candidate === theme) ?? 'system';
  const shade = mounted && resolvedTheme === 'dark' ? 'dark' : 'light';

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('title')}</CardTitle>
        <CardDescription>{t('description')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <fieldset className="min-w-0">
          <legend className="mb-2 text-sm font-medium">{t('mode')}</legend>
          <div className="grid grid-cols-3 gap-2">
            {MODES.map((candidate) => (
              <Choice
                key={candidate}
                group="look-mode"
                value={candidate}
                checked={mode === candidate}
                onChoose={() => setTheme(candidate)}
                label={t(`modes.${candidate}`)}
              />
            ))}
          </div>
        </fieldset>
        <fieldset className="min-w-0">
          <legend className="mb-2 text-sm font-medium">{t('accent')}</legend>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {ACCENTS.map((candidate) => (
              <Choice
                key={candidate.key}
                group="look-accent"
                value={candidate.key}
                checked={accent === candidate.key}
                onChoose={() => {
                  chooseAccent(candidate.key);
                  setAccent(candidate.key);
                }}
                label={t(`colors.${candidate.key}`)}
                swatch={candidate[shade].accent}
              />
            ))}
          </div>
        </fieldset>
      </CardContent>
    </Card>
  );
}
