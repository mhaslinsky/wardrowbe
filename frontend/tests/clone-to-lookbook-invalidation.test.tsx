import { act, renderHook } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import React from 'react'
import { expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import { queryKeys } from '@/lib/hooks/query-keys'
import { useCloneToLookbook } from '@/lib/hooks/use-studio'

vi.unmock('@/lib/hooks/use-studio')

it('refreshes the open outfit after saving it to the lookbook', async () => {
  vi.spyOn(api, 'post').mockResolvedValue({ id: 'o1' })
  const client = new QueryClient()
  client.setQueryData(queryKeys.outfit('o1'), { id: 'o1' })
  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  const { result } = renderHook(() => useCloneToLookbook('o1'), { wrapper })

  await act(() => result.current.mutateAsync({ name: 'Keeper' }))

  expect(client.getQueryState(queryKeys.outfit('o1'))?.isInvalidated).toBe(true)
})
