'use client';

import Image from 'next/image';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { AcceptanceTrendChart } from '@/components/acceptance-trend-chart';
import { GridProblem, TILE_GAP } from '@/components/look/list-grid';
import { BarRow, NumberGrid } from '@/components/look/numbers';
import { clothesClass, CUT_OUT, PiecePlate, Tile } from '@/components/look/tile';
import { SettingsPart } from '@/components/settings/rows';
import { SettingsScreen } from '@/components/settings/settings-screen';
import { useAnalytics, type AnalyticsData, type WearStats } from '@/lib/hooks/use-analytics';
import { useAnalyticsInsightLines, useAnalyticsInsightText } from '@/lib/hooks/use-insight-text';
import { useColorLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { CLEAR_OUT, MORE } from '@/lib/places';
import { cn } from '@/lib/utils';

const EMPTY = 'pt-3 text-sm text-muted-foreground';
const largest = (rows: { percentage: number }[]) => Math.max(...rows.map((row) => row.percentage), 1);

function PieceTiles({ items }: { items: WearStats[] }) {
  const t = useTranslations('analytics');
  const typeLabel = useTypeLabel();
  return (
    <ul className={cn('-mx-4 grid grid-cols-3 sm:-mx-6 sm:grid-cols-5 lg:mx-0 lg:grid-cols-3', TILE_GAP)}>
      {items.map((item) => {
        const name = item.name || typeLabel(item.type);
        const href = `/dashboard/wardrobe?item=${item.id}`;
        return (
          <Tile
            key={item.id}
            across={3}
            name={name}
            href={href}
            photo={
              // For touch and mouse; keyboards use the name.
              <Link href={href} tabIndex={-1} aria-hidden="true">
                <PiecePlate
                  className="aspect-square"
                  fallback={typeLabel(item.type)}
                  picture={item.thumbnail_url && (
                    <Image src={item.thumbnail_url} alt="" fill className={cn(clothesClass(item.thumbnail_url), CUT_OUT, 'p-2')} sizes="(min-width: 1024px) 11vw, 33vw" />
                  )}
                />
              </Link>
            }
          >
            <p className="break-words text-sm text-muted-foreground">
              {item.name && <>{typeLabel(item.type)} · </>}{t('wearCount', { count: item.wear_count })}
            </p>
          </Tile>
        );
      })}
    </ul>
  );
}

function Numbers({ data }: { data: AnalyticsData }) {
  const t = useTranslations('analytics');
  const typeLabel = useTypeLabel();
  const colorLabel = useColorLabel();
  const insights = useAnalyticsInsightLines(data);
  const insightText = useAnalyticsInsightText();
  const neverWorn = data.insight_items?.find(({ key }) => key === 'insightNeverWorn');
  const neverWornLine = neverWorn && insightText(neverWorn);
  const { wardrobe, color_distribution: colors, type_distribution: types, acceptance_trend: trend } = data;
  const { acceptance_rate: acceptance, average_rating: rating } = wardrobe;
  const colorMax = largest(colors);
  const typeMax = largest(types);

  return (
    <>
      <NumberGrid
        numbers={[
          { label: t('stats.totalItems.title'), value: wardrobe.total_items, note: t('stats.totalItems.description', { count: wardrobe.items_by_status.ready }) },
          { label: t('stats.outfitsGenerated.title'), value: wardrobe.total_outfits, note: t('stats.outfitsGenerated.description', { count: wardrobe.outfits_this_week }) },
          {
            label: t('stats.acceptanceRate.title'),
            value: acceptance != null ? t('percent', { value: acceptance }) : '-',
            note: acceptance != null ? t('stats.acceptanceRate.description') : t('stats.totalWears.noData'),
            up: acceptance != null && acceptance > 50,
          },
          { label: t('stats.totalWears.title'), value: wardrobe.total_wears, note: rating != null ? t('stats.avgRating', { rating }) : t('stats.totalWears.description') },
        ]}
      />

      <div className="grid grid-cols-1 gap-8 empty:hidden lg:grid-cols-2 lg:gap-12">
        {insights.length > 0 && (
          <SettingsPart title={t('insights.title')}>
            <ul>
              {insights.map((insight, index) => (
                <li key={index} className="border-b py-3 text-text">
                  {insight === neverWornLine ? <Link href={CLEAR_OUT} className="flex min-h-11 items-center underline underline-offset-4">{insight}</Link> : insight}
                </li>
              ))}
            </ul>
          </SettingsPart>
        )}
        {trend.some((week) => week.total > 0) && (
          <SettingsPart title={t('insights.acceptanceTrend.title')} hint={t('insights.acceptanceTrend.description')}>
            <AcceptanceTrendChart data={trend} />
          </SettingsPart>
        )}
      </div>

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-3 lg:gap-12">
        <SettingsPart title={t('insights.colorDistribution.title')}>
          {colors.length === 0 ? <p className={EMPTY}>{t('insights.colorDistribution.noData')}</p> : (
            <ul className="pt-2">
              {colors.slice(0, 8).map(({ color, percentage }) => (
                <BarRow key={color} label={colorLabel(color)} color={color} value={t('percent', { value: percentage.toFixed(1) })} share={percentage / colorMax} />
              ))}
            </ul>
          )}
        </SettingsPart>
        <div className="min-w-0 lg:col-span-2">
          <SettingsPart title={t('insights.itemTypes.title')}>
            {types.length === 0 ? <p className={EMPTY}>{t('insights.itemTypes.noData')}</p> : (
              <ul className={cn('pt-2', types.length > 8 && 'gap-12 lg:columns-2')}>
                {types.map(({ type, count, percentage }) => (
                  <BarRow key={type} label={typeLabel(type)} value={String(count)} share={percentage / typeMax} />
                ))}
              </ul>
            )}
          </SettingsPart>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-3 lg:gap-12">
        {([['mostWorn', data.most_worn], ['leastWorn', data.least_worn], ['neverWorn', data.never_worn]] as const).map(([list, items]) => (
          <SettingsPart key={list} title={t(`insights.${list}.title`)}>
            {items.length === 0 ? <p className={EMPTY}>{t(`insights.${list}.noData`)}</p> : <PieceTiles items={items} />}
          </SettingsPart>
        ))}
      </div>
    </>
  );
}

export default function AnalyticsPage() {
  const t = useTranslations('analytics');
  const common = useTranslations('common');
  const { data, isLoading, isError } = useAnalytics(60);

  let content = <p role="status">{common('loading')}</p>;
  if (!isLoading) content = isError || !data ? <GridProblem message={t('loadError')} /> : <Numbers data={data} />;
  return <SettingsScreen place="analytics" back={MORE} wide>{content}</SettingsScreen>;
}
