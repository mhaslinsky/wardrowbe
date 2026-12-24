'use client';

import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { AddForm, AddTrigger } from '@/components/notifications/dialog-parts';
import { DAYS, notifyDay } from '@/components/notifications/schedule-row';
import { ChoiceRow } from '@/components/settings/choice-row';
import { FIELD, SettingsRow, SWITCH } from '@/components/settings/rows';
import { Dialog } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import type { Schedule } from '@/lib/hooks/use-notifications';
import { useOccasions } from '@/lib/hooks/use-translated-constants';
import { cn } from '@/lib/utils';

export type ScheduleFormData = Omit<Schedule, 'id' | 'user_id' | 'created_at' | 'updated_at'>;

const FRESH = { notification_time: '07:00', occasion: 'casual', notify_day_before: false, notify: true };

export function AddScheduleDialog({ onAdd, isLoading }: {
  onAdd: (data: ScheduleFormData) => Promise<void>;
  isLoading: boolean;
}) {
  const t = useTranslations('notifications');
  const occasions = useOccasions();
  const [open, setOpen] = useState(false);
  // The day stays, so that adding one schedule after another starts from it.
  const [day, setDay] = useState(0);
  const [form, setForm] = useState(FRESH);
  const change = (patch: Partial<typeof FRESH>) => setForm((current) => ({ ...current, ...patch }));

  const closeAndReset = () => {
    setOpen(false);
    setForm(FRESH);
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    try {
      await onAdd({ day_of_week: day, enabled: true, ...form });
      closeAndReset();
    } catch {
      // The page has told the person; the form stays open to try again.
    }
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <AddTrigger label={t('schedule.addSchedule')} />
      <AddForm title={t('schedule.addSchedule')} submit={t('schedule.addSchedule')} busy={isLoading} onSubmit={handleSubmit} onCancel={closeAndReset}>
        <ChoiceRow
          label={t('schedule.dayLabel')}
          value={String(day)}
          options={DAYS.map((name, index) => ({ value: String(index), label: t(`days.${name}`) }))}
          onChange={(value) => setDay(Number(value))}
        />
        <SettingsRow label={t('schedule.timeLabel')} htmlFor="time">
          <Input id="time" type="time" className={cn(FIELD, 'w-auto')} value={form.notification_time} onChange={(event) => change({ notification_time: event.target.value })} />
        </SettingsRow>
        <ChoiceRow label={t('schedule.occasionLabel')} value={form.occasion} options={occasions} onChange={(occasion) => change({ occasion })} />
        <div className="flex min-h-14 items-center justify-between gap-4 border-b py-2">
          <div className="min-w-0">
            <Label htmlFor="notify-day-before" className="text-text font-normal">{t('schedule.notifyDayBefore')}</Label>
            <p id="day-before-hint" className="text-sm text-muted-foreground">{t('schedule.notifyDayBeforeDesc')}</p>
          </div>
          <Switch id="notify-day-before" aria-describedby="day-before-hint" className={SWITCH} checked={form.notify_day_before} onCheckedChange={(checked) => change({ notify_day_before: checked })} />
        </div>
        <SettingsRow label={t('schedule.sendNotification')} htmlFor="schedule-notify">
          <Switch id="schedule-notify" className={SWITCH} checked={form.notify} onCheckedChange={(notify) => change({ notify })} />
        </SettingsRow>
        {form.notify_day_before && form.notify && (
          <p role="status" className="pt-3 text-sm text-muted-foreground">
            {t('schedule.notifyDayBeforeInfo', { notifyDay: t(`days.${notifyDay(day, true)}`), time: form.notification_time, outfitDay: t(`days.${DAYS[day]}`) })}
          </p>
        )}
      </AddForm>
    </Dialog>
  );
}
