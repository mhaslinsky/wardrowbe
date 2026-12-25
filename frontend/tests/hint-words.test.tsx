import { readdirSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { render, screen } from '@testing-library/react';
import { NextIntlClientProvider } from 'next-intl';
import { expect, it, vi } from 'vitest';

import { HintPlace } from '@/components/look/build/hint-place';
import type { BuildPiece } from '@/components/look/build/pieces';

vi.unmock('next-intl');

const folder = resolve(__dirname, '..', 'messages');
const piece = (id: string, name: string) => ({ id, type: 'belt', name }) as BuildPiece;

it.each(readdirSync(folder))('ends a sentence once when a name before its end is cut short (%s)', (locale) => {
  const messages = Object.fromEntries(readdirSync(resolve(folder, locale)).map((file) => [
    file.replace('.json', ''), JSON.parse(readFileSync(resolve(folder, locale, file), 'utf8')),
  ]));
  const long = 'Black trousers with a crease';
  const show = (text: string, last: BuildPiece) => {
    // With nothing to offer, the only name is the piece that asks.
    const none = text === 'none';
    const hint = { text: none ? 'wearWith' : text, askedBy: none ? last.id : 'tee', brokenBy: text === 'neverWith' ? last.id : null, fitting: text === 'wearWith' ? [last] : [] };
    const { container, unmount } = render(
      <NextIntlClientProvider locale={locale} messages={messages}>
        <HintPlace hints={{ hint, hasPlace: true, pieces: '', hide: () => {} }} items={[piece('tee', 'Tee'), last]} onPick={() => {}} />
      </NextIntlClientProvider>
    );
    const words = { whole: screen.getByRole('status').textContent!, short: container.querySelector('.leading-4')!.textContent! };
    unmount();
    return words;
  };
  for (const text of ['neverWith', 'wearWith', 'none']) {
    const cut = show(text, piece('last', long));
    expect(cut.short).toContain('Black trousers…');
    expect(cut.short).not.toMatch(/…\s*[.。]/);
    // The whole sentence, and one with a short name, keep their period.
    expect(cut.whole).toBe(show(text, piece('last', 'Belt')).short.replace('Belt', long));
  }
});
