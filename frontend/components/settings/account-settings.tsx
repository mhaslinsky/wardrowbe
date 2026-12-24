'use client';

import { useTranslations } from 'next-intl';
import type { UserProfile } from '@/lib/hooks/use-user';

export function AccountSettings({ profile }: { profile?: UserProfile }) {
  const t = useTranslations('settings');

  return (
    <dl className="border-t text-text">
      {([['name', profile?.display_name], ['email', profile?.email]] as const).map(([field, value]) => (
        <div key={field} className="flex min-h-14 items-center justify-between gap-4 border-b py-1">
          <dt>{t(`account.${field}`)}</dt>
          <dd className="min-w-0 text-right text-muted-foreground [overflow-wrap:anywhere]">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
