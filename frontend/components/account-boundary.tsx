'use client';

import { useState } from 'react';
import { QueryClientProvider } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { setAccessToken } from '@/lib/api';
import { applySessionToken } from '@/lib/hooks/use-session-token';
import { createQueryClient } from '@/lib/query-client';

/** A query store and a tree of screens per account, so that nothing read or typed by one reaches the next. */
export function AccountBoundary({ children }: { children: React.ReactNode }) {
  const { data: session } = useSession();
  const id = session?.user?.id;
  const [account, setAccount] = useState(() => ({ id, changes: 0, client: createQueryClient() }));

  // A session with no id (loading, offline, server away) is not another account.
  if (id && id !== account.id) {
    const switched = !!account.id;
    // Before the new tree mounts: its first requests run ahead of AuthProvider's effect.
    if (switched) {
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
