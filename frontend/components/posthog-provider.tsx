'use client';

import { useEffect, useState } from 'react';
import type { PostHog } from 'posthog-js';
import { useAuth } from '@/lib/hooks/use-auth';
import { initializePostHog, resetPostHog, type PostHogRuntimeConfig } from '@/lib/posthog';

export function PostHogProvider({ config }: { config: PostHogRuntimeConfig }) {
  const [client, setClient] = useState<PostHog>();
  const { user, sessionStatus: status } = useAuth();
  const userId = user?.id;
  const { noRecordingUserIds } = config;

  useEffect(() => {
    let active = true;
    void initializePostHog(config, window.location.hostname).then((loaded) => {
      if (active) setClient(loaded);
    }).catch((error) => console.error('PostHog failed to load', error));
    return () => { active = false; };
  }, [config]);

  useEffect(() => {
    if (!client) return;
    if (status === 'unauthenticated') {
      resetPostHog();
    } else if (status === 'authenticated' && userId) {
      client.identify(userId);
      if (noRecordingUserIds?.split(',').some((excludedId) => excludedId.trim() === userId)) {
        client.stopSessionRecording();
      } else {
        client.startSessionRecording();
      }
    }
  }, [client, noRecordingUserIds, status, userId]);

  return null;
}
