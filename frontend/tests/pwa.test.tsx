import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { renderToStaticMarkup } from 'react-dom/server';
import sharp from 'sharp';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/app/providers', () => ({ Providers: ({ children }: { children: React.ReactNode }) => children }));

import RootLayout, { viewport } from '@/app/layout';
import { LOOK_BACKGROUNDS, accentCss, accentScript } from '@/lib/look';

const publicRoot = resolve(__dirname, '../public');

describe('installable app', () => {
  it('declares standalone launch and correctly sized icons', async () => {
    const manifest = JSON.parse(readFileSync(resolve(publicRoot, 'manifest.json'), 'utf8'));
    expect(manifest).toMatchObject({ name: 'Twill', short_name: 'Twill', start_url: '/dashboard', scope: '/', display: 'standalone', theme_color: LOOK_BACKGROUNDS.dark, background_color: LOOK_BACKGROUNDS.dark });
    expect(manifest.icons).toEqual(expect.arrayContaining([
      expect.objectContaining({ sizes: '192x192', purpose: 'any' }),
      expect.objectContaining({ sizes: '512x512', purpose: 'any' }),
      expect.objectContaining({ sizes: '512x512', purpose: 'maskable' }),
    ]));
    for (const icon of manifest.icons) {
      const metadata = await sharp(resolve(publicRoot, icon.src.slice(1))).metadata();
      expect(`${metadata.width}x${metadata.height}`).toBe(icon.sizes);
      expect(icon.type).toBe('image/png');
    }
  });

  it('sends credentials when the browser requests the manifest', async () => {
    const html = renderToStaticMarkup(await RootLayout({ children: <div /> }));
    const document = new DOMParser().parseFromString(html, 'text/html');
    const manifestLinks = document.querySelectorAll('link[rel="manifest"]');
    expect(manifestLinks).toHaveLength(1);
    const manifestLink = manifestLinks[0];
    expect(manifestLink?.getAttribute('href')).toBe('/manifest.json');
    expect(manifestLink?.getAttribute('crossorigin')).toBe('use-credentials');
    expect(viewport.themeColor).toEqual([
      { media: '(prefers-color-scheme: light)', color: LOOK_BACKGROUNDS.light },
      { media: '(prefers-color-scheme: dark)', color: LOOK_BACKGROUNDS.dark },
    ]);
  });

  it('renders the accent style and script in the head', async () => {
    const html = renderToStaticMarkup(await RootLayout({ children: <div /> }));
    const { head } = new DOMParser().parseFromString(html, 'text/html');
    expect(Array.from(head.querySelectorAll('style')).map((node) => node.textContent)).toContain(accentCss());
    expect(Array.from(head.querySelectorAll('script')).map((node) => node.textContent)).toContain(accentScript());
  });

  it('keeps the maskable hanger inside the central safe circle on an opaque background', async () => {
    const drawing = readFileSync(resolve(publicRoot, 'logo.svg'), 'utf8');
    const backgroundOnly = drawing.replace(/(<rect width="100" height="100") rx="\d+"([^>]*>)[\s\S]*<\/svg>/, '$1$2</svg>');
    expect(backgroundOnly).not.toBe(drawing);
    const pixels = (input: string | Buffer) => sharp(input).resize(512, 512).ensureAlpha().raw().toBuffer();
    const icon = await pixels(resolve(publicRoot, 'icon-maskable-512.png'));
    const background = await pixels(Buffer.from(backgroundOnly));
    let unsafePixels = 0;
    let artworkPixels = 0;
    for (let row = 0; row < 512; row++) {
      for (let column = 0; column < 512; column++) {
        const offset = (row * 512 + column) * 4;
        const isBackground = [0, 1, 2].every((channel) => Math.abs(icon[offset + channel] - background[offset + channel]) <= 6);
        if (!isBackground) artworkPixels++;
        if (Math.hypot(column - 255.5, row - 255.5) > 204.8 && (!isBackground || icon[offset + 3] !== 255)) unsafePixels++;
      }
    }
    expect(unsafePixels).toBe(0);
    expect(artworkPixels).toBeGreaterThan(20_000);
  });
});
