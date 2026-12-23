'use client';

import { useState } from 'react';
import { QueryClientProvider } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { setAccessToken } from '@/lib/api';
import { forgetAutosaves } from '@/lib/hooks/use-autosave-fields';
import { applySessionToken, setSessionAccount } from '@/lib/hooks/use-session-token';
import { createQueryClient } from '@/lib/query-client';

/** A query store and a tree of screens per account, so that nothing read or typed by one reaches the next. */
export function AccountBoundary({ children }: { children: React.ReactNode }) {
  const { data: session } = useSession();
  const id = session?.user?.id;
  const [account, setAccount] = useState(() => {
    setSessionAccount(id);
    return { id, changes: 0, client: createQueryClient() };
  });

  // A session with no id (loading, offline, server away) is not another account.
  if (id && id !== account.id) {
    const switched = !!account.id;
    setSessionAccount(id);
    if (switched) {
      // The old screens save as they unmount, and may have saves queued: none of it may run.
      // A promise that never settles also keeps their failure messages off the new account.
      account.client.getMutationCache().config.onMutate = () => new Promise<never>(() => {});
      forgetAutosaves();
      // Before the new tree mounts: its first requests run ahead of AuthProvider's effect.
      setAccessToken(null);
      applySessionToken(session);
    }
    setAccount({
      id,
      changes: account.changes + (switched ? 1 : 0),
      client: switched ? createQueryClient() : account.client,
    });
  }

  return (
    <QueryClientProvider key={account.changes} client={account.client}>
      {children}
    </QueryClientProvider>
  );
}
