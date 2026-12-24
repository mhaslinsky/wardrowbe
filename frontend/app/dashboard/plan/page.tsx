import { Suspense } from 'react';
import { PlanScreen } from '@/components/look/plan/plan-screen';

export default function PlanPage() {
  return (
    <Suspense>
      <PlanScreen />
    </Suspense>
  );
}
