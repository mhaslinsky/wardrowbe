'use client';

import Link from 'next/link';
import { useRef, useState } from 'react';
import { useTranslations } from 'next-intl';
import { FilterWords } from '@/components/look/filter-words';
import { clothesClass } from '@/components/look/tile';
import { Button } from '@/components/ui/button';
import { garmentImageUrl } from '@/lib/garment-image';
import { usePreferences } from '@/lib/hooks/use-preferences';
import { useOccasionOptions, useTypeLabel, useWeatherConditionLabel } from '@/lib/hooks/use-translated-constants';
import { useWeather } from '@/lib/hooks/use-weather';
import { LOCATION_ADDRESS } from '@/lib/places';
import { displayValue, formatTemp, toCelsius, toF, type TempUnit } from '@/lib/temperature';
import type { CurrentWeather, Item, SuggestRequest } from '@/lib/types';
import { cn } from '@/lib/utils';
import { PiecePicker } from './piece-picker';

const CONDITIONS = { sunny: 'clear', cloudy: 'cloudy', rainy: 'rain' } as const;
const RAIN_CHANCE = { sunny: 10, cloudy: 30, rainy: 80 } as const;
type Condition = keyof typeof CONDITIONS;

export interface Wish {
  occasion: string;
  piece: Item | null;
  /** In place of the forecast, in Celsius. */
  weather: { temperature: number; condition: Condition } | null;
}

export const requestFor = ({ occasion, piece, weather }: Wish): SuggestRequest => ({
  occasion,
  include_items: piece ? [piece.id] : [],
  ...(weather && {
    weather_override: {
      ...weather,
      feels_like: weather.temperature,
      humidity: 50,
      precipitation_chance: RAIN_CHANCE[weather.condition],
    },
  }),
});

const WORD = 'min-h-11 min-w-11 px-2 font-title text-action uppercase underline underline-offset-4';

/** What to suggest for the day. */
export function Ask({ wish, onWish, current, children }: {
  wish: Wish;
  onWish: (change: Partial<Wish>) => void;
  /** The weather outside belongs to this day. */
  current: boolean;
  /** The buttons that send it. */
  children: React.ReactNode;
}) {
  const t = useTranslations('suggest');
  const details = useTranslations('outfits.details');
  const conditions = useTranslations('constants.weatherConditions');
  const typeLabel = useTypeLabel();
  const { data: preferences } = usePreferences();
  const unit: TempUnit = preferences?.temperature_unit === 'fahrenheit' ? 'fahrenheit' : 'celsius';
  const occasions = useOccasionOptions([preferences?.default_occasion, wish.occasion]);
  const [picking, setPicking] = useState(false);
  const pick = useRef<HTMLButtonElement>(null);
  const { piece, weather } = wish;
  const picture = piece && garmentImageUrl(piece, 'small');
  const shownDegrees = (celsius: number) => (unit === 'fahrenheit' ? Math.round(toF(celsius)) : celsius);

  return (
    <div className="space-y-3">
      <div className="-mx-4 lg:-mt-3">
        <FilterWords
          label={details('occasion')}
          choices={occasions.map(({ value, label }) => ({ key: value, name: label, on: value === wish.occasion, pick: () => onWish({ occasion: value }) }))}
        />
        <FilterWords
          label={t('weatherOverride.title')}
          choices={[
            { key: 'forecast', name: t('weatherOverride.forecast'), on: !weather, pick: () => onWish({ weather: null }) },
            ...(Object.keys(CONDITIONS) as Condition[]).map((condition) => ({
              key: condition,
              name: conditions(CONDITIONS[condition]),
              on: weather?.condition === condition,
              pick: () => onWish({ weather: { temperature: weather?.temperature ?? 20, condition } }),
            })),
          ]}
        />
      </div>
      {weather ? (
        <label className="flex min-h-11 items-center gap-3">
          <span className="sr-only">{t('weatherOverride.temperature')}</span>
          <input
            type="range"
            min={shownDegrees(-10)}
            max={shownDegrees(40)}
            value={shownDegrees(weather.temperature)}
            onChange={(event) => {
              const degrees = Number(event.target.value);
              onWish({ weather: { ...weather, temperature: unit === 'fahrenheit' ? Math.round(toCelsius(degrees)) : degrees } });
            }}
            className="h-11 min-w-0 flex-1 accent-highlight"
          />
          <span className="w-14 text-right">{formatTemp(weather.temperature, unit)}</span>
        </label>
      ) : current && <WeatherNow unit={unit} />}
      {piece ? (
        <div className="flex items-center gap-3">
          <span className="block h-16 w-16 shrink-0 bg-plate p-1">
            {picture && (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={picture} alt="" className={cn(clothesClass(picture), 'h-full w-full object-contain')} />
            )}
          </span>
          <div className="min-w-0 flex-1">
            <p className="line-clamp-2 break-words px-2 font-semibold">{piece.name || typeLabel(piece.type)}</p>
            <button ref={pick} type="button" className={WORD} onClick={() => setPicking(true)}>{t('baseItem.change')}</button>
            <button type="button" className={WORD} onClick={() => onWish({ piece: null })}>{t('baseItem.remove')}</button>
          </div>
        </div>
      ) : (
        <button ref={pick} type="button" className={cn(WORD, '-ml-2 block text-left')} onClick={() => setPicking(true)}>{t('baseItem.chooseItem')}</button>
      )}
      <div className="flex gap-2 [&>*]:min-h-11 [&>*]:min-w-0 [&>*]:flex-1">{children}</div>
      {picking && (
        <PiecePicker
          onClose={() => setPicking(false)}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            pick.current?.focus();
          }}
          piece={piece}
          onPick={(next) => onWish({ piece: next })}
        />
      )}
    </div>
  );
}

function hintFor({ temperature, precipitation_chance: rainChance, condition }: CurrentWeather) {
  if (rainChance > 50) return 'rainy';
  if (temperature < 10) return 'cold';
  if (temperature < 18) return 'mild';
  if (temperature > 28) return 'hot';
  return condition.toLowerCase().includes('wind') ? 'windy' : 'nice';
}

function WeatherNow({ unit }: { unit: TempUnit }) {
  const t = useTranslations('suggest');
  const today = useTranslations('dashboard.today');
  const conditionLabel = useWeatherConditionLabel();
  const { data: weather, isError } = useWeather();
  if (!weather) {
    return isError ? <Link href={LOCATION_ADDRESS} className={cn(WORD, '-ml-2 flex w-fit items-center')}>{today('setLocation')}</Link> : null;
  }
  return (
    <div className="text-muted-foreground">
      <p>{`${formatTemp(weather.temperature, unit)} ${t('weather.feelsLikeInline', { temp: displayValue(weather.feels_like, unit) })} · ${conditionLabel(weather.condition)} · ${t('weather.rainChance', { chance: weather.precipitation_chance })} · ${unit === 'fahrenheit' ? t('weather.windSpeedMph', { speed: Math.round(weather.wind_speed / 1.609) }) : t('weather.windSpeed', { speed: Math.round(weather.wind_speed) })}`}</p>
      <p>{t(`weatherHints.${hintFor(weather)}`)}</p>
    </div>
  );
}
