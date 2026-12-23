import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { beforeEach, expect, it, vi } from 'vitest'
import OutfitDetailPage from '@/app/dashboard/outfits/[id]/page'
import { OutfitCard } from '@/components/outfits/outfit-card'
import type { Outfit } from '@/lib/hooks/use-outfits'

vi.mock('@/lib/hooks/use-history', async (original) => ({ ...await original<typeof import('@/lib/hooks/use-history')>(), useRateHistoryOutfit: () => ({ isPending: false, mutate: vi.fn(), mutateAsync: vi.fn() }) }))
vi.mock('@/lib/hooks/use-outfit-preview', () => ({ useOutfitPreview: () => ({ preview: null, draw: vi.fn() }) }))
vi.mock('@/lib/hooks/use-outfit-record', () => ({ useOutfitRecord: () => ({ data: null }) }))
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
const submitFeedback = vi.hoisted(() => vi.fn().mockResolvedValue({}))

vi.mock('@/lib/hooks/use-outfits', () => ({
  useOutfit: () => ({ data: outfit, isLoading: false }),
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

function choose(name: string) {
  fireEvent.keyDown(screen.getByRole('button', { name: 'More actions' }), { key: 'Enter' })
  fireEvent.click(screen.getByRole('menuitem', { name }))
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
  submitFeedback.mockClear()
})

it.each([null, '2026-10-05'])('opens note feedback for outfit dated %s', (scheduled) => {
  outfit.scheduled_for = scheduled
  renderOutfit()
  choose('Add note')
  expect(screen.getByRole('dialog')).toBeVisible()
  expect(screen.queryByText('Overall Rating')).not.toBeInTheDocument()
})

it.each([[null, 0], [4, 1]] as const)('marks the saved stars on the page for rating %s', (rating, pressed) => {
  outfit.feedback = wornOutfit('o1', '2026-10-05', rating).feedback
  renderOutfit()
  const stars = within(screen.getByRole('group', { name: 'Your rating' })).getAllByRole('button')
  expect(stars).toHaveLength(5)
  expect(stars.filter((star) => star.getAttribute('aria-pressed') === 'true')).toHaveLength(pressed)
})

it.each([[null, 'Rate'], [4, 'Change rating']] as const)('opens stars from a worn outfit card with rating %s', (rating, label) => {
  renderOutfit(<QueryClientProvider client={new QueryClient()}><OutfitCard outfit={wornOutfit('o1', '2026-10-05', rating)} showRating /></QueryClientProvider>)
  const action = screen.getByRole('button', { name: label })
  expect(action.closest('a')).toBeNull()
  fireEvent.click(action)
  expect(within(screen.getByRole('dialog')).getByRole('button', { name: 'Rate 5 stars' })).toBeVisible()
})

vi.mock('@/components/outfit-preview', () => ({ OutfitPreview: ({ children }: { children: React.ReactNode }) => children }))

it('sends a note from a worn outfit page to the outfit, starting empty and naming no wear', async () => {
  outfit.feedback = { worn_at: '2026-10-05', comment: 'what that wear said', rating: null } as Outfit['feedback']
  renderOutfit()
  choose('Add note')
  const field = within(screen.getByRole('dialog')).getByRole('textbox')
  expect(field).toHaveValue('')
  fireEvent.change(field, { target: { value: 'Runs warm' } })
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Submit' }))
  await waitFor(() => expect(submitFeedback).toHaveBeenCalledWith({ outfitId: 'o1', feedback: { comment: 'Runs warm' } }))
})

it('still offers Edit on a worn outfit', () => {
  outfit.feedback = { worn_at: '2026-10-05' } as Outfit['feedback']
  renderOutfit()
  fireEvent.keyDown(screen.getByRole('button', { name: 'More actions' }), { key: 'Enter' })
  expect(screen.getByRole('menuitem', { name: 'Edit' })).toHaveAttribute('href', '/dashboard/outfits/new?edit=o1')
})
