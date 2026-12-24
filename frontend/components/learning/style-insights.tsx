'use client';

import { Loader2, RefreshCw, X } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { SettingsPart, WORD_BUTTON } from '@/components/settings/rows';
import { useInsightCategoryLabel, useLearningInsightText } from '@/lib/hooks/use-insight-text';
import { useAcknowledgeInsight, useGenerateInsights, type StyleInsight } from '@/lib/hooks/use-learning';
import { cn } from '@/lib/utils';

const TONES: Record<string, string> = {
  positive: 'text-success',
  negative: 'text-danger',
  suggestion: 'text-information',
};

export function StyleInsights({ insights }: { insights: StyleInsight[] }) {
  const t = useTranslations('learning');
  const insightText = useLearningInsightText();
  const categoryLabel = useInsightCategoryLabel();
  const generate = useGenerateInsights();
  const acknowledge = useAcknowledgeInsight();
  const Icon = generate.isPending ? Loader2 : RefreshCw;

  return (
    <SettingsPart title={t('styleInsights.title')}>
      <ul className="lg:grid lg:grid-cols-2 lg:gap-x-12">
        {insights.map((insight) => {
          // Insights stored before message keys existed have none; their English text shows.
          const message = insight.message_key
            ? insightText({ key: insight.message_key, params: insight.message_params ?? {} })
            : null;
          const title = message?.title ?? insight.title;
          return (
            <li key={insight.id} className="flex items-start gap-2 border-b">
              <div className="min-w-0 flex-1 space-y-1 py-3">
                <h3 className="break-words font-sans text-text font-semibold">{title}</h3>
                <p className="break-words text-sm text-muted-foreground">{message?.description ?? insight.description}</p>
                <p className="flex flex-wrap gap-x-3 text-label uppercase text-muted-foreground">
                  <span className={TONES[insight.insight_type]}>{categoryLabel(insight.category)}</span>
                  <span>{t('confidence', { percent: Math.round(insight.confidence * 100) })}</span>
                </p>
              </div>
              <button
                type="button"
                className="-mr-3 flex h-11 w-11 shrink-0 items-center justify-center text-muted-foreground"
                title={t('dismiss')}
                aria-label={`${t('dismiss')}: ${title}`}
                onClick={() => acknowledge.mutate(insight.id)}
              >
                <X aria-hidden="true" className="h-4 w-4" />
              </button>
            </li>
          );
        })}
      </ul>
      <button type="button" className={cn(WORD_BUTTON, 'mt-1')} disabled={generate.isPending} onClick={() => generate.mutate()}>
        <Icon aria-hidden="true" className={cn('h-4 w-4', generate.isPending && 'animate-spin')} />
        {t('styleInsights.generate')}
      </button>
    </SettingsPart>
  );
}
