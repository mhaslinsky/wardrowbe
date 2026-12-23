import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { OutfitCard } from '@/components/outfits/outfit-card'
import { api } from '@/lib/api'
import { queryKeys } from '@/lib/hooks/query-keys'
import type { Outfit } from '@/lib/hooks/use-outfits'
import { toast } from 'sonner'

vi.unmock('next-intl')
vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }))
vi.mock('@/lib/hooks/use-user', () => ({ useUserToday: () => () => '2026-12-18' }))
vi.mock('@/lib/hooks/use-outfit-title', () => ({ useOutfitTitle: () => () => 'Blue look' }))
vi.mock('@/lib/hooks/use-translated-constants', () => ({
  useTypeLabel: () => (value: string) => value,
  useOccasionLabel: () => (value: string) => value,
}))

const LOCALES = ['de', 'en', 'fr', 'it', 'ja', 'ko', 'zh-CN', 'zh-TW']
const RATING_KEYS = ['rate', 'changeRating', 'clearRating', 'ratingError']

function messages(locale: string, namespace: string) {
  return JSON.parse(readFileSync(resolve(__dirname, '..', 'messages', locale, `${namespace}.json`), 'utf8'))
}

type CardOutfit = Parameters<typeof OutfitCard>[0]['outfit']

let record: CardOutfit
let requests: ReturnType<typeof vi.fn>

function unwornRecord(rating: number | null): CardOutfit {
  return {
    id: 'outfit-one', source: 'on_demand', occasion: 'casual', name: 'Blue look', scheduled_for: null,
    reasoning: null, highlights: null, card_image_url: null, unowned_item_ids: [], wear_count: 0,
    hidden_member_ids: [], items: [{ id: 'shirt', type: 'shirt', needs_wash: false }] as Outfit['items'],
    feedback: null, rating,
  }
}

function ListedCard() {
  const { data } = useQuery({
    queryKey: queryKeys.outfit('outfit-one'),
    queryFn: () => api.get<CardOutfit>('/outfit-records/outfit-one'),
  })
  return data ? <OutfitCard outfit={data} showRating /> : null
}

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const en = { outfits: messages('en', 'outfits'), common: messages('en', 'common'), suggest: messages('en', 'suggest') }
  return render(
    <NextIntlClientProvider locale="en" messages={en}>
      <QueryClientProvider client={client}><ListedCard /></QueryClientProvider>
    </NextIntlClientProvider>,
  )
}

beforeEach(() => {
  record = unwornRecord(null)
  requests = vi.fn(async (url: string, options: RequestInit = {}) => {
    if (url === '/api/v1/outfit-records/outfit-one') return Response.json(record)
    if (url === '/api/v1/outfits/outfit-one/rating' && options.method === 'PUT') {
      record = { ...record, rating: JSON.parse(String(options.body)).rating }
      return Response.json({ outfit_id: 'outfit-one', rating: record.rating, rated_at: null, never_at: null })
    }
    if (url === '/api/v1/outfits/outfit-one/feedback' && options.method === 'POST') return Response.json({ outfit_id: 'outfit-one' })
    throw new Error(`Unexpected request: ${url}`)
  })
  vi.stubGlobal('fetch', requests)
})

afterEach(() => vi.unstubAllGlobals())

const stars = () => screen.queryByRole('img', { name: /^Rated \d stars? out of/ })

describe('card Rate control', () => {
  it('shows Rate and no stars on a card for an unrated outfit', async () => {
    mount()
    const rate = await screen.findByRole('button', { name: 'Rate' })
    expect(rate.closest('a')).toBeNull()
    expect(stars()).toBeNull()
  })

  it('rates an unworn outfit from its card and the card shows the new rating', async () => {
    mount()
    fireEvent.click(await screen.findByRole('button', { name: 'Rate' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Rate 4 stars' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(requests).toHaveBeenCalledWith('/api/v1/outfits/outfit-one/rating', expect.objectContaining({
      method: 'PUT', body: JSON.stringify({ rating: 4 }),
    }))
    expect(await screen.findByRole('img', { name: 'Rated 4 stars out of 5' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Change rating' })).toBeInTheDocument()
  })

  const sent = (path: string) => requests.mock.calls.filter(([url, options]) => url.endsWith(path) && options?.method)
    .map(([, options]) => JSON.parse(String(options.body)))

  it('saves the stars and a comment together', async () => {
    mount()
    fireEvent.click(await screen.findByRole('button', { name: 'Rate' }))
    const dialog = within(screen.getByRole('dialog'))
    expect(dialog.getByRole('button', { name: 'Save' })).toBeDisabled()
    fireEvent.click(dialog.getByRole('button', { name: 'Rate 4 stars' }))
    expect(sent('/rating')).toEqual([])
    fireEvent.change(dialog.getByRole('textbox'), { target: { value: ' Felt great ' } })
    fireEvent.click(dialog.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(sent('/rating')).toEqual([{ rating: 4 }])
    expect(sent('/feedback')).toEqual([{ comment: 'Felt great' }])
  })

  it('saves a comment alone and leaves the rating', async () => {
    record = unwornRecord(3)
    mount()
    fireEvent.click(await screen.findByRole('button', { name: 'Change rating' }))
    const dialog = within(screen.getByRole('dialog'))
    fireEvent.change(dialog.getByRole('textbox'), { target: { value: 'Too warm' } })
    fireEvent.click(dialog.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(sent('/feedback')).toEqual([{ comment: 'Too warm' }])
    expect(sent('/rating')).toEqual([])
  })

  it('keeps the comment and sends no rating when the comment fails, then saves both', async () => {
    mount()
    fireEvent.click(await screen.findByRole('button', { name: 'Rate' }))
    const dialog = within(screen.getByRole('dialog'))
    fireEvent.click(dialog.getByRole('button', { name: 'Rate 4 stars' }))
    fireEvent.change(dialog.getByRole('textbox'), { target: { value: 'Felt great' } })
    const answer = requests.getMockImplementation() as (url: string, options?: RequestInit) => Promise<Response>
    requests.mockImplementation(async (url: string, options: RequestInit = {}) =>
      url.endsWith('/feedback') ? new Response(null, { status: 500 }) : answer(url, options))
    fireEvent.click(dialog.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(toast.error).toHaveBeenCalled())
    expect(dialog.getByRole('textbox')).toHaveValue('Felt great')
    expect(sent('/rating')).toEqual([])
    requests.mockImplementation(answer)
    fireEvent.click(dialog.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(sent('/rating')).toEqual([{ rating: 4 }])
  })

  it('clears the rating and keeps an unsaved comment', async () => {
    record = unwornRecord(3)
    mount()
    fireEvent.click(await screen.findByRole('button', { name: 'Change rating' }))
    const dialog = within(screen.getByRole('dialog'))
    fireEvent.change(dialog.getByRole('textbox'), { target: { value: 'Not sure' } })
    fireEvent.click(dialog.getByRole('button', { name: 'Clear rating' }))
    await waitFor(() => expect(sent('/rating')).toEqual([{ rating: null }]))
    expect(dialog.getByRole('textbox')).toHaveValue('Not sure')
    fireEvent.click(await dialog.findByRole('button', { name: 'Save' }))
    await waitFor(() => expect(sent('/feedback')).toEqual([{ comment: 'Not sure' }]))
    expect(sent('/rating')).toEqual([{ rating: null }])
  })

  it('changes a rating from the card', async () => {
    record = unwornRecord(2)
    mount()
    expect(await screen.findByRole('img', { name: 'Rated 2 stars out of 5' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Change rating' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Rate 5 stars' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Save' }))
    expect(await screen.findByRole('img', { name: 'Rated 5 stars out of 5' })).toBeInTheDocument()
  })

  it('clears a rating from the card and removes the stars', async () => {
    record = unwornRecord(3)
    mount()
    expect(await screen.findByRole('img', { name: 'Rated 3 stars out of 5' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Change rating' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Clear rating' }))
    expect(await screen.findByRole('button', { name: 'Rate' })).toBeInTheDocument()
    expect(requests).toHaveBeenCalledWith('/api/v1/outfits/outfit-one/rating', expect.objectContaining({
      body: JSON.stringify({ rating: null }),
    }))
    expect(stars()).toBeNull()
  })

  it('keeps the dialog open and leaves the rating when the save fails', async () => {
    requests.mockImplementation(async (url: string, options: RequestInit = {}) => {
      if (options.method === 'PUT') return new Response(null, { status: 500 })
      if (url === '/api/v1/outfit-records/outfit-one') return Response.json(record)
      throw new Error(`Unexpected request: ${url}`)
    })
    mount()
    fireEvent.click(await screen.findByRole('button', { name: 'Rate' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Rate 4 stars' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Could not save rating'))
    expect(within(screen.getByRole('dialog')).getByRole('button', { name: 'Rate 4 stars' })).toBeEnabled()
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(stars()).toBeNull()
  })

  it('reads the rating from feedback when the payload has no outfit rating', () => {
    const legacy = { ...unwornRecord(null), rating: undefined }
    const en = { outfits: messages('en', 'outfits'), common: messages('en', 'common') }
    render(
      <NextIntlClientProvider locale="en" messages={en}>
        <OutfitCard outfit={{ ...legacy, feedback: { worn_at: '2026-12-17', rating: 3, comment: null } } as CardOutfit} showRating />
      </NextIntlClientProvider>,
    )
    expect(screen.getByRole('img', { name: 'Rated 3 stars out of 5' })).toBeInTheDocument()
  })

  it('hides the control in select mode', () => {
    const en = { outfits: messages('en', 'outfits'), common: messages('en', 'common') }
    render(
      <NextIntlClientProvider locale="en" messages={en}>
        <OutfitCard outfit={unwornRecord(null)} selectMode showRating />
      </NextIntlClientProvider>,
    )
    expect(screen.queryByRole('button', { name: 'Rate' })).toBeNull()
  })

  it('hides the control on a card that does not ask for it', () => {
    const en = { outfits: messages('en', 'outfits'), common: messages('en', 'common') }
    render(
      <NextIntlClientProvider locale="en" messages={en}>
        <OutfitCard outfit={unwornRecord(4)} />
      </NextIntlClientProvider>,
    )
    expect(screen.queryByRole('button', { name: /Rate|Change rating/ })).toBeNull()
  })

  it('titles the dialog Change rating when the outfit has a rating', async () => {
    record = unwornRecord(2)
    mount()
    fireEvent.click(await screen.findByRole('button', { name: 'Change rating' }))
    expect(within(screen.getByRole('dialog')).getByRole('heading', { name: 'Change rating' })).toBeInTheDocument()
  })
})

describe('card rating strings', () => {
  it.each(LOCALES)('%s carries every card rating string', (locale) => {
    const cards = messages(locale, 'outfits').cards
    for (const key of RATING_KEYS) expect(typeof cards[key] === 'string' && cards[key].length > 0, key).toBe(true)
  })
})
