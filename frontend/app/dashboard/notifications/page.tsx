'use client';

import { useState } from 'react';
import { toast } from 'sonner';
import { Loader2 } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { AddChannelDialog, ChannelFormData } from '@/components/notifications/add-channel-dialog';
import { AddScheduleDialog, type ScheduleFormData } from '@/components/notifications/add-schedule-dialog';
import { ChannelCard } from '@/components/notifications/channel-card';
import { ScheduleRow } from '@/components/notifications/schedule-row';
import { SettingsPart } from '@/components/settings/rows';
import { SettingsScreen } from '@/components/settings/settings-screen';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import {
  useNotificationSettings,
  useCreateNotificationSetting,
  useUpdateNotificationSetting,
  useDeleteNotificationSetting,
  useTestNotificationSetting,
  useSchedules,
  useCreateSchedule,
  useUpdateSchedule,
  useDeleteSchedule,
} from '@/lib/hooks/use-notifications';
import { useUserProfile } from '@/lib/hooks/use-user';

/** What stands in a part that has no rows to show. */
function PartState({ loading, failed, empty }: { loading: boolean; failed: boolean; empty: string }) {
  const common = useTranslations('common');
  if (loading) return <p role="status" className="py-3 text-sm text-muted-foreground">{common('loading')}</p>;
  if (failed) return <p role="alert" className="py-3 text-sm text-destructive">{common('somethingWentWrong')}</p>;
  return <p className="py-3 text-sm text-muted-foreground">{empty}</p>;
}

export default function NotificationsPage() {
  const t = useTranslations('notifications');
  const tc = useTranslations('common');
  const { data: settings, isPending: loadingSettings, isError: settingsFailed } = useNotificationSettings();
  const { data: schedules, isPending: loadingSchedules, isError: schedulesFailed } = useSchedules();
  const { data: userProfile } = useUserProfile();

  const createSetting = useCreateNotificationSetting();
  const updateSetting = useUpdateNotificationSetting();
  const deleteSetting = useDeleteNotificationSetting();
  const testSetting = useTestNotificationSetting();

  const createSchedule = useCreateSchedule();
  const updateSchedule = useUpdateSchedule();
  const deleteSchedule = useDeleteSchedule();

  const [testingId, setTestingId] = useState<string | null>(null);
  const [deleteConfirm, setDeleteConfirm] = useState<{ type: 'channel' | 'schedule'; id: string } | null>(null);

  const handleCreateChannel = async (data: ChannelFormData): Promise<void> => {
    try {
      await createSetting.mutateAsync(data);
      toast.success(t('channels.channelAdded'));
    } catch (error: unknown) {
      const message = error instanceof Error ? error.message : t('channels.addFailed');
      toast.error(message);
      throw error; // Re-throw so dialog knows it failed
    }
  };

  const handleCreateSchedule = async (data: ScheduleFormData): Promise<void> => {
    try {
      await createSchedule.mutateAsync(data);
      toast.success(t('schedule.scheduleAdded'));
    } catch (error: unknown) {
      const message = error instanceof Error ? error.message : t('schedule.addFailed');
      toast.error(message);
      throw error; // Re-throw so dialog knows it failed
    }
  };

  const handleTest = async (id: string) => {
    setTestingId(id);
    try {
      const result = await testSetting.mutateAsync(id);
      toast.success(result.message || t('channels.testSent'));
    } catch (error: unknown) {
      const message = error instanceof Error ? error.message : t('channels.testFailed');
      toast.error(message);
    } finally {
      setTestingId(null);
    }
  };

  const handleToggleChannel = async (id: string, enabled: boolean) => {
    try {
      await updateSetting.mutateAsync({ id, data: { enabled } });
      toast.success(enabled ? t('channels.channelEnabled') : t('channels.channelDisabled'));
    } catch (error: unknown) {
      const message = error instanceof Error ? error.message : t('updateFailed');
      toast.error(message);
    }
  };

  const handleToggleSchedule = async (id: string, enabled: boolean) => {
    try {
      await updateSchedule.mutateAsync({ id, data: { enabled } });
      toast.success(enabled ? t('schedule.scheduleEnabled') : t('schedule.scheduleDisabled'));
    } catch (error: unknown) {
      const message = error instanceof Error ? error.message : t('updateFailed');
      toast.error(message);
    }
  };

  const handleToggleNotify = async (id: string, notify: boolean) => {
    try {
      await updateSchedule.mutateAsync({ id, data: { notify } });
    } catch (error: unknown) {
      toast.error(error instanceof Error ? error.message : t('updateFailed'));
    }
  };

  const handleToggleDayBefore = async (id: string, notify_day_before: boolean) => {
    try {
      await updateSchedule.mutateAsync({ id, data: { notify_day_before } });
      toast.success(notify_day_before ? t('schedule.willNotifyDayBefore') : t('schedule.willNotifySameDay'));
    } catch (error: unknown) {
      const message = error instanceof Error ? error.message : t('updateFailed');
      toast.error(message);
    }
  };

  const handleDeleteConfirmed = async () => {
    if (!deleteConfirm) return;

    try {
      if (deleteConfirm.type === 'channel') {
        await deleteSetting.mutateAsync(deleteConfirm.id);
        toast.success(t('channels.channelDeleted'));
      } else {
        await deleteSchedule.mutateAsync(deleteConfirm.id);
        toast.success(t('schedule.scheduleDeleted'));
      }
    } catch (error: unknown) {
      const message = error instanceof Error ? error.message : t('deleteFailed');
      toast.error(message);
    } finally {
      setDeleteConfirm(null);
    }
  };

  // Monday first; schedules of one day keep the server's order.
  const week = [...(schedules ?? [])].sort((first, second) => first.day_of_week - second.day_of_week);

  return (
    <SettingsScreen place="notifications">
      <SettingsPart title={t('channels.title')}>
        {settings?.map((setting) => (
          <ChannelCard
            key={setting.id}
            setting={setting}
            testing={testingId === setting.id}
            onTest={() => handleTest(setting.id)}
            onToggle={(enabled) => handleToggleChannel(setting.id, enabled)}
            onDelete={() => setDeleteConfirm({ type: 'channel', id: setting.id })}
          />
        ))}
        {!settings?.length && <PartState loading={loadingSettings} failed={!!settingsFailed} empty={t('channels.noChannels')} />}
        <AddChannelDialog onAdd={handleCreateChannel} isLoading={createSetting.isPending} userEmail={userProfile?.email} />
      </SettingsPart>

      <SettingsPart title={t('schedule.title')}>
        {week.length > 0 ? (
          <ul>
            {week.map((schedule) => (
              <ScheduleRow
                key={schedule.id}
                schedule={schedule}
                onToggle={(enabled) => handleToggleSchedule(schedule.id, enabled)}
                onToggleNotify={(notify) => handleToggleNotify(schedule.id, notify)}
                onToggleDayBefore={(dayBefore) => handleToggleDayBefore(schedule.id, dayBefore)}
                onDelete={() => setDeleteConfirm({ type: 'schedule', id: schedule.id })}
              />
            ))}
          </ul>
        ) : <PartState loading={loadingSchedules} failed={!!schedulesFailed} empty={t('schedule.noSchedules')} />}
        <AddScheduleDialog onAdd={handleCreateSchedule} isLoading={createSchedule.isPending} />
      </SettingsPart>

      <AlertDialog open={!!deleteConfirm} onOpenChange={(open) => !open && setDeleteConfirm(null)}>
        <AlertDialogContent className="sm:rounded-none">
          <AlertDialogHeader>
            <AlertDialogTitle className="text-title font-normal uppercase">
              {deleteConfirm?.type === 'channel' ? t('channels.deleteConfirm.title') : t('schedule.deleteConfirm.title')}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {deleteConfirm?.type === 'channel'
                ? t('channels.deleteConfirm.description')
                : t('schedule.deleteConfirm.description')}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel className="h-11">{tc('cancel')}</AlertDialogCancel>
            <AlertDialogAction
              onClick={handleDeleteConfirmed}
              className="h-11 bg-destructive text-destructive-foreground hover:bg-destructive/90"
            >
              {deleteSetting.isPending || deleteSchedule.isPending ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin mr-2" />
                  {tc('deleting')}
                </>
              ) : (
                tc('delete')
              )}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </SettingsScreen>
  );
}
