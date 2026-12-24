'use client';

import { Trash2 } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { SWITCH } from '@/components/settings/rows';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import type { Schedule } from '@/lib/hooks/use-notifications';
import { useOccasionLabel } from '@/lib/hooks/use-translated-constants';

export const DAYS = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'] as const;

/** The day a notification comes, for an outfit on this day. */
export const notifyDay = (day: number, dayBefore: boolean) => DAYS[(day + (dayBefore ? 6 : 0)) % 7];

export function ScheduleRow({ schedule, onToggle, onToggleDayBefore, onToggleNotify, onDelete }: {
  schedule: Schedule;
  onToggle: (enabled: boolean) => void;
  onToggleDayBefore: (dayBefore: boolean) => void;
  onToggleNotify: (notify: boolean) => void;
  onDelete: () => void;
}) {
  const t = useTranslations('notifications');
  const common = useTranslations('common');
  const occasionLabel = useOccasionLabel();
  const day = t(`days.${DAYS[schedule.day_of_week]}`);
  const summary = t('schedule.summary', { time: schedule.notification_time, occasion: occasionLabel(schedule.occasion) });
  const options = [
    { id: `notify-${schedule.id}`, label: t('schedule.sendNotification'), checked: schedule.notify, onChange: onToggleNotify },
    {
      id: `daybefore-${schedule.id}`,
      label: t('schedule.notifyDayBefore'),
      checked: schedule.notify_day_before,
      onChange: onToggleDayBefore,
      note: schedule.notify_day_before && t('schedule.notifyDayEvening', { day: t(`days.${notifyDay(schedule.day_of_week, true)}`) }),
    },
  ];

  return (
    <li aria-label={`${day}, ${summary}`} className="border-b py-1">
      <div className="flex min-h-14 items-center gap-2">
        <div className="min-w-0 flex-1">
          <p className="break-words text-text font-semibold">{day}</p>
          <p className="break-words text-sm text-muted-foreground">{summary}</p>
        </div>
        <button type="button" aria-label={`${common('delete')}: ${day}, ${summary}`} className="flex h-11 w-11 shrink-0 items-center justify-center text-destructive" onClick={onDelete}>
          <Trash2 aria-hidden="true" className="h-4 w-4" />
        </button>
        <Switch className={SWITCH} aria-label={`${day}, ${summary}`} checked={schedule.enabled} onCheckedChange={onToggle} />
      </div>
      <div className="sm:grid sm:grid-cols-2 sm:gap-x-8">
        {options.map(({ id, label, note, checked, onChange }) => (
          <div key={id} className="flex min-h-11 items-center justify-between gap-4">
            <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 text-sm">
              <Label htmlFor={id} className="break-words font-normal">{label}</Label>
              {note && <span className="text-muted-foreground">{note}</span>}
            </div>
            <Switch id={id} className={SWITCH} checked={checked} onCheckedChange={onChange} />
          </div>
        ))}
      </div>
    </li>
  );
}
