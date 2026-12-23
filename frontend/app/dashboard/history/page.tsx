'use client';

import { Suspense } from 'react';
import { useSearchParams } from 'next/navigation';
import { HistoryList } from '@/components/look/month/history-list';
import { MonthView } from '@/components/look/month/month-view';

function History() {
  return useSearchParams().get('view') === 'list' ? <HistoryList /> : <MonthView />;
}

export default function HistoryPage() {
  return (
    <Suspense>
      <History />
    </Suspense>
  );
}
