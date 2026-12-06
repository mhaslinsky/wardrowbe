'use client';

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { PostHog } from 'posthog-js';
import { useAuth } from '@/lib/hooks/use-auth';
import {
  initializePostHog, isWardrowbeUserId, parseNoRecordingUserIds, type PostHogRuntimeConfig,
} from '@/lib/posthog';

export function PostHogProvider({ config }: { config: PostHogRuntimeConfig }) {
  const [client, setClient] = useState<PostHog>();
  const { resolvedUserId, session, sessionStatus: status } = useAuth();
  const sessionId = session?.user?.id;
  const backendUserId = session?.backendUserId;
  const { noRecordingUserIds } = config;
  const excludedUserIds = useMemo(() => parseNoRecordingUserIds(noRecordingUserIds), [noRecordingUserIds]);
  const warnedInvalidList = useRef(false);

  useEffect(() => {
    if (excludedUserIds === null && !warnedInvalidList.current) {
      warnedInvalidList.current = true;
      console.warn('Invalid POSTHOG_NO_RECORDING_USER_IDS. Session replay is disabled.');
    }
  }, [excludedUserIds]);

  useEffect(() => {
    let active = true;
    void initializePostHog(config, window.location.hostname).then((loaded) => {
      if (active) setClient(loaded);
    }).catch((error) => console.error('PostHog failed to load', error));
    return () => { active = false; };
  }, [config]);

  useLayoutEffect(() => {
    if (!client) return;
    if (status === 'unauthenticated') {
      client.reset();
      return;
    }
    if (!isWardrowbeUserId(resolvedUserId)) return;

    client.identify(resolvedUserId);
    if (excludedUserIds === null || excludedUserIds.has(resolvedUserId.toLowerCase())) {
      client.stopSessionRecording();
      return;
    }

    client.startSessionRecording();
    return () => client.stopSessionRecording();
  }, [client, excludedUserIds, status, sessionId, backendUserId, resolvedUserId]);

  return null;
}
