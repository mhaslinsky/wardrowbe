import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import SuggestPage from '@/app/dashboard/suggest/page'
import { api } from '@/lib/api'
import type { Outfit } from '@/lib/types'

vi.mock('@/lib/api', async (original) => ({
  ...await original<typeof import('@/lib/api')>(),
  api: { get: vi.fn(), post: vi.fn() },
}))
vi.mock('@/lib/hooks/use-user', () => ({
  useUserToday: () => () => '2026-10-24',
  useUserProfile: () => ({ data: { timezone: 'America/New_York' } }),
}))
vi.mock('@/lib/hooks/use-weather', () => ({ useWeather: () => ({ data: undefined }) }))
vi.mock('@/lib/hooks/use-preferences', () => ({ usePreferences: () => ({ data: { default_occasion: 'casual' } }) }))
// The day view shows the same suggestions; leaving it out keeps every control here unambiguous.
vi.mock('@/components/day-outfits', async (original) => ({
  ...await original<typeof import('@/components/day-outfits')>(),
  DayOutfits: ({ date, onDateChange }: { date: string; onDateChange: (date: string) => void }) => (
    <>
      <span onClick={() => onDateChange('2026-10-24')}>today</span>
      <span onClick={() => onDateChange('2026-10-25')}>tomorrow</span>
      <span>{date}</span>
    </>
  ),
}))
vi.mock('@/components/shared/item-picker', () => ({ ItemPicker: () => null }))
vi.mock('@/components/shared/occasion-chips', () => ({ OccasionChips: () => null }))
vi.mock('next/image', () => ({ default: () => null }))

const piece = (id: string) => ({ id, type: 'shirt', name: id })
const look = (id: string, pieceId: string) => ({
  id, occasion: 'casual', status: 'pending', source: 'on_demand', scheduled_for: '2026-10-24',
  items: [piece(pieceId)], feedback: null,
}) as unknown as Outfit
// Generated rows and suggestion records carry different outfit ids; only the pieces match.
const generated = [
  { ...look('row-1', 'blue'), suggestion_id: 'first' },
  { ...look('row-2', 'red'), suggestion_id: 'second' },
]
let open: string[]
let queryClient: QueryClient
const wrapper = ({ children }: { children: React.ReactNode }) => <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>

const record = (suggestionId: string, pieceId: string) => ({
  id: suggestionId, outfit_id: `record-${pieceId}`, status: 'suggested', occasion: 'casual',
  suggested_for: '2026-10-24', proposed_items: [{ item_id: pieceId, layer_type: null, position: 0 }],
  outfit: look(`record-${pieceId}`, pieceId), outfit_rating: null,
})

beforeEach(() => {
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  vi.clearAllMocks()
  open = []
  vi.mocked(api.get).mockImplementation(async (path) => {
    if (path === '/suggestions') return open.map((pieceId) => record(pieceId === 'blue' ? 'first' : 'second', pieceId))
    if (path === '/items/types') return []
    if (path === '/wears') return { wears: [], total: 0, page: 1, has_more: false }
    if (path.startsWith('/outfits/record-')) return look(path.slice('/outfits/'.length), path.slice('/outfits/record-'.length))
    if (path.startsWith('/outfit-records/')) return { rating: null }
    return { outfits: [], items: [], total: 0, has_more: false }
  })
  vi.mocked(api.post).mockImplementation(async (path) => {
    if (path === '/outfits/suggest-options') { open = ['blue', 'red']; return generated }
    if (path === '/suggestions/first/wear') { open = []; return { outfit_id: 'record-blue' } }
    if (path.startsWith('/suggestions/first/')) { open = ['red']; return {} }
    return {}
  })
})
afterEach(() => {
  cleanup()
  queryClient.clear()
})

async function click(name: string) {
  await act(async () => { fireEvent.click(screen.getByRole('button', { name })) })
}

async function generate() {
  render(<SuggestPage />, { wrapper })
  await click('getSuggestion')
  await screen.findByRole('button', { name: 'wore' })
}

const posted = () => vi.mocked(api.post).mock.calls.filter(([path]) => path !== '/outfits/suggest-options')

async function dismiss(action: 'notToday' | 'never', note?: string) {
  await click(action)
  if (note) fireEvent.change(screen.getByRole('textbox'), { target: { value: note } })
  await act(async () => {
    const confirm = screen.getAllByRole('button', { name: action }).at(-1)!
    fireEvent.click(confirm)
  })
}

it('Not today answers only that suggestion record', async () => {
  await generate()
  await dismiss('notToday')
  expect(posted()).toEqual([['/suggestions/first/not-today']])
})

it('Not today never answers a pairing with the same date and pieces', async () => {
  const fallback = vi.mocked(api.get).getMockImplementation()!
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    if (path !== '/suggestions') return fallback(path, options)
    return open.length ? [{ ...record('pairing', 'blue'), origin: 'pairing' }, record('first', 'blue')] : []
  })

  await generate()
  await dismiss('notToday')

  expect(posted()).toEqual([['/suggestions/first/not-today']])
})

it('Never posts to the suggestion with the typed note', async () => {
  await generate()
  await dismiss('never', 'too warm')
  expect(posted()).toEqual([['/suggestions/first/never', { comment: 'too warm' }]])
})

it('Save saves the generated outfit', async () => {
  await generate()
  await click('save')
  expect(posted()).toEqual([['/outfits/row-1/save']])
  expect(await screen.findByRole('button', { name: 'saved' })).toBeDisabled()
})

it('I wore this logs a wear on the suggestion and closes the results the day no longer has open', async () => {
  await generate()
  await click('wore')
  expect(posted()).toEqual([['/suggestions/first/wear', undefined]])
  await waitFor(() => expect(screen.getByRole('button', { name: 'getSuggestion' })).toBeVisible())
  expect(screen.queryByRole('button', { name: 'wore' })).toBeNull()
})

it('reads the day suggestions for the shown results, which marks them viewed', async () => {
  await generate()
  expect(api.get).toHaveBeenCalledWith('/suggestions', expect.objectContaining({ params: { date: '2026-10-24', with_outfits: 'true' } }))
})

it('hides a generated outfit that has no open suggestion', async () => {
  vi.mocked(api.post).mockImplementation(async () => { open = ['red']; return generated })
  await generate()
  expect(screen.queryByText('blue')).toBeNull()
  expect(screen.getByText('red')).toBeVisible()
})

it('says so when no generated outfit is still open', async () => {
  vi.mocked(api.post).mockImplementation(async () => generated)
  render(<SuggestPage />, { wrapper })
  await click('getSuggestion')
  expect(await screen.findByText('noOpenSuggestions')).toBeVisible()
})

it.each(['de', 'en', 'fr', 'it', 'ja', 'ko', 'zh-CN', 'zh-TW'])('%s carries the new strings', async (locale) => {
  const messages = (await import(`../messages/${locale}/suggest.json`)).default
  for (const key of ['saved', 'saveFailed', 'noOpenSuggestions']) expect(messages[key]).toBeTruthy()
})

it('does not pair a row with the same pieces open on another date', async () => {
  const get = vi.mocked(api.get).getMockImplementation()!
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    const date = (options as { params?: { date?: string } } | undefined)?.params?.date
    if (path === '/suggestions' && date === '2026-10-25') return [{ ...record('tomorrows', 'blue'), suggested_for: date }]
    return get(path, options)
  })
  await generate()
  await act(async () => { fireEvent.click(screen.getByText('tomorrow')) })
  await waitFor(() => expect(api.get).toHaveBeenCalledWith('/suggestions', expect.objectContaining({ params: { date: '2026-10-25', with_outfits: 'true' } })))
  await waitFor(() => expect(queryClient.isFetching()).toBe(0))
  expect(screen.queryByRole('button', { name: 'notToday' })).toBeNull()
  expect(posted()).toEqual([])
  await act(async () => { fireEvent.click(screen.getByText('today')) })
  expect(await screen.findByText('blue')).toBeVisible()
})

it('drops a card whose dismissal was refused because it is already answered', async () => {
  await generate()
  vi.mocked(api.post).mockImplementationOnce(async () => { open = ['red']; throw new Error('already answered') })
  await dismiss('notToday')
  await waitFor(() => expect(screen.queryByText('blue')).toBeNull())
  expect(screen.getByText('red')).toBeVisible()
})

it('generates again after the last open option is dismissed', async () => {
  vi.mocked(api.post).mockImplementation(async (path) => {
    if (path === '/outfits/suggest-options') { open = ['blue']; return generated }
    open = []
    return {}
  })
  await generate()
  await dismiss('notToday')
  await waitFor(() => expect(vi.mocked(api.post).mock.calls.filter(([path]) => path === '/outfits/suggest-options')).toHaveLength(2))
})

it('keeps two sock variants of one outfit apart: shown, compared, picked and skipped', async () => {
  const variants = ['blue', 'red'].map((sock, index) => ({ ...look('one-outfit', sock), suggestion_id: index ? 'second' : 'first' }))
  vi.mocked(api.post).mockImplementation(async (path) => {
    if (path === '/outfits/suggest-options') { open = ['blue', 'red']; return variants }
    return {}
  })
  const errors = vi.spyOn(console, 'error')
  await generate()
  await click('options.allOptions')
  expect(screen.getByText('blue')).toBeVisible()
  expect(screen.getByText('red')).toBeVisible()
  await click('options.singleView')
  await act(async () => { fireEvent.click(screen.getAllByRole('button', { name: /options\.optionNumber/ })[1]) })
  expect(screen.getByText('red')).toBeVisible()
  expect(screen.queryByText('blue')).toBeNull()
  await click('options.generateNew')
  expect(posted()).toEqual([['/suggestions/first/skip'], ['/suggestions/second/skip']])
  expect(errors.mock.calls.filter((call) => String(call[0]).includes('same key'))).toEqual([])
  errors.mockRestore()
})
