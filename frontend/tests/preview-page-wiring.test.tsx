import { LightboxProvider } from '@/lib/lightbox-context';
import { fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { DayOutfits } from '@/components/day-outfits';
import OutfitPage from '@/app/dashboard/outfits/[id]/page';
import PreviewPhotoPage from '@/app/dashboard/settings/preview/page';
import type { Outfit } from '@/lib/types';

const state = vi.hoisted(() => ({ worn: false }));
const preferences = { standing_rules: [] };
const profile = { timezone: 'America/New_York' };
const outfit = { id: 'one', name: 'Layers', source: 'manual', status: 'pending', occasion: 'casual', scheduled_for: '2026-10-24', items: [{ id: 'shirt', name: 'Shirt', type: 'shirt', needs_wash: false }], feedback: null } as unknown as Outfit;
vi.mock('@/lib/hooks/use-outfit-record', () => ({ useOutfitRecord: () => ({ data: null }) }))
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn() }), useParams: () => ({ id: 'one' }) }));
vi.mock('@/lib/hooks/use-user', () => ({ useUserToday: () => () => '2026-10-24', useUserProfile: () => ({ data: profile }), useUpdateUserProfile: () => ({ mutateAsync: vi.fn() }) }));
vi.mock('@/lib/hooks/use-preferences', () => ({ usePreferences: () => ({ data: preferences }), useUpdatePreferences: () => ({ mutateAsync: vi.fn() }), useResetPreferences: () => ({}), useTestAIEndpoint: () => ({}) }));
vi.mock('@/lib/hooks/use-day-outfits', async (original) => ({
  ...await original<typeof import('@/lib/hooks/use-day-outfits')>(),
  useDaySelection: () => ({ today: '2026-10-24', date: '2026-10-24', ready: true, setDate: vi.fn() }),
  useGenerateDayOptions: () => ({}), useLogDayWear: () => ({}),
}));
vi.mock('@/lib/hooks/use-wears', () => ({
  useWearsBetween: () => ({ data: state.worn ? [{ wear_id: 'wear', local_date: '2026-10-24', outfit }] : [] }),
  useWearsBefore: () => ({ data: { pages: [{ total: 0, wears: [] }] } }),
  useSuggestionsBetween: () => ({ data: [] }),
  useSuggestionCards: () => ({}),
  isWornSuggestion: () => false,
}));
vi.mock('@/lib/hooks/use-outfits', () => ({
  useInfiniteOutfits: () => ({ data: { pages: [{ total: 0, outfits: [] }] } }),
  useRejectOutfit: () => ({}), useOutfit: () => ({ data: outfit }), useOutfits: () => ({}), useDeleteOutfit: () => ({}),
}));
vi.mock('@/lib/hooks/use-studio', () => ({ useWearToday: () => ({}) }));
vi.mock('@/components/undo-wear-actions', () => ({ UndoWearActions: () => null }));
vi.mock('@/components/shared/lineage-card', () => ({ LineageCard: () => null }));
vi.mock('@/components/shared/clone-to-lookbook-dialog', () => ({ CloneToLookbookDialog: () => null }));
vi.mock('@/components/ui/select', async (original) => ({ ...await original<typeof import('@/components/ui/select')>(), Select: () => null }));
function wrapper({ children }: { children: React.ReactNode }) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><LightboxProvider>{children}</LightboxProvider></QueryClientProvider>;
}
beforeEach(() => {
  vi.stubGlobal('localStorage', { getItem: vi.fn(), setItem: vi.fn() });
  state.worn = false;
  vi.mocked(fetch).mockReset().mockImplementation(async (input) => {
    const payload = String(input).startsWith('/api/v1/suggestions?')
      ? state.worn ? [] : [{ id: 'suggestion', outfit_id: outfit.id, status: 'viewed', suggested_for: '2026-10-24', occasion: 'casual', proposed_items: [{ item_id: 'shirt', position: 0, layer_type: null }], outfit, outfit_rating: null }]
      : input === '/api/v1/outfits/one' ? outfit : { image_url: '/preview', medium_url: '/medium', stale: false };
    return { ok: true, status: 200, json: async () => payload } as Response;
  });
});

it.each([false, true])('wires the preview on a day card with worn=%s', async (worn) => {
  state.worn = worn;
  render(<DayOutfits />, { wrapper });
  fireEvent.click(await screen.findByRole('button', { name: 'see' }));
  const image = await screen.findByRole('img', { name: 'see' });
  const preview = image.parentElement!.parentElement!.parentElement!;
  expect(preview).toHaveClass('space-y-3');
  expect(image.closest('.grid-cols-2')).toBeNull();
  expect(preview.firstElementChild).toContainElement(screen.getByText('Layers'));
  expect(preview.children[1]).toContainElement(image);
  expect(fetch).toHaveBeenCalledWith('/api/v1/outfits/one/preview', expect.objectContaining({ method: 'GET' }));
});

it('puts the AI picture beside the pieces once it loads', async () => {
  render(<OutfitPage />, { wrapper });
  expect(screen.getByText('Shirt').closest('[data-layout="grid"]')).not.toBeNull();
  const picture = await screen.findByRole('img', { name: 'photo.preview' });
  expect(picture).toHaveAttribute('src', '/medium');
  expect(screen.getByText('Shirt').closest('[data-layout="picture-beside"]')).toContainElement(picture);
});

it('wires preview photo controls into their own page', async () => {
  render(<PreviewPhotoPage />, { wrapper });
  const card = document.getElementById('preview-photo')!;
  expect(card.parentElement!.lastElementChild).toBe(card);
  expect(screen.queryByRole('img', { name: 'title' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'showPhotos' }));
  expect(await screen.findByRole('img', { name: 'title' })).toHaveAttribute('src', '/medium');
  expect(screen.getByLabelText('replaceAngle')).toBeEnabled();
  expect(fetch).toHaveBeenCalledWith('/api/v1/users/me/preview-photo', expect.objectContaining({ method: 'GET' }));
});

afterEach(() => vi.unstubAllGlobals());
