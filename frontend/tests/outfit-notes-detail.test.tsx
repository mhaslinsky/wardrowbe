import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { beforeEach, expect, it, vi } from 'vitest'
import OutfitDetailPage from '@/app/dashboard/outfits/[id]/page'
import { OutfitCard } from '@/components/outfits/outfit-card'
import type { Outfit } from '@/lib/hooks/use-outfits'

vi.mock('@/components/outfit-photo', () => ({ OutfitPhoto: () => null }))

vi.unmock('next-intl')

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn() }),
  useParams: () => ({ id: 'o1' }),
}))

const outfit = vi.hoisted(() => ({
  replaces_outfit_id: null as string | null,
  id: 'o1',
  scheduled_for: '2026-10-05' as string | null,
  source: 'on_demand',
  occasion: 'casual',
  name: 'Look' as string | null,
  items: [
    { id: 'shirt-1', name: 'Blue shirt', type: 'top' },
    { id: 'trousers-2', name: 'Black trousers', type: 'bottom' },
  ],
  feedback: null as Outfit['feedback'],
}))
const useWearInstances = vi.hoisted(() => vi.fn())
const submitFeedback = vi.hoisted(() => vi.fn().mockResolvedValue({}))

vi.mock('@/lib/hooks/use-outfits', () => ({
  useOutfit: () => ({ data: outfit, isLoading: false }),
  useOutfits: useWearInstances,
  useSubmitFeedback: () => ({ mutateAsync: submitFeedback, isPending: false }),
  useDeleteOutfit: () => ({ mutateAsync: vi.fn(), isPending: false }),
}))
vi.mock('@/lib/hooks/use-studio', () => ({
  useWearToday: () => ({ mutateAsync: vi.fn(), isPending: false }),
}))
vi.mock('@/lib/hooks/use-user', () => ({ useUserToday: () => () => '2026-10-05' }))
vi.mock('@/components/shared/lineage-card', () => ({ LineageCard: () => null }))
vi.mock('@/components/shared/clone-to-lookbook-dialog', () => ({
  CloneToLookbookDialog: () => null,
}))

function messages(locale: string, namespace: string) {
  return JSON.parse(
    readFileSync(resolve(__dirname, '..', 'messages', locale, `${namespace}.json`), 'utf8'),
  )
}

function renderOutfit(element = <OutfitDetailPage />) {
  const en = Object.fromEntries(['outfits', 'common', 'history', 'constants', 'suggest'].map(namespace => [namespace, messages('en', namespace)]))
  return render(<NextIntlClientProvider locale="en" messages={en}>{element}</NextIntlClientProvider>)
}

function wornOutfit(id: string, wornAt: string, rating: number | null): Outfit {
  return {
    ...outfit,
    id,
    scheduled_for: wornAt,
    feedback: {
      worn_at: wornAt,
      rating,
      comment: null,
      actually_worn: true,
      worn_with_modifications: false,
    },
  } as unknown as Outfit
}

beforeEach(() => {
  outfit.scheduled_for = '2026-10-05'
  outfit.feedback = null
  useWearInstances.mockReset().mockReturnValue({ data: undefined })
  submitFeedback.mockClear()
})

it.each([null, '2026-10-05'])('opens note feedback for outfit dated %s', (scheduled) => {
  outfit.scheduled_for = scheduled
  useWearInstances.mockReturnValue({ data: { outfits: [], total: 0 } })
  renderOutfit()
  expect(screen.queryByRole('button', { name: /^(Rate|Update)/ })).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Add note' }))
  expect(screen.getByRole('dialog')).toBeVisible()
  expect(screen.queryByText('Overall Rating')).not.toBeInTheDocument()
})

it.each([[null, 'Rate'], [4, 'Update']] as const)('opens stars for a worn outfit with rating %s', (rating, label) => {
  outfit.feedback = wornOutfit('o1', '2026-10-05', rating).feedback
  renderOutfit()
  fireEvent.click(screen.getByRole('button', { name: label }))
  expect(screen.getByText('Overall Rating')).toBeVisible()
})

it('rates the latest wear from a lookbook outfit and names its date', async () => {
  outfit.scheduled_for = null
  const latest = wornOutfit('latest', '2026-10-05', 4)
  const previous = wornOutfit('previous', '2026-10-04', null)
  useWearInstances.mockReturnValue({ data: { outfits: [latest, previous], total: 2 } })
  renderOutfit()
  expect(useWearInstances).toHaveBeenCalledWith({ cloned_from_outfit_id: 'o1', worn: true }, 1, 10)
  fireEvent.click(screen.getByRole('button', { name: /Update.*Oct 5, 2026/ }))
  expect(screen.getByText('Overall Rating')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Submit' }))
  await waitFor(() => expect(submitFeedback).toHaveBeenCalledWith({
    outfitId: latest.id,
    feedback: { rating: 4, comment: '' },
  }))
})

it.each([[null, 'Rate'], [4, 'Change rating']] as const)('opens stars from a worn outfit card with rating %s', (rating, label) => {
  renderOutfit(<QueryClientProvider client={new QueryClient()}><OutfitCard outfit={wornOutfit('o1', '2026-10-05', rating)} showRating /></QueryClientProvider>)
  const action = screen.getByRole('button', { name: label })
  expect(action.closest('a')).toBeNull()
  fireEvent.click(action)
  expect(within(screen.getByRole('dialog')).getByRole('button', { name: 'Rate 5 stars' })).toBeVisible()
})

vi.mock('@/components/outfit-preview', () => ({ OutfitPreview: ({ children }: { children: React.ReactNode }) => children }))
