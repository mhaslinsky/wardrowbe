'use client';

import { Suspense, useEffect } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { OutfitsScreen } from '@/components/look/outfits/outfits-screen';
import { GridLoading } from '@/components/look/list-grid';

function OutfitsPageContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  // The calendar lives in History now; its old address leads there.
  const oldCalendar = searchParams.get('view') === 'calendar';
  const oldMonth = searchParams.get('month');

  useEffect(() => {
    if (oldCalendar) router.replace(`/dashboard/history${oldMonth ? `?month=${encodeURIComponent(oldMonth)}` : ''}`);
  }, [oldCalendar, oldMonth, router]);

  return oldCalendar ? null : <OutfitsScreen />;
}

export default function OutfitsPage() {
  return (
    <Suspense fallback={<GridLoading across={2} />}>
      <OutfitsPageContent />
    </Suspense>
  );
}
