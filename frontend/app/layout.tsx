import type { Metadata, Viewport } from 'next';
import { NextIntlClientProvider } from 'next-intl';
import { getLocale, getMessages } from 'next-intl/server';
import './globals.css';
import { Providers } from './providers';
import { isPostHogReplayAllowed } from '@/lib/posthog-replay.server';
import { LOOK_BACKGROUNDS, accentCss, accentScript } from '@/lib/look';
import { LOCALE_METADATA, type SupportedLocale } from '@/lib/i18n/locales';

export const dynamic = 'force-dynamic';

export const metadata: Metadata = {
  title: 'Wardrowbe',
  description: 'AI-powered wardrobe management and outfit recommendations',
  icons: {
    icon: [
      { url: '/favicon.ico', sizes: 'any' },
      { url: '/icon-16.png', sizes: '16x16', type: 'image/png' },
      { url: '/icon-32.png', sizes: '32x32', type: 'image/png' },
      { url: '/icon-192.png', sizes: '192x192', type: 'image/png' },
      { url: '/icon-512.png', sizes: '512x512', type: 'image/png' },
    ],
    apple: [
      { url: '/apple-touch-icon.png', sizes: '180x180', type: 'image/png' },
    ],
  },
};

export const viewport: Viewport = {
  themeColor: [
    { media: '(prefers-color-scheme: light)', color: LOOK_BACKGROUNDS.light },
    { media: '(prefers-color-scheme: dark)', color: LOOK_BACKGROUNDS.dark },
  ],
  width: 'device-width',
  initialScale: 1,
  maximumScale: 1,
  userScalable: false,
  // Without it the safe-area insets the bottom bar reads are all zero.
  viewportFit: 'cover',
};

export default async function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const locale = await getLocale();
  const messages = await getMessages();
  const replayAllowed = await isPostHogReplayAllowed();

  return (
    <html lang={locale} dir={LOCALE_METADATA[locale as SupportedLocale]?.dir ?? 'ltr'} suppressHydrationWarning>
      <head>
        <style dangerouslySetInnerHTML={{ __html: accentCss() }} />
        <script dangerouslySetInnerHTML={{ __html: accentScript() }} />
        <link rel="manifest" href="/manifest.json" crossOrigin="use-credentials" />
      </head>
      <body className="font-sans">
        <NextIntlClientProvider messages={messages} locale={locale}>
          <Providers replayAllowed={replayAllowed} posthog={{
            key: process.env.POSTHOG_KEY,
            host: process.env.POSTHOG_HOST,
            unmaskedHosts: process.env.POSTHOG_UNMASKED_HOSTS,
          }}>{children}</Providers>
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
