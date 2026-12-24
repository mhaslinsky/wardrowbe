import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import OutfitsPage from '@/app/dashboard/outfits/page'
import PairingsPage from '@/app/dashboard/pairings/page'
import { ItemDetailDialog } from '@/components/item-detail-dialog'
import MorePage from '@/app/dashboard/more/page'
import { PhoneNav } from '@/components/phone-nav'
import { TopNav } from '@/components/top-nav'
import { api } from '@/lib/api'
import type { Item } from '@/lib/types'
import { openItemMenu } from './item-menu'

const state = vi.hoisted(() => ({
  enabled: false,
  params: new URLSearchParams(),
  redirect: vi.fn(),
}))

vi.mock('@/lib/feature-switches', () => ({
  FAMILY_ENABLED: false,
  get PAIRINGS_ENABLED() {
    return state.enabled
  },
}))
vi.mock('next/navigation', () => ({
  redirect: state.redirect,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn(), back: vi.fn() }),
  usePathname: () => '/dashboard',
  useSearchParams: () => state.params,
}))
vi.mock('@/lib/api', () => ({
  api: { get: vi.fn(), post: vi.fn() },
  setAccessToken: vi.fn(),
  getAccessToken: () => null,
  API_BASE_PATH: '/api/v1',
  ApiError: class extends Error {},
}))
vi.mock('@/components/generate-pairings-dialog', () => ({ GeneratePairingsDialog: () => null }))
vi.mock('@/components/item-usage', () => ({ ItemUsage: () => null }))

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

const shirt = { id: 'shirt', name: 'Shirt', type: 'shirt', status: 'ready', tags: {} } as Item

beforeEach(() => {
  vi.mocked(api.get).mockResolvedValue({
    pairings: [],
    outfits: [],
    total: 0,
    page: 1,
    page_size: 20,
    has_more: false,
  })
})

afterEach(() => {
  state.enabled = false
  state.params = new URLSearchParams()
  state.redirect.mockReset()
  vi.mocked(api.get).mockReset()
})

describe.each([false, true])('with the Pairings switch %s', (enabled) => {
  const shown = enabled ? 1 : 0

  beforeEach(() => {
    state.enabled = enabled
  })

  it('lists Pairings on More, and in neither bar', () => {
    render(<><PhoneNav /><TopNav /></>)
    expect(screen.queryAllByRole('link', { name: 'pairings' })).toHaveLength(0)
    render(<MorePage />, { wrapper })
    expect(screen.queryAllByRole('link', { name: 'pairings' })).toHaveLength(shown)
  })

  it('offers matching outfits on an item', () => {
    render(<ItemDetailDialog item={shirt} open onOpenChange={() => {}} />, { wrapper })
    openItemMenu()
    expect(screen.queryAllByRole('menuitem', { name: 'titles.findMatchingOutfits' })).toHaveLength(shown)
  })

  it('offers Pairings under Filter on Outfits, also when the address asks for it', async () => {
    window.history.replaceState({}, '', '/dashboard/outfits?filter=pairings')
    render(<OutfitsPage />, { wrapper })

    fireEvent.click(screen.getByRole('button', { name: /^(filter|list\.filterCount)$/ }))
    expect(screen.queryAllByRole('button', { name: 'filters.pairings' })).toHaveLength(shown)
    await waitFor(() => expect(api.get).toHaveBeenCalled())
    const asked = vi.mocked(api.get).mock.calls.some(
      ([, options]) =>
        (options as { params?: Record<string, string> } | undefined)?.params?.is_pairing === 'true',
    )
    expect(asked).toBe(enabled)
  })

  it('serves the Pairings page or sends the visitor to Outfits', () => {
    render(<PairingsPage />, { wrapper })
    expect(state.redirect.mock.calls.slice(0, 1)).toEqual(enabled ? [] : [['/dashboard/outfits']])
  })
})
