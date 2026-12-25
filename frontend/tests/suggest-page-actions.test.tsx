import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import SuggestPage from '@/app/dashboard/suggest/page'
import { api, ApiError } from '@/lib/api'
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
vi.mock('@/components/shared/item-picker', () => ({ ItemPicker: () => null }))
vi.mock('next/image', () => ({ default: () => null }))

const piece = (id: string) => ({ id, type: 'shirt', name: id })
const look = (id: string, pieceId: string) => ({
  id, occasion: 'casual', status: 'pending', source: 'on_demand', scheduled_for: '2026-10-24',
  name: pieceId, items: [piece(pieceId)], feedback: null,
}) as unknown as Outfit
const generated = [
  { ...look('row-1', 'blue'), suggestion_id: 'first' },
  { ...look('row-2', 'red'), suggestion_id: 'second' },
]
let open: string[]
let queryClient: QueryClient
const wrapper = ({ children }: { children: React.ReactNode }) => <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>

const record = (suggestionId: string, pieceId: string) => ({
  id: suggestionId, origin: 'on_demand', outfit_id: `record-${pieceId}`, status: 'suggested', occasion: 'casual',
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
  await waitFor(() => expect(screen.getAllByRole('button', { name })[0]).toBeEnabled())
  await act(async () => { fireEvent.click(screen.getAllByRole('button', { name })[0]) })
}

// Everything but wearing it is behind the first tile's More button.
async function openMore() {
  await click('more')
  return within(screen.getByRole('dialog'))
}

async function generate() {
  render(<SuggestPage />, { wrapper })
  await click('generate')
  await screen.findAllByRole('button', { name: 'wore' })
}

const posted = () => vi.mocked(api.post).mock.calls.filter(([path]) => path !== '/outfits/suggest-options')

async function dismiss(action: 'notToday' | 'never', note?: string) {
  fireEvent.click((await openMore()).getByRole('button', { name: action }))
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

it('Not today never answers an inspiration look with the same date and pieces', async () => {
  const fallback = vi.mocked(api.get).getMockImplementation()!
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    if (path !== '/suggestions') return fallback(path, options)
    return open.length ? [{ ...record('inspired', 'blue'), origin: 'inspiration' }, record('first', 'blue')] : []
  })

  await generate()
  fireEvent.click(screen.getAllByRole('button', { name: 'more' })[1])
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'notToday' }))
  await act(async () => { fireEvent.click(screen.getAllByRole('button', { name: 'notToday' }).at(-1)!) })

  expect(posted()).toEqual([['/suggestions/first/not-today']])
})

it('Never posts to the suggestion with the typed note', async () => {
  await generate()
  await dismiss('never', 'too warm')
  expect(posted()).toEqual([['/suggestions/first/never', { comment: 'too warm' }]])
})

it('Save saves the generated outfit', async () => {
  await generate()
  const sheet = await openMore()
  await act(async () => { fireEvent.click(sheet.getByRole('button', { name: 'save' })) })
  expect(posted()).toEqual([['/outfits/record-blue/save']])
  expect(await screen.findByRole('button', { name: 'saved' })).toBeDisabled()
})

it('I wore this logs a wear on the suggestion and closes the results the day no longer has open', async () => {
  await generate()
  await click('wore')
  expect(posted()).toEqual([['/suggestions/first/wear', undefined]])
  await waitFor(() => expect(screen.getByRole('button', { name: 'generate' })).toBeVisible())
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
  await click('generate')
  expect(await screen.findByText('noOpenSuggestions')).toBeVisible()
})

it.each(['de', 'en', 'fr', 'it', 'ja', 'ko', 'zh-CN', 'zh-TW'])('%s carries the new strings', async (locale) => {
  const messages = (await import(`../messages/${locale}/suggest.json`)).default
  for (const key of ['saved', 'saveFailed', 'noOpenSuggestions', 'nothingNew', 'aiOff', 'more']) expect(messages[key]).toBeTruthy()
})

it('does not pair a row with the same pieces open on another date', async () => {
  const get = vi.mocked(api.get).getMockImplementation()!
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    const date = (options as { params?: { date?: string } } | undefined)?.params?.date
    if (path === '/suggestions' && date === '2026-10-25') return [{ ...record('tomorrows', 'blue'), suggested_for: date }]
    return get(path, options)
  })
  await generate()
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'next' })) })
  await waitFor(() => expect(api.get).toHaveBeenCalledWith('/suggestions', expect.objectContaining({ params: { date: '2026-10-25', with_outfits: 'true' } })))
  await waitFor(() => expect(queryClient.isFetching()).toBe(0))
  expect(screen.queryByText('red')).toBeNull()
  expect(posted()).toEqual([])
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'showToday' })) })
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

it('keeps two sock variants of one outfit apart: shown, opened and passed over', async () => {
  const fallback = vi.mocked(api.get).getMockImplementation()!
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    if (path !== '/suggestions') return fallback(path, options)
    return open.map((sock) => ({ ...record(sock === 'blue' ? 'first' : 'second', sock), outfit_id: 'one-outfit', outfit: look('one-outfit', sock) }))
  })
  const errors = vi.spyOn(console, 'error')
  await generate()
  expect(screen.getByText('blue')).toBeVisible()
  expect(screen.getByText('red')).toBeVisible()
  fireEvent.click(screen.getAllByRole('button', { name: 'more' })[1])
  expect(within(screen.getByRole('dialog')).getByRole('link', { name: 'red' })).toBeVisible()
  expect(within(screen.getByRole('dialog')).queryByRole('link', { name: 'blue' })).toBeNull()
  await click('Close')
  await click('options.generateNew')
  expect(posted()).toEqual([['/suggestions/first/skip'], ['/suggestions/second/skip']])
  expect(errors.mock.calls.filter((call) => String(call[0]).includes('same key'))).toEqual([])
  errors.mockRestore()
})

const refuse = (status: number) => vi.mocked(api.post).mockImplementation(async (path) => {
  if (path === '/outfits/suggest-options') throw new ApiError('Refused', status, {})
  open = []
  return {}
})

it.each([[503, 'aiOff'], [400, 'generateFailed']])('says why no options came after a %s and keeps the outfits below', async (status, words) => {
  refuse(status)
  render(<SuggestPage />, { wrapper })
  await click('generate')
  expect(await screen.findByRole('alert')).toHaveTextContent(words)
  expect(screen.getByRole('region', { name: 'yours' })).toBeVisible()
})

it('drops what it passed over even when no new options come', async () => {
  await generate()
  refuse(503)
  await click('options.generateNew')
  await waitFor(() => expect(screen.queryByText('blue')).toBeNull())
  expect(screen.getByRole('alert')).toHaveTextContent('aiOff')
})

it('says when a request brought nothing new', async () => {
  open = ['blue']
  vi.mocked(api.post).mockResolvedValue([])
  render(<SuggestPage />, { wrapper })
  await screen.findByText('blue')
  await click('generate')
  expect(await screen.findByRole('alert')).toHaveTextContent('nothingNew')
})

it('never passes over a planned outfit', async () => {
  const fallback = vi.mocked(api.get).getMockImplementation()!
  vi.mocked(api.get).mockImplementation(async (path, options) =>
    path === '/suggestions' ? [{ ...record('plan', 'coat'), origin: 'manual' }, record('first', 'blue')] : fallback(path, options))
  render(<SuggestPage />, { wrapper })
  await screen.findByText('coat')
  await click('options.generateNew')
  expect(posted()).toEqual([['/suggestions/first/skip']])
})
