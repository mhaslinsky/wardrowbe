'use client';

import { useId, useState } from 'react';
import { Archive, Check, Droplets, Heart } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/button';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { useClothingColors, useClothingTypes } from '@/lib/hooks/use-translated-constants';
import { cn } from '@/lib/utils';
import { CHART_COLORS, MOODS, tileInk } from './color-moods';
import { ClosetView, MAIN_SORTS, SEASONS, SORT_OPTIONS } from './use-closet-view';

const HEADING = 'px-4 pb-1 pt-3 text-label uppercase text-muted-foreground';

function Words({ label, choices }: {
  label: string;
  choices: { key: string; name: string; on: boolean; pick: () => void }[];
}) {
  const heading = useId();
  return (
    <>
      <h2 id={heading} className={HEADING}>{label}</h2>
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

/** Sort, mood, color and season, with the rest under More. The sheet and the column both hold this. */
export function FilterControls({ view }: { view: ClosetView }) {
  const t = useTranslations('wardrobe');
  const tc = useTranslations('common');
  const seasons = useTranslations('constants.seasons');
  const colorNames = useClothingColors();
  const clothingTypes = useClothingTypes();
  // What is set under More stays in sight.
  const [more, setMore] = useState(
    () => view.needsWash || view.favorite || view.archived || view.type !== 'all' || !MAIN_SORTS.includes(view.sortIndex),
  );
  const ids = useId();
  const nameOf = (color: string) => colorNames.find((one) => one.value === color)?.name ?? color;
  const toggles = [
    { label: t('needsWash'), Icon: Droplets, on: view.needsWash, set: view.setNeedsWash },
    { label: t('favorites'), Icon: Heart, on: view.favorite, set: view.setFavorite },
    { label: t('archive.filter'), Icon: Archive, on: view.archived, set: view.setArchived },
  ];

  return (
    <>
      <Words
        label={tc('sort')}
        choices={MAIN_SORTS.map((index) => ({
          key: SORT_OPTIONS[index].message,
          name: SORT_OPTIONS[index].message === 'newestFirst' ? t('closet.newest') : t(`sort.${SORT_OPTIONS[index].message}`),
          on: view.sortIndex === index,
          pick: () => view.chooseSort(index),
        }))}
      />

      <h2 id={`${ids}-mood`} className={HEADING}>{t('closet.mood')}</h2>
      <div role="group" aria-labelledby={`${ids}-mood`} className="grid grid-cols-5 gap-1.5 px-4">
        {MOODS.map((mood) => {
          const on = view.colors.length === mood.colors.length && mood.colors.every((color) => view.colors.includes(color));
          return (
            <button
              key={mood.name}
              type="button"
              aria-pressed={on}
              onClick={() => view.setColors(on ? [] : [...mood.colors])}
              className={cn('min-h-[52px] min-w-0 text-label uppercase', on ? 'font-bold text-highlight' : 'text-muted-foreground')}
            >
              <span aria-hidden className={cn('mb-1.5 flex h-[26px] outline outline-1 outline-border', on && 'border-b-2 border-current')}>
                {mood.colors.map((color) => (
                  <i key={color} className="flex-1" style={{ backgroundColor: CHART_COLORS.find((one) => one.value === color)?.hex }} />
                ))}
              </span>
              {t(`closet.moodName.${mood.name}`)}
            </button>
          );
        })}
      </div>

      <h2 id={`${ids}-color`} className={HEADING}>{t('closet.color')}</h2>
      <div role="group" aria-labelledby={`${ids}-color`} className="grid grid-cols-6 border-y">
        {CHART_COLORS.map((color) => {
          const on = view.colors.includes(color.value);
          const { dark, plate } = tileInk(color.hex);
          return (
            <button
              key={color.value}
              type="button"
              aria-pressed={on}
              onClick={() => view.toggleColor(color.value)}
              className={cn(
                'relative flex h-[50px] min-w-0 items-end break-words px-0.5 pb-[5px] text-left text-[10px] font-medium uppercase tracking-tighter leading-[11px] focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-4',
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

      <Words
        label={t('closet.season')}
        choices={SEASONS.map((season) => ({
          key: season,
          name: seasons(season),
          on: view.season === season,
          pick: () => view.setSeason(view.season === season ? null : season),
        }))}
      />

      <button
        type="button"
        aria-expanded={more}
        aria-controls={`${ids}-more`}
        onClick={() => setMore(!more)}
        className="min-h-11 w-full px-4 text-left text-label uppercase"
      >
        {t('closet.more')}
      </button>
      {more && (
        <div id={`${ids}-more`} className="flex flex-wrap gap-2 px-4 pb-3">
          <Select
            value={MAIN_SORTS.includes(view.sortIndex) ? '' : String(view.sortIndex)}
            onValueChange={(value) => view.chooseSort(Number(value))}
          >
            <SelectTrigger aria-label={t('closet.otherOrder')} className="h-11 w-44">
              <SelectValue placeholder={t('closet.otherOrder')} />
            </SelectTrigger>
            <SelectContent>
              {SORT_OPTIONS.map((option, index) =>
                MAIN_SORTS.includes(index) ? null : (
                  <SelectItem key={option.message} value={String(index)}>{t(`sort.${option.message}`)}</SelectItem>
                ),
              )}
            </SelectContent>
          </Select>
          <Select value={view.type} onValueChange={view.chooseType}>
            <SelectTrigger aria-label={t('closet.type')} className="h-11 w-40">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{t('allTypes')}</SelectItem>
              {clothingTypes.map((type) => (
                <SelectItem key={type.value} value={type.value}>{type.label}</SelectItem>
              ))}
            </SelectContent>
          </Select>
          {toggles.map(({ label, Icon, on, set }) => (
            <Button key={label} variant={on ? 'default' : 'outline'} aria-pressed={on} className="h-11 gap-1.5" onClick={() => set(!on)}>
              <Icon aria-hidden className="h-4 w-4" />
              {label}
            </Button>
          ))}
        </div>
      )}
    </>
  );
}
