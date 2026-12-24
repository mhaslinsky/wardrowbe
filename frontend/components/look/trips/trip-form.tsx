'use client';

import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { FilterWords } from '@/components/look/filter-words';
import { FIELD, SettingsRow, WIDE_FIELD } from '@/components/settings/rows';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import type { TripRequest } from '@/lib/hooks/use-trips';
import { cn } from '@/lib/utils';

const OCCASIONS = ['casual', 'work', 'formal', 'sport', 'date'];
const MS_PER_DAY = 86400000;
const DATE_FIELD = cn(FIELD, 'w-auto min-w-0');

export function TripForm({ busy, planning, error, onEdit, onInvalid, onPlan }: {
  busy: boolean;
  planning: boolean;
  /** What went wrong with the last plan or delete. */
  error: string | null;
  onEdit: () => void;
  onInvalid: () => void;
  onPlan: (request: TripRequest, onPlanned: () => void) => void;
}) {
  const t = useTranslations('trips');
  const constants = useTranslations('constants');
  const [destination, setDestination] = useState('');
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [occasions, setOccasions] = useState(['casual']);

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (busy) return;
    onEdit();
    const duration = (Date.parse(end) - Date.parse(start)) / MS_PER_DAY;
    if (!destination.trim() || !Number.isInteger(duration) || duration < 0 || duration >= 14 || !occasions.length) {
      onInvalid();
      return;
    }
    onPlan({ destination: destination.trim(), start_date: start, end_date: end, occasions }, () => {
      setDestination('');
      setStart('');
      setEnd('');
      setOccasions(['casual']);
    });
  };

  return (
    <form onSubmit={submit}>
      <fieldset disabled={busy} className="min-w-0 border-t" onChange={onEdit}>
        <SettingsRow wide label={t('destination')} htmlFor="destination">
          <Input id="destination" className={WIDE_FIELD} required maxLength={200} value={destination} onChange={(event) => setDestination(event.target.value)} />
        </SettingsRow>
        <SettingsRow label={t('departure')} htmlFor="departure">
          <Input id="departure" className={DATE_FIELD} type="date" required value={start} onChange={(event) => setStart(event.target.value)} />
        </SettingsRow>
        <SettingsRow label={t('return')} htmlFor="return">
          <Input id="return" className={DATE_FIELD} type="date" min={start} required value={end} onChange={(event) => setEnd(event.target.value)} />
        </SettingsRow>
        <div className="border-b pb-1">
          <div className="-mx-4">
            <FilterWords
              label={t('occasion')}
              choices={OCCASIONS.map((occasion) => ({
                key: occasion,
                name: constants(`occasions.${occasion}`),
                on: occasions.includes(occasion),
                pick: () => {
                  onEdit();
                  // The server repeats them in this order, so it stays the list's.
                  setOccasions(OCCASIONS.filter((one) => (one === occasion) !== occasions.includes(one)));
                },
              }))}
            />
          </div>
        </div>
        <p className="py-3 text-sm text-muted-foreground">{t('limit')}</p>
        <Button className="h-11 w-full" disabled={busy}>{t(planning ? 'planning' : 'plan')}</Button>
      </fieldset>
      {error && <p role="alert" className="pt-3 text-sm text-destructive">{t(error)}</p>}
    </form>
  );
}
