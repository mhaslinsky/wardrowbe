import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import { queryKeys } from '@/lib/hooks/query-keys'
import {
  useBulkRedrawPhotos,
  useLogWash,
  useLogWear,
  usePutInWash,
  useRotateImage,
  useUpdateItem,
} from '@/lib/hooks/use-items'
import { usePatchOutfit } from '@/lib/hooks/use-studio'

vi.mock('@/lib/api', async (original) => ({
  ...(await original<typeof import('@/lib/api')>()),
  api: { post: vi.fn(), patch: vi.fn() },
}))

const itemId = 'shirt'
const outfitId = 'outfit'

it.each([
  ['editing an item', function useAction() {
    const { mutateAsync } = useUpdateItem()
    return () => mutateAsync({ id: itemId, data: { name: 'Blue shirt' } })
  }],
  ['rotating an item photo', function useAction() {
    const { mutateAsync } = useRotateImage()
    return () => mutateAsync({ id: itemId, direction: 'cw' })
  }],
  ['redrawing photos in bulk', function useAction() {
    const { mutateAsync } = useBulkRedrawPhotos()
    return () => mutateAsync({ item_ids: [itemId], retry: false })
  }],
  ['editing an outfit', function useAction() {
    const { mutateAsync } = usePatchOutfit()
    return () => mutateAsync({ id: outfitId, payload: { name: 'Weekend outfit' } })
  }],
  ['logging an item wear', function useAction() {
    const { mutateAsync } = useLogWear()
    return () => mutateAsync({ id: itemId })
  }],
  ['putting an item in the wash', function useAction() {
    const { mutateAsync } = usePutInWash()
    return () => mutateAsync(itemId)
  }],
  ['marking an item washed', function useAction() {
    const { mutateAsync } = useLogWash()
    return () => mutateAsync({ id: itemId })
  }],
] as const)('invalidates both days after %s', async (_action, useAction) => {
  vi.mocked(api.post).mockImplementation(async (path) =>
    path === '/items/bulk/redraw-photo'
      ? { results: [{ id: itemId, status: 'queued' }], has_more: false }
      : { id: itemId },
  )
  vi.mocked(api.patch).mockResolvedValue({ id: itemId })
  const client = new QueryClient()
  const dayKeys = [
    queryKeys.daySuggestions.forDate('2026-12-18'),
    queryKeys.daySuggestions.forDate('2026-12-19'),
  ]
  for (const key of dayKeys) client.setQueryData(key, [])
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )

  const { result } = renderHook<() => Promise<unknown>, unknown>(useAction, { wrapper })
  await act(async () => { await result.current() })

  for (const key of dayKeys) expect(client.getQueryState(key)?.isInvalidated).toBe(true)
})
