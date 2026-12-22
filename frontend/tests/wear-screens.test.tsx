import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { DayOutfits } from '@/components/day-outfits'
import { FeedbackDialog } from '@/components/feedback-dialog'
import { api } from '@/lib/api'
import { invalidateOutfitCaches } from '@/lib/hooks/cache-invalidation'
import { queryKeys } from '@/lib/hooks/query-keys'

vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock('@/lib/api', async (original) => ({
  ...await original<typeof import('@/lib/api')>(),
  api: { get: vi.fn(), post: vi.fn() },
}))
vi.mock('@/lib/hooks/use-user', () => ({
  useUserToday: () => () => '2026-10-24',
  useUserProfile: () => ({ data: { timezone: 'America/New_York' } }),
}))
vi.mock('@/lib/hooks/use-preferences', () => ({ usePreferences: () => ({ data: { default_occasion: 'casual' } }) }))
vi.mock('@/components/outfits/outfit-card', () => ({
  OutfitCard: ({ outfit }: { outfit: { name: string; items: { name: string }[] } }) => (
    <p>{outfit.name}: {outfit.items.map((item) => item.name).join(', ')}</p>
  ),
}))

const piece = (id: string) => ({ id, name: id, type: 'shirt', status: 'ready' })
const entry = (wear: string, day: string, pieces: string[]) => ({
  wear_id: wear,
  local_date: day,
  outfit: { id: 'look', name: wear, occasion: 'casual', status: 'accepted', items: pieces.map(piece) },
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
    return { outfits: [], total: 0, page: 1, has_more: false }
  })
  vi.mocked(api.post).mockResolvedValue({ id: 'look', learning_stale: false })
})

function show(element: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}>{element}</QueryClientProvider>)
}
const section = async (name: string) => (await screen.findByRole('heading', { name })).parentElement!

it('shows both wears of one outfit on a day, each with its own pieces and undo', async () => {
  wears = [entry('morning', '2026-10-24', ['shirt']), entry('evening', '2026-10-24', ['coat'])]
  show(<DayOutfits />)
  const worn = await section('worn')
  expect(within(worn).getByText('morning: shirt')).toBeVisible()
  expect(within(worn).getByText('evening: coat')).toBeVisible()
  fireEvent.click(within(worn).getAllByRole('button', { name: 'undo' })[1])
  await waitFor(() => expect(api.post).toHaveBeenCalledWith('/wears/evening/undo', {}))
})

it('still shows a past day of an outfit worn again later', async () => {
  wears = [entry('later', '2026-10-24', ['shirt']), entry('earlier', '2026-10-23', ['shirt', 'socks'])]
  show(<DayOutfits />)
  await section('worn')
  fireEvent.click(screen.getByRole('button', { name: 'previous' }))
  expect(await screen.findByText('earlier: shirt, socks')).toBeVisible()
  expect(screen.queryByText('later: shirt')).not.toBeInTheDocument()
})

it('logs a past card again with the pieces it shows', async () => {
  wears = [entry('earlier', '2026-10-20', ['shirt', 'socks'])]
  show(<DayOutfits />)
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
