'use client';

import { useEffect, useState, useSyncExternalStore } from 'react';
import { useTheme } from 'next-themes';
import { useTranslations } from 'next-intl';
import { Check } from 'lucide-react';
import { HEADING } from '@/components/settings/rows';
import { ACCENTS, DEFAULT_ACCENT, LOOK_BACKGROUNDS, chooseAccent, shownAccent, watchAccent } from '@/lib/look';
import { cn } from '@/lib/utils';

const MODES = ['light', 'dark', 'system'] as const;
const { light: PAPER, dark: INK } = LOOK_BACKGROUNDS;
// Each mode is painted as it looks, so its tile does not follow the mode in use. System is half and half.
const MODE_PAINT = {
  light: { background: PAPER, color: INK, check: INK },
  dark: { background: INK, color: PAPER, check: PAPER },
  system: { background: `linear-gradient(to right, ${PAPER} 50%, ${INK} 50%)`, color: INK, check: PAPER },
};

function Tile({ group, value, checked, onChoose, label, paint }: {
  group: string;
  value: string;
  checked: boolean;
  onChoose: () => void;
  label: string;
  paint: { background: string; color: string; check: string };
}) {
  return (
    <label
      className="relative flex h-20 min-w-0 cursor-pointer items-end p-2 font-title text-[11px] font-semibold uppercase leading-tight min-[400px]:text-[12px] min-[400px]:tracking-wide has-[:focus-visible]:outline has-[:focus-visible]:outline-2 has-[:focus-visible]:-outline-offset-4 min-[400px]:p-3"
      style={{ background: paint.background, color: paint.color }}
    >
      <input type="radio" className="sr-only" name={group} value={value} checked={checked} onChange={onChoose} />
      <span className="min-w-0 break-words">{label}</span>
      <Check aria-hidden="true" strokeWidth={2.5} style={{ color: paint.check }} className={cn('absolute right-2.5 top-2.5 h-[18px] w-[18px]', !checked && 'invisible')} />
    </label>
  );
}

export function LookSettings() {
  const t = useTranslations('settings.look');
  const { theme, resolvedTheme, setTheme } = useTheme();
  const accent = useSyncExternalStore(watchAccent, shownAccent, () => DEFAULT_ACCENT);
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  // Other tabs change the mode too, so it is read and never copied.
  const mode = MODES.find((candidate) => mounted && candidate === theme) ?? 'system';
  const shade = mounted && resolvedTheme === 'dark' ? 'dark' : 'light';

  return (
    <div className="-mx-4 space-y-6 sm:mx-0">
      <fieldset className="min-w-0">
        <legend className={cn(HEADING, 'px-4 pb-2 sm:px-0')}>{t('mode')}</legend>
        <div className="grid grid-cols-3 divide-x border-y sm:border-x">
          {MODES.map((candidate) => (
            <Tile
              key={candidate}
              group="look-mode"
              value={candidate}
              checked={mode === candidate}
              onChoose={() => setTheme(candidate)}
              label={t(`modes.${candidate}`)}
              paint={MODE_PAINT[candidate]}
            />
          ))}
        </div>
      </fieldset>
      <fieldset className="min-w-0">
        <legend className={cn(HEADING, 'px-4 pb-2 sm:px-0')}>{t('accent')}</legend>
        <div className="grid grid-cols-4">
          {ACCENTS.map((candidate) => (
            <Tile
              key={candidate.key}
              group="look-accent"
              value={candidate.key}
              checked={accent === candidate.key}
              onChoose={() => chooseAccent(candidate.key)}
              label={t(`colors.${candidate.key}`)}
              paint={{ background: candidate[shade].accent, color: LOOK_BACKGROUNDS[shade], check: LOOK_BACKGROUNDS[shade] }}
            />
          ))}
        </div>
      </fieldset>
      <p className="px-4 text-sm text-muted-foreground sm:px-0">{t('description')}</p>
    </div>
  );
}
