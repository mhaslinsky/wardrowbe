'use client';

import { useId, useState } from 'react';
import { Archive, Droplets, Heart } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/button';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { useClothingTypes } from '@/lib/hooks/use-translated-constants';
import { cn } from '@/lib/utils';
import { ColorChart } from '@/components/look/color-chart';
import { CHART_COLORS, MOODS } from './color-moods';
import { FILTER_HEADING as HEADING, FilterWords as Words } from '@/components/look/filter-words';
import { ClosetView, MAIN_SORTS, SEASONS, SORT_OPTIONS } from './use-closet-view';

/** Sort, mood, color and season, with the rest under More. The sheet and the column both hold this. */
export function FilterControls({ view }: { view: ClosetView }) {
  const t = useTranslations('wardrobe');
  const tc = useTranslations('common');
  const seasons = useTranslations('constants.seasons');
  const clothingTypes = useClothingTypes();
  // What is set under More stays in sight.
  const [more, setMore] = useState(
    () => view.needsWash || view.favorite || view.archived || view.type !== 'all' || !MAIN_SORTS.includes(view.sortIndex),
  );
  const ids = useId();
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
      <ColorChart labelledBy={`${ids}-color`} selected={view.colors} onToggle={view.toggleColor} />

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
