import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import { PiecePicker } from '@/components/look/day/piece-picker';
import { api } from '@/lib/api';
import { createQueryClient } from '@/lib/query-client';

vi.mock('next/image', () => ({ default: () => null }));
vi.mock('@/lib/api', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/lib/api')>(),
  api: { get: vi.fn() },
  setAccessToken: vi.fn(),
}));

const closet = [
  { id: 'clean', name: 'Clean shirt', type: 'shirt', needs_wash: false },
  { id: 'worn', name: 'Worn shirt', type: 'shirt', needs_wash: true },
  { id: 'bra', name: 'Lace bra', type: 'underwear', needs_wash: false },
];

it('offers Suggest no underwear and nothing in the wash', async () => {
  vi.mocked(api.get).mockImplementation((async (path: string, options?: { params?: Record<string, string> }) => {
    if (path === '/items/types') return [{ type: 'belt', count: 1 }, { type: 'underwear', count: 1 }];
    const asked = options?.params?.needs_wash;
    const items = closet.filter((item) => asked === undefined || String(item.needs_wash) === asked);
    return { items, total: items.length, page: 1, page_size: 20, has_more: false };
  }) as typeof api.get);
  render(
    <QueryClientProvider client={createQueryClient()}>
      <PiecePicker piece={null} onPick={vi.fn()} onClose={vi.fn()} onCloseAutoFocus={vi.fn()} />
    </QueryClientProvider>
  );
  await screen.findByText('Clean shirt');
  await screen.findByRole('button', { name: 'belt' });
  expect(screen.queryByText('Worn shirt')).toBeNull();
  expect(screen.queryByText('Lace bra')).toBeNull();
  expect(screen.queryByRole('button', { name: 'underwear' })).toBeNull();
});
