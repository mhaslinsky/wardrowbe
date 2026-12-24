'use client';

import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { AddForm, AddTrigger } from '@/components/notifications/dialog-parts';
import { ChoiceRow } from '@/components/settings/choice-row';
import { SettingsRow, WIDE_FIELD } from '@/components/settings/rows';
import { Dialog } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { ManualNotificationChannel, useNtfyDefaults } from '@/lib/hooks/use-notifications';
import { isDeliverableEmail } from '@/lib/utils';

// Kept out of the catalogs because an ntfy topic is part of a URL and reads the same in every locale.
const EXAMPLE_NTFY_TOPIC = 'my-wardrobe-notifications';

const HINT = 'pb-2 text-sm text-muted-foreground';

const normalizeServer = (url: string) => url.trim().replace(/\/+$/, '');

export interface ChannelFormData {
  channel: ManualNotificationChannel;
  enabled: boolean;
  priority: number;
  config: Record<string, string>;
}

export function AddChannelDialog({
  onAdd,
  isLoading,
  onSuccess,
  userEmail,
}: {
  onAdd: (data: ChannelFormData) => Promise<void>;
  isLoading: boolean;
  onSuccess?: () => void;
  userEmail?: string;
}) {
  const t = useTranslations('notifications');
  const [open, setOpen] = useState(false);
  const [channel, setChannel] = useState<ManualNotificationChannel>('ntfy');
  const [config, setConfig] = useState<Record<string, string>>({});
  const { data: ntfyDefaults } = useNtfyDefaults(open);

  // Reset config when channel changes, pre-fill defaults per channel type
  useEffect(() => {
    if (channel === 'ntfy' && ntfyDefaults) {
      setConfig((prev) => (prev.server ? prev : { ...prev, server: ntfyDefaults.server }));
    } else if (channel === 'email') {
      setConfig(isDeliverableEmail(userEmail) ? { address: userEmail } : {});
    } else {
      setConfig({});
    }
  }, [channel, ntfyDefaults, userEmail]);

  const usesServerToken =
    !!ntfyDefaults?.has_token &&
    !config.token &&
    normalizeServer(config.server ?? '') === normalizeServer(ntfyDefaults.server);

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();

    // Frontend validation
    if (channel === 'ntfy' && !config.topic?.trim()) {
      toast.error(t('channels.validation.topicRequired'));
      return;
    }
    if (channel === 'mattermost' && !config.webhook_url?.trim()) {
      toast.error(t('channels.validation.webhookRequired'));
      return;
    }
    if (channel === 'email' && !config.address?.trim()) {
      toast.error(t('channels.validation.emailRequired'));
      return;
    }

    try {
      await onAdd({
        channel,
        enabled: true,
        priority: 1,
        config,
      });
      // Close and reset on success
      setOpen(false);
      setConfig({});
      setChannel('ntfy');
      onSuccess?.();
    } catch {
      // Error handled by parent via toast
    }
  };

  const closeAndReset = () => {
    setOpen(false);
    setConfig({});
    setChannel('ntfy');
  };

  const field = (name: string) => ({
    className: WIDE_FIELD,
    value: config[name] || '',
    onChange: (event: React.ChangeEvent<HTMLInputElement>) => setConfig({ ...config, [name]: event.target.value }),
  });
  const types = (['ntfy', 'mattermost', 'email'] as const).map((value) => ({ value, label: t(`channels.types.${value}`) }));

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <AddTrigger label={t('channels.addChannel')} />
      <AddForm title={t('channels.dialog.title')} submit={t('channels.addChannel')} busy={isLoading} onSubmit={handleSubmit} onCancel={closeAndReset}>
        <ChoiceRow
          wide
          label={t('channels.channelType')}
          value={channel}
          options={types}
          onChange={(value) => {
            setChannel(value as ManualNotificationChannel);
            setConfig({});
          }}
        />

        {channel === 'ntfy' && (
          <>
            <SettingsRow wide label={t('channels.fields.serverUrl')} htmlFor="server">
              <Input id="server" data-posthog-secret {...field('server')} value={config.server || 'https://ntfy.sh'} placeholder="https://ntfy.sh" />
            </SettingsRow>
            <SettingsRow wide label={t('channels.fields.topic')} htmlFor="topic">
              <Input id="topic" data-posthog-secret {...field('topic')} placeholder={EXAMPLE_NTFY_TOPIC} aria-describedby="topic-hint" required />
              <p id="topic-hint" className={HINT}>{t('channels.helpers.topicSubscribe')}</p>
            </SettingsRow>
            <SettingsRow wide label={t('channels.fields.accessToken')} htmlFor="token">
              <Input id="token" type="password" data-posthog-secret {...field('token')} placeholder={t('channels.placeholders.accessToken')} aria-describedby="token-hint" />
              <p id="token-hint" className={HINT}>
                {usesServerToken ? t('channels.helpers.accessTokenServerDefault') : t('channels.helpers.accessTokenOptional')}
              </p>
            </SettingsRow>
          </>
        )}

        {channel === 'mattermost' && (
          <SettingsRow wide label={t('channels.fields.webhookUrl')} htmlFor="webhook">
            <Input id="webhook" data-posthog-secret {...field('webhook_url')} placeholder="https://mattermost.example.com/hooks/xxx" aria-describedby="webhook-hint" required />
            <p id="webhook-hint" className={HINT}>{t('channels.helpers.mattermostWebhook')}</p>
          </SettingsRow>
        )}

        {channel === 'email' && (
          <SettingsRow wide label={t('channels.fields.emailAddress')} htmlFor="email">
            <Input id="email" type="email" {...field('address')} placeholder={t('channels.placeholders.emailAddress')} required />
          </SettingsRow>
        )}
      </AddForm>
    </Dialog>
  );
}
