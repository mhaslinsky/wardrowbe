import { getServerSession } from 'next-auth';
import { headers } from 'next/headers';
import { authOptions } from '@/lib/auth';
import { sessionBelongsToRequest } from '@/lib/proxy-headers';
import { sessionCookie } from '@/lib/session-cookies';

const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
let warnedInvalidSetting = false;

export async function isPostHogReplayAllowed(): Promise<boolean> {
  const setting = process.env.POSTHOG_NO_RECORDING_USER_IDS?.trim();
  const excludedIds = setting ? setting.split(',').map((id) => id.trim().toLowerCase()) : [];
  if (excludedIds.some((id) => !uuid.test(id))) {
    if (!warnedInvalidSetting) {
      console.warn('Invalid POSTHOG_NO_RECORDING_USER_IDS. Session replay is disabled.');
      warnedInvalidSetting = true;
    }
    return false;
  }

  const session = await getServerSession({
    ...authOptions,
    useSecureCookies: sessionCookie().secure,
    callbacks: {
      ...authOptions.callbacks,
      session: async ({ token }) => ({
        backendUserId: token.sub && sessionBelongsToRequest(token, await headers())
          ? token.backendUserId
          : undefined,
      }),
    },
  }).catch(() => {
    console.warn('Unable to read the server session for PostHog replay.');
    return null;
  });

  const userId = session?.backendUserId;
  return typeof userId === 'string' && uuid.test(userId) && !excludedIds.includes(userId.toLowerCase());
}
