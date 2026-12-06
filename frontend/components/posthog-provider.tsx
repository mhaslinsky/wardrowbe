'use client';

import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { PostHog } from 'posthog-js';
import { useAuth } from '@/lib/hooks/use-auth';
import {
  authTransitionStorageKey, initializePostHog, isWardrowbeUserId, observePostHogSession, startPostHogReplay,
  stopActivePostHogReplay, stopPostHogReplay, type PostHogRuntimeConfig,
} from '@/lib/posthog';

function stopReplayOnSessionUpdate(event: StorageEvent) {
  if (event.newValue && (event.key === 'nextauth.message' || event.key === authTransitionStorageKey)) {
    stopPostHogReplay();
  }
}

export function PostHogProvider({ config }: { config: PostHogRuntimeConfig }) {
  const [client, setClient] = useState<PostHog>();
  const { resolvedUserId, session, sessionStatus: status, user } = useAuth();
  const subject = session?.user?.id;
  const userId = session?.backendUserId;
  const profileMatchesSession = !user || user.id === userId;
  const hasToken = !!session?.accessToken;
  const { noRecordingUserIds } = config;
  const warnedInvalidList = useRef(false);

  useEffect(() => {
    if (noRecordingUserIds === null && !warnedInvalidList.current) {
      warnedInvalidList.current = true;
      console.warn('Invalid POSTHOG_NO_RECORDING_USER_IDS. Session replay is disabled.');
    }
  }, [noRecordingUserIds]);

  useEffect(() => {
    let active = true;
    void initializePostHog(config, window.location.hostname).then((loaded) => {
      if (active) setClient(loaded);
    }).catch((error) => console.error('PostHog failed to load', error));
    return () => { active = false; };
  }, [config]);

  useLayoutEffect(() => {
    // NextAuth 4 keeps the old session authenticated until its cross-tab fetch settles.
    window.addEventListener('storage', stopReplayOnSessionUpdate, true);
    window.addEventListener('pagehide', stopPostHogReplay);
    return () => {
      window.removeEventListener('storage', stopReplayOnSessionUpdate, true);
      window.removeEventListener('pagehide', stopPostHogReplay);
    };
  }, []);

  // Cleanup runs before the rest of the page commits content for a changed session.
  useLayoutEffect(() => stopActivePostHogReplay, [status, subject, userId, hasToken, resolvedUserId]);

  useLayoutEffect(() => {
    const account = subject && hasToken && profileMatchesSession && isWardrowbeUserId(userId)
      ? { subject, userId } : null;
    observePostHogSession(status, account, noRecordingUserIds);
  }, [status, subject, userId, hasToken, profileMatchesSession, noRecordingUserIds]);

  useLayoutEffect(() => {
    if (!client) return;
    if (status === 'unauthenticated') {
      client.reset();
      return;
    }
    if (status !== 'authenticated' || !isWardrowbeUserId(resolvedUserId)) return;

    client.identify(resolvedUserId);
    startPostHogReplay(resolvedUserId);
  }, [client, status, subject, userId, resolvedUserId]);

  return null;
}
