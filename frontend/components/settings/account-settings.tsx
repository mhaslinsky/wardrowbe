'use client';

import { useTranslations } from 'next-intl';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import type { UserProfile } from '@/lib/hooks/use-user';

export function AccountSettings({ profile: userProfile }: { profile?: UserProfile }) {
  const t = useTranslations('settings');

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('account.title')}</CardTitle>
        <CardDescription>{t('account.description')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label>{t('account.name')}</Label>
            <Input value={userProfile?.display_name || ''} disabled />
          </div>
          <div className="space-y-2">
            <Label>{t('account.email')}</Label>
            <Input value={userProfile?.email || ''} disabled />
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
