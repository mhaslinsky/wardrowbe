'use client';

import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { Session } from 'next-auth';
import type { PostHog } from 'posthog-js';
import { useAuth } from '@/lib/hooks/use-auth';
import {
  initializePostHog,
  startPostHogReplay,
  stopPostHogReplay,
  type PostHogRuntimeConfig,
} from '@/lib/posthog';

function watchNextAuthRequests() {
  const fetch = window.fetch;
  let awaitingInitialSession = true;

  // NextAuth leaves the old session in context while these requests are in flight.
  const observedFetch: typeof fetch = (input, init) => {
    if (typeof input === 'string' && /^\/api\/auth\/(session|csrf|signin|signout|callback)(?:[/?]|$)/.test(input)) {
      if (awaitingInitialSession && input === '/api/auth/session' && !init?.method) {
        awaitingInitialSession = false;
      } else {
        stopPostHogReplay();
      }
    }
    return fetch.call(window, input, init);
  };

  window.fetch = observedFetch;
  return () => {
    if (window.fetch === observedFetch) window.fetch = fetch;
  };
}

export function PostHogProvider({
  config,
  replayAllowed,
}: {
  config: PostHogRuntimeConfig;
  replayAllowed: boolean;
}) {
  const [client, setClient] = useState<PostHog>();
  const { user, sessionStatus: status, session } = useAuth();
  const firstSession = useRef<Session>();

  useEffect(() => {
    let active = true;
    void initializePostHog(config, window.location.hostname).then((loaded) => {
      if (active) setClient(loaded);
    }).catch((error) => console.error('PostHog failed to load', error));
    return () => { active = false; };
  }, [config]);

  useEffect(() => {
    if (status === 'unauthenticated') client?.reset();
    else if (status === 'authenticated' && user?.id) client?.identify(user.id);
  }, [client, status, user?.id]);

  useLayoutEffect(() => {
    if (!replayAllowed) {
      stopPostHogReplay();
      return;
    }

    const stopOnStorage = (event: StorageEvent) => {
      if (event.key === 'nextauth.message' && event.newValue) stopPostHogReplay();
    };
    const stopOnFocus = () => {
      if (document.visibilityState === 'visible') stopPostHogReplay();
    };

    const unwatchRequests = watchNextAuthRequests();
    window.addEventListener('storage', stopOnStorage, true);
    document.addEventListener('visibilitychange', stopOnFocus, true);
    window.addEventListener('pagehide', stopPostHogReplay);
    return () => {
      unwatchRequests();
      window.removeEventListener('storage', stopOnStorage, true);
      document.removeEventListener('visibilitychange', stopOnFocus, true);
      window.removeEventListener('pagehide', stopPostHogReplay);
      if (firstSession.current) stopPostHogReplay();
    };
  }, [replayAllowed]);

  useLayoutEffect(() => {
    if (!replayAllowed || (status === 'loading' && !firstSession.current)) return;
    if (status !== 'authenticated' || !session?.user?.id || (firstSession.current && firstSession.current !== session)) {
      stopPostHogReplay();
      return;
    }

    firstSession.current = session;
    if (client) startPostHogReplay(client);
  }, [client, replayAllowed, session, status]);

  return null;
}
