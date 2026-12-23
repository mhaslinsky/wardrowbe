'use client';

import type { Session } from 'next-auth';
import { useSession } from 'next-auth/react';
import { setAccessToken } from '@/lib/api';

let currentAccount: string | undefined;

export function setSessionAccount(id: string | undefined) {
  currentAccount = id;
}

export function applySessionToken(session: Session | null | undefined) {
  // What still holds another account's session must not sign requests with it again.
  const stale = currentAccount && session?.user?.id && session.user.id !== currentAccount;
  if (session?.accessToken && !stale) {
    setAccessToken(session.accessToken);
  }
}

export function useSetTokenIfAvailable() {
  const { data: session } = useSession();
  applySessionToken(session);
}
