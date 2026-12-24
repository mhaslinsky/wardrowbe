'use client';

import type { ReactNode } from 'react';
import { Loader2, Trash2 } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { SWITCH, WORD_BUTTON } from '@/components/settings/rows';
import { Switch } from '@/components/ui/switch';
import type { NotificationChannel, NotificationSettings } from '@/lib/hooks/use-notifications';
import { cn } from '@/lib/utils';

export function ChannelCard({
  setting,
  onTest,
  onToggle,
  onDelete,
  testing,
}: {
  setting: NotificationSettings;
  onTest: () => void;
  onToggle: (enabled: boolean) => void;
  onDelete: () => void;
  testing: boolean;
}) {
  const t = useTranslations('notifications');
  const common = useTranslations('common');
  const details: Record<NotificationChannel, ReactNode> = {
    ntfy: <span data-posthog-secret>{setting.config.topic}</span>,
    mattermost: t('channels.webhookConfigured'),
    email: setting.config.address,
    expo_push: t('channels.mobileAppRegistered'),
  };
  const name = t(`channels.types.${setting.channel}`);
  return (
    <div role="group" aria-label={name} className="border-b py-1">
      <div className="flex min-h-14 items-center gap-2">
        <div className="min-w-0 flex-1">
          <p className="break-words text-text font-semibold">{name}</p>
          <p className="text-sm text-muted-foreground [overflow-wrap:anywhere]">{details[setting.channel]}</p>
        </div>
        <button type="button" aria-label={`${common('delete')}: ${name}`} className="flex h-11 w-11 shrink-0 items-center justify-center text-destructive" onClick={onDelete}>
          <Trash2 aria-hidden="true" className="h-4 w-4" />
        </button>
        <Switch className={SWITCH} aria-label={name} checked={setting.enabled} onCheckedChange={onToggle} />
      </div>
      {setting.config_error && (
        <div className="text-sm text-destructive">
          <p className="font-semibold">{t('channels.invalidConfig')}</p>
          <p>{t('channels.invalidConfigHint')}</p>
        </div>
      )}
      <div className="flex min-h-11 items-center justify-between gap-4">
        <button type="button" className={cn(WORD_BUTTON, 'min-w-11')} onClick={onTest} disabled={testing || !setting.enabled}>
          {testing && <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" />}
          {t('channels.test')}
        </button>
        <span className="text-sm text-muted-foreground">{t('channels.priority', { level: setting.priority })}</span>
      </div>
    </div>
  );
}
