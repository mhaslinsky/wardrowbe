'use client';

import Link from 'next/link';
import { RefreshCw } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { BestPairs } from '@/components/learning/best-pairs';
import { OccasionPatterns, WeatherPreferences } from '@/components/learning/patterns';
import { StyleInsights } from '@/components/learning/style-insights';
import { SuggestedUpdates } from '@/components/learning/suggested-updates';
import { GridProblem } from '@/components/look/list-grid';
import { BarRow, NumberGrid } from '@/components/look/numbers';
import { SettingsPart, WORD_BUTTON } from '@/components/settings/rows';
import { SettingsScreen } from '@/components/settings/settings-screen';
import { RATING_MAX } from '@/lib/generated/scales';
import { useLearning, useRecomputeLearning, type LearningInsightsData, type LearningProfile } from '@/lib/hooks/use-learning';
import { useColorLabel, useStyleLabel } from '@/lib/hooks/use-translated-constants';
import { useUserTimezone } from '@/lib/hooks/use-user';
import { MORE } from '@/lib/places';
import { cn, formatDate } from '@/lib/utils';

const DATE_TIME_OPTIONS: Intl.DateTimeFormatOptions = {
  year: 'numeric',
  month: 'numeric',
  day: 'numeric',
  hour: 'numeric',
  minute: 'numeric',
  second: 'numeric',
};

const INTERPRETATION_KEYS: Record<string, string> = {
  stronglyLiked: 'interpretationStronglyLiked',
  liked: 'interpretationLiked',
  neutral: 'interpretationNeutral',
  disliked: 'interpretationDisliked',
  stronglyDisliked: 'interpretationStronglyDisliked',
};

const EMPTY = 'pt-3 text-sm text-muted-foreground';
const SIDE_BY_SIDE = 'grid grid-cols-1 gap-8 empty:hidden lg:grid-cols-2 lg:gap-12';

function RecomputeButton({ idle, busy }: { idle: string; busy: string }) {
  const recompute = useRecomputeLearning();
  return (
    <button type="button" className={cn(WORD_BUTTON, 'shrink-0')} disabled={recompute.isPending} onClick={() => recompute.mutate()}>
      <RefreshCw aria-hidden="true" className={cn('h-4 w-4', recompute.isPending && 'animate-spin')} />
      {recompute.isPending ? busy : idle}
    </button>
  );
}

function NoLearningData() {
  const t = useTranslations('learning');
  return (
    <SettingsPart title={t('noData.title')}>
      <p className="border-b py-3 text-text">{t('noData.description')}</p>
      <div className="border-b py-1">
        <Link href="/dashboard/suggest" className={cn(WORD_BUTTON, 'w-fit')}>{t('noData.getOutfitSuggestions')}</Link>
      </div>
      <div className="border-b py-1">
        <RecomputeButton idle={t('noData.computeNow')} busy={t('noData.computing')} />
        <p className="pb-2 text-sm text-muted-foreground">{t('noData.alreadyGaveFeedback')}</p>
      </div>
    </SettingsPart>
  );
}

function LearnedScores({ profile }: { profile: LearningProfile }) {
  const t = useTranslations('learning');
  const colorLabel = useColorLabel();
  const styleLabel = useStyleLabel();
  return (
    <div className={SIDE_BY_SIDE}>
      <SettingsPart title={t('colorPreferences.title')}>
        {profile.color_preferences.length === 0 ? <p className={EMPTY}>{t('colorPreferences.noData')}</p> : (
          <ul className="pt-2">
            {profile.color_preferences.slice(0, 8).map(({ color, score, interpretation, interpretation_key: key }) => (
              <BarRow
                key={color}
                words
                label={colorLabel(color)}
                color={color}
                value={key && INTERPRETATION_KEYS[key] ? t(INTERPRETATION_KEYS[key]) : interpretation}
                share={Math.abs(score)}
                bad={score < 0}
              />
            ))}
          </ul>
        )}
      </SettingsPart>
      <SettingsPart title={t('stylePreferences.title')}>
        {profile.style_preferences.length === 0 ? <p className={EMPTY}>{t('stylePreferences.noData')}</p> : (
          <ul className="pt-2">
            {profile.style_preferences.map(({ style, score }) => (
              <BarRow
                key={style}
                label={styleLabel(style)}
                value={t('percent', { value: `${score >= 0 ? '+' : ''}${(score * 100).toFixed(0)}` })}
                share={Math.abs(score)}
                bad={score < 0}
              />
            ))}
          </ul>
        )}
      </SettingsPart>
    </div>
  );
}

function Learned({ data }: { data: LearningInsightsData }) {
  const t = useTranslations('learning');
  const locale = useLocale();
  const timezone = useUserTimezone();
  const { profile, best_pairs: pairs, insights, preference_suggestions: updates } = data;
  const { overall_acceptance_rate: acceptance, average_rating: rating, average_style_rating: styleRating } = profile;

  return (
    <>
      <div className="-mt-4 flex items-center justify-between gap-4">
        <p className="min-w-0 text-sm text-muted-foreground">
          {profile.last_computed_at && t('lastUpdated', {
            date: formatDate(profile.last_computed_at, locale, { ...DATE_TIME_OPTIONS, timeZone: timezone }),
          })}
        </p>
        <RecomputeButton idle={t('recompute')} busy={t('recompute')} />
      </div>

      <NumberGrid
        numbers={[
          { label: t('stats.feedbackGiven'), value: profile.feedback_count, note: t('stats.outfitsRated', { count: profile.outfits_rated }) },
          {
            label: t('stats.acceptanceRate'),
            value: acceptance != null ? t('percent', { value: Math.round(acceptance * 100) }) : '-',
            note: acceptance != null ? t('stats.suggestionsAccepted') : t('stats.notEnoughData'),
            up: acceptance != null && acceptance > 0.5,
          },
          {
            label: t('stats.averageRating'),
            value: rating != null ? rating.toFixed(1) : '-',
            note: rating != null ? t('stats.outOfStars', { max: RATING_MAX }) : t('stats.rateMoreOutfits'),
          },
          {
            label: t('stats.styleRating'),
            value: styleRating != null ? styleRating.toFixed(1) : '-',
            note: styleRating != null ? t('stats.styleSatisfaction') : t('stats.rateOutfitStyles'),
          },
        ]}
      />

      {insights.length > 0 && <StyleInsights insights={insights} />}
      <LearnedScores profile={profile} />
      {pairs.length > 0 && <BestPairs pairs={pairs} />}
      <div className={SIDE_BY_SIDE}>
        {profile.occasion_patterns.length > 0 && <OccasionPatterns patterns={profile.occasion_patterns} />}
        {profile.weather_preferences.length > 0 && <WeatherPreferences preferences={profile.weather_preferences} />}
      </div>
      {updates.updated && updates.suggestions && <SuggestedUpdates suggestions={updates.suggestions} />}
    </>
  );
}

export default function LearningPage() {
  const t = useTranslations('learning');
  const common = useTranslations('common');
  const { data, isLoading, isError } = useLearning();

  let content = <p role="status">{common('loading')}</p>;
  if (!isLoading) {
    if (isError || !data) content = <GridProblem message={t('loadError')} />;
    else content = data.profile.has_learning_data ? <Learned data={data} /> : <NoLearningData />;
  }
  return <SettingsScreen place="aiLearning" back={MORE} wide>{content}</SettingsScreen>;
}
