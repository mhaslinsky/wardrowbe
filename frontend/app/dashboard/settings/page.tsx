'use client';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { useTranslations } from 'next-intl';
import { oldSettingsAddress } from '@/lib/places';

/** The old single page. Only the browser sees the part of its address after #, so it redirects from there. */
export default function OldSettingsPage() {
  const router = useRouter();
  const t = useTranslations('common');
  useEffect(() => { router.replace(oldSettingsAddress(window.location.hash)); }, [router]);
  return <p role="status">{t('loading')}</p>;
}
