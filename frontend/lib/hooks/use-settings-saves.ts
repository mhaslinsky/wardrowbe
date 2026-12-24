'use client';

import { useEffect, useRef } from 'react';
import { useSession } from 'next-auth/react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { useUserProfile } from '@/lib/hooks/use-user';

/** Whose saves these are, so that every settings page of one account shares one queue. */
export function useSettingsOwner() {
  const { data: session } = useSession();
  const { data: profile, isLoading } = useUserProfile();
  return { owner: session?.user.id || profile?.id, profile, isLoading };
}

export function useSaveErrorToast() {
  const t = useTranslations('settings');
  return (error: unknown) => toast.error(error instanceof Error ? error.message : t('autosave.error'));
}

/** Sends drafts when the page is left, and warns before the tab closes over unsaved edits. */
export function useSaveOnLeave({ busy, dirty }: { busy: boolean; dirty: boolean }, flush: () => void) {
  const flushDrafts = useRef(flush);
  flushDrafts.current = flush;
  useEffect(() => () => flushDrafts.current(), []);

  useEffect(() => {
    if (!busy && !dirty) return;
    const preventUnload = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener('beforeunload', preventUnload);
    return () => window.removeEventListener('beforeunload', preventUnload);
  }, [busy, dirty]);
}
