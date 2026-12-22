import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import { queryKeys } from '@/lib/hooks/query-keys'
import { useConsidering } from '@/lib/hooks/use-considering'
import { useConsideringSuggestions } from '@/lib/hooks/use-considering-suggestions'
import { useDismissDaySuggestion, useGenerateDayOptions, useLogDayWear, useUndoDayWear } from '@/lib/hooks/use-day-outfits'
import { useRateHistoryOutfit, useUndoHistoryWear } from '@/lib/hooks/use-history'
import * as items from '@/lib/hooks/use-items'
import * as outfits from '@/lib/hooks/use-outfits'
import { useDeletePairing, useGeneratePairings } from '@/lib/hooks/use-pairings'
import { useResetPreferences, useUpdatePreferences } from '@/lib/hooks/use-preferences'
import { useConfirmSelfie } from '@/lib/hooks/use-selfie'
import { useSplitItem } from '@/lib/hooks/use-split'
import * as studio from '@/lib/hooks/use-studio'

vi.mock('@/lib/api', async (original) => ({
  ...await original<typeof import('@/lib/api')>(),
  api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}))

beforeEach(() => {
  const reply = { id: 'one', outfit_id: 'one', items: [], deleted: 1, deleted_ids: [], errors: [] }
  for (const method of [api.get, api.post, api.patch, api.delete]) vi.mocked(method).mockResolvedValue(reply)
  vi.mocked(api.post).mockImplementation(async (path) => (path === '/considering/one/suggestions' ? [reply] : reply) as never)
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(reply))))
})
afterEach(() => vi.unstubAllGlobals())

// Each entry is one mutation and the input that runs it; a hook's argument types differ, so the
// table is untyped.
const mutations: [string, () => any, unknown][] = [
  ['update item wash state', () => items.useUpdateItem(), { id: 'one', data: { needs_wash: true } }],
  ['update item quantity', () => items.useUpdateItem(), { id: 'one', data: { quantity: 2 } }],
  ['delete item', () => items.useDeleteItem(), 'one'],
  ['archive item', () => items.useArchiveItem(), { id: 'one' }],
  ['log item wear', () => items.useLogWear(), { id: 'one' }],
  ['put in the wash', () => items.usePutInWash(), 'one'],
  ['mark washed', () => items.useLogWash(), { id: 'one' }],
  ['replace item image', () => items.useReplaceItemImage(), { itemId: 'one', file: new File([], 'a.jpg') }],
  ['restore original', () => items.useRestoreOriginal(), 'one'],
  ['delete item image', () => items.useDeleteItemImage(), { itemId: 'one', imageId: 'image' }],
  ['set primary image', () => items.useSetPrimaryImage(), { itemId: 'one', imageId: 'image' }],
  ['rotate image', () => items.useRotateImage(), { id: 'one', direction: 'cw' }],
  ['redraw photo', () => items.useRedrawPhoto(), { id: 'one' }],
  ['choose photo', () => items.useChoosePhoto(), { id: 'one', choice: 'original' }],
  ['bulk redraw', () => items.useBulkRedrawPhotos(), { item_ids: ['one'] }],
  ['bulk delete items', () => items.useBulkDeleteItems(), { item_ids: ['one'] }],
  ['split item', () => useSplitItem(), { itemId: 'one', boxes: [] }],
  ['considering action', () => useConsidering('considering').change, { id: 'one', action: 'buy' }],
  ['considering suggestions', () => useConsideringSuggestions('one'), new AbortController().signal],
  ['accept outfit', () => outfits.useAcceptOutfit(), 'one'],
  ['save outfit', () => outfits.useSaveOutfit(), 'one'],
  ['reject outfit', () => outfits.useRejectOutfit(), 'one'],
  ['feedback', () => outfits.useSubmitFeedback(), { outfitId: 'one', feedback: {} }],
  ['delete outfit', () => outfits.useDeleteOutfit(), 'one'],
  ['bulk delete outfits', () => outfits.useBulkDeleteOutfits(), { outfit_ids: ['one'] }],
  ['family rating', () => outfits.useSubmitFamilyRating(), { outfitId: 'one', rating: 4 }],
  ['delete family rating', () => outfits.useDeleteFamilyRating(), 'one'],
  ['rating', () => useRateHistoryOutfit('one'), 4],
  ['history undo', () => useUndoHistoryWear('wear', 'one'), undefined],
  ['log day wear', () => useLogDayWear(), { outfitId: 'one', date: '2026-10-24' }],
  ['undo day wear', () => useUndoDayWear(), { outfitId: 'one', wearId: 'wear' }],
  ['dismiss suggestion', () => useDismissDaySuggestion(), { suggestionId: 'one', action: 'never' }],
  ['generate options', () => useGenerateDayOptions(), { date: '2026-10-24', occasion: 'casual' }],
  ['studio create', () => studio.useCreateStudioOutfit(), { items: ['one'], occasion: 'casual' }],
  ['wore instead', () => studio.useCreateWoreInstead('one'), { items: ['one'] }],
  ['save to lookbook', () => studio.useCloneToLookbook('one'), { name: 'Look' }],
  ['wear today', () => studio.useWearToday('one'), {}],
  ['patch outfit', () => studio.usePatchOutfit(), { id: 'one', payload: { name: 'Look' } }],
  ['generate pairings', () => useGeneratePairings(), { itemId: 'one', numPairings: 1 }],
  ['delete pairing', () => useDeletePairing(), 'one'],
  ['update preferences', () => useUpdatePreferences(), {}],
  ['reset preferences', () => useResetPreferences(), 'rev'],
  ['confirm selfie', () => useConfirmSelfie(), { request_id: 'one', item_ids: ['one'], image: new File([], 'a.jpg') }],
]

it.each(mutations)('refreshes the wears after %s', async (_name, useHook, input) => {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false }, queries: { retry: false } } })
  const wears = queryKeys.wears.range('2026-10-01', '2026-10-31')
  client.setQueryData(wears, [])
  const { result } = renderHook(useHook, {
    wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
  })
  await act(async () => {
    const hook = result.current
    // A few of these are queries or wrap the mutation; a reply the hook rejects still settles it.
    try {
      await (hook.mutateAsync ?? hook.generate ?? hook.refetch)(input)
    } catch {}
  })
  expect(client.getQueryState(wears)?.isInvalidated).toBe(true)
})

it('refreshes trips after Never', async () => {
  const client = new QueryClient()
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  const { result } = renderHook(() => useDismissDaySuggestion(), {
    wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
  })
  await act(async () => { await result.current.mutateAsync({ suggestionId: 'one', action: 'never' }) })
  expect(invalidate).toHaveBeenCalledWith({ queryKey: queryKeys.trips.all })
})
