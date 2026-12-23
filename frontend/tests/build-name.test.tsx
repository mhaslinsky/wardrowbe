import './setup';
import type { ReactNode } from 'react';
import { renderHook, waitFor } from '@testing-library/react';
import { NextIntlClientProvider } from 'next-intl';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { expect, it, vi } from 'vitest';

import type { BuildPiece } from '@/components/look/build/pieces';
import { useOutfitName } from '@/lib/hooks/use-outfit-name';
import constants from '@/messages/en/constants.json';
import outfits from '@/messages/en/outfits.json';

vi.unmock('next-intl');
vi.mock('@/lib/api', () => ({ api: { post: async () => ({ name: null }) } }));


async function plainName(...items: BuildPiece[]) {
  const client = new QueryClient();
  const { result } = renderHook(() => useOutfitName({ open: true, items, name: '' }), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <NextIntlClientProvider locale="en" messages={{ constants, outfits }}>
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      </NextIntlClientProvider>
    ),
  });
  await waitFor(() => expect(result.current.value).not.toBe(''));
  return result.current.value;
}

const piece = (id: string, type: string, primary_color: string | null, subtype?: string): BuildPiece => (
  { id, type, name: 'private', primary_color, subtype }
);

it('names two visible colors and the main piece', async () => {
  expect(await plainName(
    piece('1', 'shoes', 'white'),
    piece('2', 'chinos', 'navy'),
    piece('3', 'jacket', 'brown'),
  )).toBe('Brown and navy with chinos');
});

it('makes do with one color, or none', async () => {
  expect(await plainName(piece('1', 'jeans', 'blue'))).toBe('Blue jeans');
  expect(await plainName(piece('1', 'dress', null))).toBe('Dress');
});

it('names the kind of piece, never its cut', async () => {
  expect(await plainName(piece('1', 'jeans', 'gray', 'slim'))).toBe('Gray jeans');
});
