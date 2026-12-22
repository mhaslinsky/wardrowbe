import { describe, it, expect, vi, beforeEach } from 'vitest'
import { act, renderHook } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import React from 'react'
import { queryKeys } from '@/lib/hooks/query-keys'
import { api } from '@/lib/api'
import {
  useAddItemImage,
  useBulkCancelAnalysis,
  useBulkDeleteItems,
  useDeleteItem,
  useDeleteItemImage,
  useLogWash,
  useLogWear,
  useRemoveBackground,
  useReplaceItemImage,
  useRestoreOriginal,
  useRotateImage,
  useSetPrimaryImage,
  useUpdateItem,
} from '@/lib/hooks/use-items'
import {
  useAcceptOutfit,
  useBulkDeleteOutfits,
  useDeleteOutfit,
  useRejectOutfit,
  useSubmitFeedback,
} from '@/lib/hooks/use-outfits'
import { useDismissDaySuggestion } from '@/lib/hooks/use-day-outfits'
import { useDeletePairing } from '@/lib/hooks/use-pairings'
import {
  useCreateStudioOutfit,
  useCreateWoreInstead,
  usePatchOutfit,
  useWearToday,
} from '@/lib/hooks/use-studio'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  api: {
    get: vi.fn().mockResolvedValue({}),
    post: vi.fn().mockResolvedValue({}),
    patch: vi.fn().mockResolvedValue({}),
    put: vi.fn().mockResolvedValue({}),
    delete: vi.fn().mockResolvedValue({}),
  },
}))

async function invalidatedKeys<V>(
  useHook: () => { mutateAsync: (vars: V) => Promise<unknown> },
  vars: V,
) {
  const queryClient = new QueryClient({ defaultOptions: { mutations: { retry: false } } })
  queryClient.setQueryData(queryKeys.outfitWearHistory, [])
  const spy = vi.spyOn(queryClient, 'invalidateQueries')
  const wrapper = ({ children }: { children: React.ReactNode }) =>
    React.createElement(QueryClientProvider, { client: queryClient }, children)
  const { result } = renderHook(useHook, { wrapper })
  await act(() => result.current.mutateAsync(vars))
  return {
    keys: spy.mock.calls.map(([filters]) => filters?.queryKey),
    historyInvalidated: queryClient.getQueryState(queryKeys.outfitWearHistory)?.isInvalidated,
  }
}

const ITEM_ONLY = [['items'], ['item', 'i1']]
const PHOTO_CHANGE = [
  ['items'],
  ['item', 'i1'],
  ['outfits'],
  queryKeys.daySuggestions.all,
  queryKeys.outfitWearHistory,
  ['outfit'],
  ['calendarOutfits'],
  ['pendingOutfits'],
  ['familyOutfits'],
  ['pairings'],
  ['learning'],
  ['analytics'],
  ['wear-history'],
]
// A deleted item leaves its outfits, so every view that draws them goes stale.
const ITEM_DELETED = [['items'], ['item-types'], ...PHOTO_CHANGE.slice(2)]
const OUTFIT_LISTS = [
  ['outfits'],
  queryKeys.outfitWearHistory,
  ['day-suggestions'],
  ['calendarOutfits'],
  ['pendingOutfits'],
  ['analytics'],
  ['pairings'],
]
const ITEM_WEAR = [['items'], ['item', 'i1'], ['wear-stats', 'i1'], ['wear-history', 'i1']]
const EVERY_ITEM_WEAR = [['items'], ['item'], ['wear-stats'], ['wear-history']]
const OUTFIT_AND_LISTS = [
  ['outfits'],
  queryKeys.outfitWearHistory,
  ['day-suggestions'],
  ['outfit', 'o1'],
  ['calendarOutfits'],
  ['pendingOutfits'],
  ['analytics'],
  ['pairings'],
]

describe('mutation cache invalidation', () => {
  const file = new File(['x'], 'x.jpg', { type: 'image/jpeg' })

  beforeEach(() => {
    vi.mocked(fetch).mockResolvedValue({ ok: true, json: async () => ({}) } as Response)
  })

  it.each([
    ['useUpdateItem', () => invalidatedKeys(useUpdateItem, { id: 'i1', data: {} }), [...ITEM_ONLY, queryKeys.daySuggestions.all]],
    [
      'useUpdateItem (name)',
      () => invalidatedKeys(useUpdateItem, { id: 'i1', data: { name: 'Renamed shirt' } }),
      [...ITEM_ONLY, queryKeys.daySuggestions.all, queryKeys.outfitWearHistory],
    ],
    ['useDeleteItem', () => invalidatedKeys(useDeleteItem, 'i1'), ITEM_DELETED],
    [
      'useBulkDeleteItems',
      () => invalidatedKeys(useBulkDeleteItems, { item_ids: ['i1'] }),
      ITEM_DELETED,
    ],
    [
      'useLogWear',
      () => invalidatedKeys(useLogWear, { id: 'i1' }),
      [...ITEM_WEAR, ['outfits'], queryKeys.daySuggestions.all, ['calendarOutfits']],
    ],
    ['useAddItemImage', () => invalidatedKeys(useAddItemImage, { itemId: 'i1', file }), ITEM_ONLY],
    [
      'useDeleteItemImage',
      () => invalidatedKeys(useDeleteItemImage, { itemId: 'i1', imageId: 'm1' }),
      ITEM_ONLY,
    ],
    [
      'useSetPrimaryImage',
      () => invalidatedKeys(useSetPrimaryImage, { itemId: 'i1', imageId: 'm1' }),
      PHOTO_CHANGE,
    ],
    [
      'useLogWash',
      () => invalidatedKeys(useLogWash, { id: 'i1' }),
      [['items'], ['item', 'i1'], ['wash-history', 'i1'], ['outfits'], queryKeys.daySuggestions.all, ['calendarOutfits']],
    ],
    [
      'useRemoveBackground',
      () => invalidatedKeys(useRemoveBackground, { id: 'i1' }),
      [['items']],
    ],
    ['useRestoreOriginal', () => invalidatedKeys(useRestoreOriginal, 'i1'), PHOTO_CHANGE],
    [
      'useReplaceItemImage',
      () => invalidatedKeys(useReplaceItemImage, { itemId: 'i1', file }),
      PHOTO_CHANGE,
    ],
    [
      'useRotateImage',
      () => invalidatedKeys(useRotateImage, { id: 'i1', direction: 'cw' as const }),
      PHOTO_CHANGE,
    ],
    ['useAcceptOutfit', () => invalidatedKeys(useAcceptOutfit, 'o1'), OUTFIT_AND_LISTS],
    ['useRejectOutfit', () => invalidatedKeys(useRejectOutfit, 'o1'), OUTFIT_AND_LISTS],
    [
      'useSubmitFeedback',
      () => invalidatedKeys(useSubmitFeedback, { outfitId: 'o1', feedback: {} }),
      OUTFIT_AND_LISTS,
    ],
    [
      'useSubmitFeedback (worn)',
      () => invalidatedKeys(useSubmitFeedback, { outfitId: 'o1', feedback: { worn: true } }),
      [...OUTFIT_AND_LISTS, ...EVERY_ITEM_WEAR],
    ],
    [
      'useCreateStudioOutfit',
      () => invalidatedKeys(useCreateStudioOutfit, { items: ['i1'], occasion: 'casual' }),
      [['outfits'], ['analytics'], ['learning']],
    ],
    [
      'useCreateStudioOutfit (worn)',
      () =>
        invalidatedKeys(useCreateStudioOutfit, {
          items: ['i1'],
          occasion: 'casual',
          mark_worn: true,
        }),
      [['outfits'], ['analytics'], ['learning'], ['day-suggestions'], queryKeys.outfitWearHistory, ...EVERY_ITEM_WEAR],
    ],
    [
      'useCreateWoreInstead',
      () => invalidatedKeys(() => useCreateWoreInstead('o1'), { items: ['i1'] }),
      [
        ['outfits'],
        queryKeys.outfitWearHistory,
        ['outfit', 'o1'],
        ['pendingOutfits'],
        ['calendarOutfits'],
        ['analytics'],
        ['learning'],
        ...EVERY_ITEM_WEAR,
      ],
    ],
    [
      'useWearToday',
      () => {
        vi.mocked(api.post).mockResolvedValueOnce({ id: 'o2' })
        return invalidatedKeys(() => useWearToday('o1'), {})
      },
      [['outfit', 'o1'], ['outfit', 'o2'], ['outfits'], ['day-suggestions'], ['calendarOutfits'], queryKeys.outfitWearHistory, ...EVERY_ITEM_WEAR],
    ],
    [
      'usePatchOutfit',
      () => {
        vi.mocked(api.patch).mockResolvedValueOnce({ id: 'o1' })
        return invalidatedKeys(usePatchOutfit, { id: 'o1', payload: { name: 'New outfit name', items: ['i1', 'i2'] } })
      },
      [['outfit', 'o1'], ['outfits'], queryKeys.daySuggestions.all, queryKeys.outfitWearHistory, ['pairings']],
    ],
    [
      'usePatchOutfit (saved as another outfit)',
      () => {
        vi.mocked(api.patch).mockResolvedValueOnce({ id: 'o2' })
        return invalidatedKeys(usePatchOutfit, { id: 'o1', payload: { items: ['i1', 'i3'] } })
      },
      [['outfit', 'o1'], ['outfit', 'o2'], ['outfits'], queryKeys.daySuggestions.all, queryKeys.outfitWearHistory, ['pairings']],
    ],
    [
      'useDismissDaySuggestion',
      () => invalidatedKeys(useDismissDaySuggestion, { suggestionId: 's1', action: 'never' as const }),
      [queryKeys.daySuggestions.all, ['learning']],
    ],
    ['useDeleteOutfit', () => invalidatedKeys(useDeleteOutfit, 'o1'), OUTFIT_LISTS],
    ['useDeletePairing', () => invalidatedKeys(useDeletePairing, 'o1'), OUTFIT_AND_LISTS],
    [
      'useBulkCancelAnalysis',
      () => invalidatedKeys(useBulkCancelAnalysis, { item_ids: ['i1'] }),
      [['items'], ['tagging-progress']],
    ],
    [
      'useBulkDeleteOutfits',
      () => invalidatedKeys(useBulkDeleteOutfits, { outfit_ids: ['o1'] }),
      OUTFIT_LISTS,
    ],
  ])('%s invalidates the same keys', async (_name, run, expected) => {
    const { keys, historyInvalidated } = await run()
    expect(historyInvalidated).toBe(expected.includes(queryKeys.outfitWearHistory))
    expect(keys).toEqual(expected)
  })
})
