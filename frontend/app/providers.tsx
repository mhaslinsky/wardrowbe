'use client';

import { QueryClientProvider } from '@tanstack/react-query';
import { SessionProvider } from 'next-auth/react';
import { ThemeProvider } from '@/components/theme-provider';
import { ThemeToaster } from '@/components/theme-toaster';
import { AuthProvider } from '@/components/auth-provider';
import { ProfileLocaleSync } from '@/components/profile-locale-sync';
import { PostHogProvider } from '@/components/posthog-provider';
import type { PostHogRuntimeConfig } from '@/lib/posthog';
import { AccountBoundary } from '@/components/account-boundary';

export function Providers({
  children,
  posthog,
  replayAllowed,
}: {
  children: React.ReactNode;
  posthog: PostHogRuntimeConfig;
  replayAllowed: boolean;
}) {
  return (
    <SessionProvider>
      <AuthProvider>
        <AccountBoundary>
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
        </AccountBoundary>
      </AuthProvider>
    </SessionProvider>
  );
}
