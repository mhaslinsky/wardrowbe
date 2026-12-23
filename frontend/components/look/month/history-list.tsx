'use client';

import Link from 'next/link';
import { Calendar } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { ScreenTitle } from '@/components/look/screen-title';
import { OutfitHistoryCard } from '@/components/outfit-history-card';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { useHistory } from '@/lib/hooks/use-history';

export function HistoryList() {
  const t = useTranslations('history');
  const history = useHistory();

  return (
    <div className="space-y-6">
      <ScreenTitle
        titles={[{ label: t('title') }]}
        action={<Link href="/dashboard/history" className="flex min-h-11 min-w-11 items-center justify-center">{t('month.calendar')}</Link>}
      />
      {history.isPending ? (
        <Skeleton className="h-40" />
      ) : history.isError ? (
        <p role="alert" className="text-center text-destructive">{t('loadError')}</p>
      ) : history.data.length === 0 ? (
        <div className="flex flex-col items-center py-16 px-4 text-center">
          <div className="rounded-full bg-muted p-6 mb-4">
            <Calendar className="h-12 w-12 text-muted-foreground" />
          </div>
          <h2 className="text-lg font-semibold mb-2">{t('empty.title')}</h2>
          <p className="text-muted-foreground mb-6">{t('empty.description')}</p>
          <Button variant="outline" asChild>
            <a href="/dashboard/suggest">{t('empty.getFirstSuggestion')}</a>
          </Button>
        </div>
      ) : (
        <ol className="space-y-4">
          {history.data.map(({ outfit, wear }) => (
            <li key={wear.id}><OutfitHistoryCard outfit={outfit} wear={wear} /></li>
          ))}
        </ol>
      )}
    </div>
  );
}
