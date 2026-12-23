import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it, vi } from 'vitest';
import RootLayout from '@/app/layout';
import { accentCss, accentScript } from '@/lib/look';

vi.mock('@/app/providers', () => ({ Providers: ({ children }: { children: React.ReactNode }) => children }));

it('renders the accent style and script in the head', async () => {
  const html = renderToStaticMarkup(await RootLayout({ children: <div /> }));
  const head = new DOMParser().parseFromString(html, 'text/html').head;
  expect(Array.from(head.querySelectorAll('style')).map((node) => node.textContent)).toContain(accentCss());
  expect(Array.from(head.querySelectorAll('script')).map((node) => node.textContent)).toContain(accentScript());
});
