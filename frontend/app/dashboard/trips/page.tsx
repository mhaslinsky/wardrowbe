'use client';

import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { PlaceScreen } from '@/components/look/place-screen';
import { TripForm } from '@/components/look/trips/trip-form';
import { TripSection } from '@/components/look/trips/trip-section';
import { ApiError } from '@/lib/api';
import { useTrips } from '@/lib/hooks/use-trips';

function errorKey(error: unknown): string {
  if (!(error instanceof ApiError)) return 'failed';
  if (error.status === 409) return 'overlap';
  if (error.status === 422) return 'validation';
  if (error.status === 429) return 'rateLimit';
  if (error.status === 503) {
    if (error.message === 'Trip weather unavailable') return 'weatherUnavailable';
    if (error.message === 'AI planning is disabled') return 'aiDisabled';
    return 'unavailable';
  }
  return 'failed';
}

export default function TripsPage() {
  const t = useTranslations('trips');
  const { trips, plan, remove } = useTrips();
  const [validationError, setValidationError] = useState(false);
  const busy = plan.isPending || remove.isPending;
  const requestError = plan.error || remove.error;
  const resetErrors = () => {
    plan.reset();
    remove.reset();
    setValidationError(false);
  };
  const error = validationError
    ? 'validation'
    : requestError && (remove.error && !plan.error ? 'deleteFailed' : errorKey(requestError));

  return (
    <PlaceScreen
      place="trips"
      title={t('title')}
      form={
        <TripForm
          busy={busy}
          planning={plan.isPending}
          error={error}
          onEdit={resetErrors}
          onInvalid={() => setValidationError(true)}
          onPlan={(request, onPlanned) => plan.mutate(request, { onSuccess: onPlanned })}
        />
      }
    >
      {trips.isLoading && <p role="status">{t('loading')}</p>}
      {trips.isError && <p role="alert" className="text-destructive">{t('loadFailed')}</p>}
      {trips.data?.length === 0 && <p className="text-muted-foreground">{t('empty')}</p>}
      {trips.data?.map((trip) => (
        <TripSection
          key={trip.id}
          trip={trip}
          busy={busy}
          onDelete={() => {
            if (busy || !confirm(t('deleteConfirm'))) return;
            resetErrors();
            remove.mutate(trip.id);
          }}
        />
      ))}
    </PlaceScreen>
  );
}
