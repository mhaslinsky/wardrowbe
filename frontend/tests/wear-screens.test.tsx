import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { DayScreen } from '@/components/look/day/day-screen'
import { FeedbackDialog } from '@/components/feedback-dialog'
import { api } from '@/lib/api'
import { invalidateOutfitCaches } from '@/lib/hooks/cache-invalidation'
import { queryKeys } from '@/lib/hooks/query-keys'

vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn() }), useSearchParams: () => new URLSearchParams() }))
vi.mock('@/lib/api', async (original) => ({
  ...await original<typeof import('@/lib/api')>(),
  api: { get: vi.fn(), post: vi.fn() },
}))
vi.mock('@/lib/hooks/use-user', () => ({
  useUserToday: () => () => '2026-10-24',
  useUserProfile: () => ({ data: { timezone: 'America/New_York' } }),
}))
vi.mock('@/lib/hooks/use-preferences', () => ({ usePreferences: () => ({ data: { default_occasion: 'casual' } }) }))

const piece = (id: string) => ({ id, name: id, type: 'shirt', status: 'ready', thumbnail_url: `/${id}.webp` })
const entry = (wear: string, day: string, pieces: string[], outfit = 'look') => ({
  wear_id: wear,
  local_date: day,
  outfit: { id: outfit, name: wear, occasion: 'casual', status: 'accepted', items: pieces.map(piece) },
})
let wears: ReturnType<typeof entry>[]

beforeEach(() => {
  vi.clearAllMocks()
  wears = []
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    if (path === '/wears') {
      const { date_from, date_to, before } = options!.params as Record<string, string>
      const found = wears.filter((wear) => before ? wear.local_date < before : wear.local_date >= date_from && wear.local_date <= date_to)
      return { wears: found, total: found.length, page: 1, has_more: false }
    }
    if (path === '/suggestions') return []
    if (path === '/weather/current') throw new Error('No location')
    return { outfits: [], total: 0, page: 1, has_more: false }
  })
  vi.mocked(api.post).mockResolvedValue({ id: 'look', learning_stale: false })
})

function show(element: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}>{element}</QueryClientProvider>)
}
const section = (name: string) => screen.findByRole('region', { name })
const row = (name: string) => screen.getByRole('link', { name }).closest('li')!
const pictures = (name: string) => Array.from(row(name).querySelectorAll('img'), (image) => image.getAttribute('src'))

it('shows both wears of a day, each with its own pieces and undo', async () => {
  wears = [entry('morning', '2026-10-24', ['shirt']), entry('evening', '2026-10-24', ['coat'], 'other')]
  show(<DayScreen />)
  const worn = await section('worn')
  expect(pictures('morning')).toEqual(['/shirt.webp'])
  expect(pictures('evening')).toEqual(['/coat.webp'])
  fireEvent.click(within(worn).getAllByRole('button', { name: 'undo' })[1])
  await waitFor(() => expect(api.post).toHaveBeenCalledWith('/wears/evening/undo', {}))
})

it('still shows a past day of an outfit worn again later', async () => {
  wears = [entry('later', '2026-10-24', ['shirt']), entry('earlier', '2026-10-23', ['shirt', 'socks'])]
  show(<DayScreen />)
  await section('worn')
  fireEvent.click(screen.getByRole('button', { name: 'previous' }))
  expect(await within(await section('worn')).findByRole('link', { name: 'earlier' })).toBeVisible()
  expect(screen.queryByText('later')).not.toBeInTheDocument()
})

it('logs a past card again with the pieces it shows', async () => {
  wears = [entry('earlier', '2026-10-20', ['shirt', 'socks'])]
  show(<DayScreen />)
  fireEvent.click(await screen.findByRole('button', { name: 'past' }))
  const past = await section('past')
  fireEvent.click(await within(past).findByRole('button', { name: 'wore' }))
  await waitFor(() => expect(api.post).toHaveBeenCalledWith('/outfits/look/wore', { date: '2026-10-24', item_ids: ['shirt', 'socks'] }))
})

it('sends the wear ID and starts from that wear’s note when the dialog is opened from a wear', async () => {
  show(<FeedbackDialog outfit={{ id: 'look', items: [], feedback: { rating: null, comment: 'Too warm' } }} wearId="wear-1" open noteOnly onClose={() => {}} />)
  expect(screen.getByRole('textbox')).toHaveValue('Too warm')
  fireEvent.click(screen.getByRole('button', { name: 'submit' }))
  await waitFor(() => expect(api.post).toHaveBeenCalledWith('/outfits/look/feedback', { wear_id: 'wear-1', comment: 'Too warm' }))
})

it('refreshes the wears and calendar suggestions whenever an outfit changes', () => {
  const client = new QueryClient()
  const keys = [
    queryKeys.wears.range('2026-10-01', '2026-10-31'),
    queryKeys.wears.before('2026-10-24'),
    queryKeys.daySuggestions.range('2026-10-01', '2026-10-31'),
  ]
  for (const key of keys) client.setQueryData(key, [])
  invalidateOutfitCaches(client, 'look')
  for (const key of keys) expect(client.getQueryState(key)?.isInvalidated).toBe(true)
})

it('replaces with the pieces that were suggested, which the outfit itself may not hold', async () => {
  wears = [entry('logged', '2026-10-24', ['coat'])]
  const get = vi.mocked(api.get).getMockImplementation()!
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    if (path === '/suggestions') return options!.params!.date_from
      ? [{ id: 'row', outfit_id: 'other', suggested_for: '2026-10-24', occasion: 'casual', status: 'skipped', origin: 'scheduled', proposed_items: [{ item_id: 'shirt', position: 0 }, { item_id: 'grey-socks', position: 1 }], outfit_rating: null, outfit: { id: 'other', name: 'Other look', occasion: 'casual', status: 'pending', items: [piece('shirt'), piece('grey-socks')] } }]
      : []
    if (path === '/items') return { items: [piece('shirt'), piece('grey-socks'), piece('socks')], total: 3, page: 1, has_more: false }
    return get(path, options)
  })
  show(<DayScreen />)
  fireEvent.click(await screen.findByRole('button', { name: 'replace' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Other look' }))
  // Through the suggestion, so a look worn as shown is not marked as modified.
  await waitFor(() => expect(api.post).toHaveBeenCalledWith('/suggestions/row/wear', undefined))
})

it('does not offer a suggestion that was swapped away', async () => {
  wears = [entry('logged', '2026-10-24', ['coat'])]
  const get = vi.mocked(api.get).getMockImplementation()!
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    if (path === '/suggestions') return options!.params!.date_from
      ? [{ id: 'row', outfit_id: 'other', suggested_for: '2026-10-24', occasion: 'casual', status: 'swapped', origin: 'scheduled', proposed_items: [{ item_id: 'shirt', position: 0 }], outfit_rating: null, outfit: { id: 'other', name: 'Other look', occasion: 'casual', status: 'pending', items: [piece('shirt')] } }]
      : []
    if (path === '/items') return { items: [piece('shirt')], total: 1, page: 1, has_more: false }
    return get(path, options)
  })
  show(<DayScreen />)
  fireEvent.click(await screen.findByRole('button', { name: 'replace' }))
  const picker = await screen.findByRole('dialog')
  expect(await within(picker).findByText('empty')).toBeVisible()
  expect(within(picker).queryByRole('button', { name: 'Other look' })).not.toBeInTheDocument()
})
