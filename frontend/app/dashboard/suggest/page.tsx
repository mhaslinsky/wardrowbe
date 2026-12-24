import { Suspense } from 'react';
import { DayScreen } from '@/components/look/day/day-screen';

export default function SuggestPage() {
  return (
    <Suspense>
      <DayScreen />
    </Suspense>
  );
}
