'use client';

import { QueryClientProvider } from '@tanstack/react-query';
import { SessionProvider } from 'next-auth/react';
import { useState } from 'react';
import { ThemeProvider } from '@/components/theme-provider';
import { ThemeToaster } from '@/components/theme-toaster';
import { AuthProvider } from '@/components/auth-provider';
import { ProfileLocaleSync } from '@/components/profile-locale-sync';
import { PostHogProvider } from '@/components/posthog-provider';
import type { PostHogRuntimeConfig } from '@/lib/posthog';
import { createQueryClient } from '@/lib/query-client';

export function Providers({
  children,
  posthog,
  replayAllowed,
}: {
  children: React.ReactNode;
  posthog: PostHogRuntimeConfig;
  replayAllowed: boolean;
}) {
  const [queryClient] = useState(createQueryClient);

  return (
    <SessionProvider>
      <AuthProvider>
        <QueryClientProvider client={queryClient}>
          <ProfileLocaleSync />
          {posthog.key && <PostHogProvider config={posthog} replayAllowed={replayAllowed} />}
          <ThemeProvider
            attribute="class"
            defaultTheme="system"
            enableSystem
            disableTransitionOnChange
          >
            {children}
            <ThemeToaster />
          </ThemeProvider>
        </QueryClientProvider>
      </AuthProvider>
    </SessionProvider>
  );
}
