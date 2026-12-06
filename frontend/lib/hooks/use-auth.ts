'use client';

import { useEffect, useRef } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSession, signOut } from 'next-auth/react';
import { api, ApiError } from '@/lib/api';
import { resetPostHog } from '@/lib/posthog';
import { applySessionToken } from '@/lib/hooks/use-session-token';
import type { UserProfile } from './use-user';
import { queryKeys } from '@/lib/hooks/query-keys';
import { SLOW_STALE_TIME } from '@/lib/hooks/query-timing';

export function useAuth() {
  const { data: session, status } = useSession();
  const signingOut = useRef(false);

  applySessionToken(session);

  const hasToken = !!session?.accessToken;
  const syncError = session?.syncError;
  const canFetchProfile = status === 'authenticated' && hasToken;
  const sessionId = canFetchProfile ? session?.user?.id : undefined;
  const backendUserId = canFetchProfile ? session?.backendUserId : undefined;

  const userQuery = useQuery({
    queryKey: queryKeys.authUserForSession(sessionId, backendUserId),
    queryFn: () => api.get<UserProfile>('/users/me'),
    enabled: canFetchProfile,
    retry: false,
    // A returning session can reuse a recently fetched profile for the same account.
    staleTime: 0,
    refetchOnMount: (query) => query.isStaleByTime(SLOW_STALE_TIME),
    refetchOnReconnect: (query) => query.isStaleByTime(SLOW_STALE_TIME),
    refetchOnWindowFocus: false,
  });

  useEffect(() => {
    if (signingOut.current) return;

    const profileUnauthorized = userQuery.error instanceof ApiError && userQuery.error.status === 401;
    const missingSessionToken = status === 'authenticated' && !hasToken;
    if (!profileUnauthorized && !missingSessionToken) return;

    signingOut.current = true;
    resetPostHog();
    const callbackUrl = missingSessionToken && syncError
      ? `/login?syncError=${encodeURIComponent(syncError)}`
      : '/login';
    signOut({ callbackUrl }).finally(() => {
      signingOut.current = false;
    });
  }, [userQuery.error, status, hasToken, syncError]);

  const isAuthenticated = userQuery.isSuccess && !!userQuery.data;
  const userId = userQuery.data?.id;
  const profileMatchesSession = !backendUserId || backendUserId === userId;
  const resolvedUserId = sessionId && userQuery.isSuccess && userQuery.fetchStatus === 'idle' && profileMatchesSession
    ? userId : undefined;

  const isLoading = status === 'loading' || (status === 'authenticated' && userQuery.isPending);

  return {
    user: userQuery.data,
    resolvedUserId,
    isAuthenticated,
    isLoading,
    error: userQuery.error,
    // For components that still need session info
    session,
    sessionStatus: status,
  };
}
