import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ItemUsage } from '@/components/item-usage'
import { api } from '@/lib/api'

vi.unmock('next-intl')
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  setAccessToken: vi.fn(),
}))

function catalog(namespace: string) {
  return JSON.parse(
    readFileSync(resolve(__dirname, '..', 'messages', 'en', `${namespace}.json`), 'utf8'),
  )
}
const usage = catalog('wardrobe').itemDetail.usage
const loadMore = catalog('common').loadMore

const shirt = {
  id: 'i1',
  type: 'shirt',
  name: 'Blue shirt',
  thumbnail_url: null,
  image_url: null,
}

function outfit(id: string, name: string | null, scheduled_for: string | null) {
  return {
    id,
    name,
    occasion: 'casual',
    scheduled_for,
    replaces_outfit_id: null,
    reasoning: null,
    highlights: null,
    items: [shirt],
  }
}

// A pairing that matched an existing outfit: its own ID differs from the outfit's.
function pairing(id: string, name: string | null, scheduled_for: string | null) {
  return { ...outfit(id, name, scheduled_for), outfit_id: `matched-${id}` }
}

function page<Entry>(key: string, entries: Entry[], pageNumber: number, total: number) {
  return {
    [key]: entries,
    total,
    page: pageNumber,
    page_size: 5,
    has_more: pageNumber * 5 < total,
  }
}

type Params = Record<string, string>
type Responses = {
  outfits: (params: Params) => unknown
  pairings: (params: Params) => unknown
}

function mockApi(responses: Responses) {
  vi.mocked(api.get).mockImplementation(async (url: string, options?: { params?: Params }) => {
    const params = options?.params ?? {}
    if (url === '/outfits') return responses.outfits(params)
    if (url === '/pairings') return responses.pairings(params)
    throw new Error(`unexpected GET ${url}`)
  })
}

function renderUsage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  const messages = Object.fromEntries(
    ['wardrobe', 'constants', 'common', 'outfits'].map((ns) => [ns, catalog(ns)]),
  )
  function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={client}>
        <NextIntlClientProvider locale="en" messages={messages} onError={() => {}}>
          {children}
        </NextIntlClientProvider>
      </QueryClientProvider>
    )
  }
  return render(<ItemUsage itemId="i1" />, { wrapper: Wrapper })
}

function callsTo(url: string): Params[] {
  return vi
    .mocked(api.get)
    .mock.calls.filter(([called]) => called === url)
    .map(([, options]) => (options as { params: Params }).params)
}

describe('ItemUsage', () => {
  beforeEach(() => {
    vi.mocked(api.get).mockReset()
  })

  it('asks only for owned outfits without pairings, and for pairings, both filtered by the item', async () => {
    mockApi({
      outfits: () => page('outfits', [], 1, 0),
      pairings: () => page('pairings', [], 1, 0),
    })

    renderUsage()

    await waitFor(() => expect(callsTo('/pairings')).toHaveLength(1))
    expect(callsTo('/outfits')[0]).toMatchObject({
      item_id: 'i1',
      is_pairing: 'false',
      owned_only: 'true',
    })
    expect(callsTo('/pairings')[0]).toMatchObject({ item_id: 'i1' })
  })

  it('lists each outfit and pairing with a link to its page', async () => {
    mockApi({
      outfits: () =>
        page(
          'outfits',
          [
            outfit('o1', 'Office look', '2026-12-01'),
            { ...outfit('o2', 'Weekend', null), saved_at: '2026-10-01' },
            // As after the cutover: no planned date, worn, never saved.
            { ...outfit('o3', 'Errands', null), feedback: { worn_at: '2026-09-14' } },
          ],
          1,
          3,
        ),
      pairings: () => page('pairings', [pairing('p1', null, '2026-12-02')], 1, 1),
    })

    renderUsage()

    const outfits = await screen.findByRole('list', {
      name: 'Outfits (3)',
    })
    expect(within(outfits).getByRole('link', { name: /Office look/ })).toHaveAttribute(
      'href',
      '/dashboard/outfits/o1',
    )
    expect(within(outfits).getByRole('link', { name: /Weekend/ })).toHaveAttribute(
      'href',
      '/dashboard/outfits/o2',
    )
    expect(within(outfits).getByText(usage.lookbook)).toBeInTheDocument()
    const errands = within(outfits).getByRole('link', { name: /Errands/ })
    expect(errands).toHaveTextContent(/Sep 14, 2026|9\/14\/2026/)
    expect(errands).not.toHaveTextContent(usage.lookbook)
    const pairings = screen.getByRole('list', {
      name: 'Pairings (1)',
    })
    expect(within(pairings).getAllByRole('link')).toHaveLength(1)
    expect(within(pairings).getByRole('link')).toHaveAttribute('href', '/dashboard/outfits/matched-p1')
    expect(screen.getByText('Outfits (3)')).toBeInTheDocument()
    expect(screen.getByText('Pairings (1)')).toBeInTheDocument()
  })

  it('says Lookbook for an undated outfit only when it was saved', async () => {
    mockApi({
      outfits: () =>
        page(
          'outfits',
          [
            { ...outfit('o1', 'Saved look', null), saved_at: '2026-12-01T00:00:00Z' },
            outfit('o2', 'Matched by a pairing', null),
          ],
          1,
          2,
        ),
      pairings: () => page('pairings', [], 1, 0),
    })

    renderUsage()

    const saved = await screen.findByRole('link', { name: /Saved look/ })
    expect(within(saved).getByText(usage.lookbook)).toBeInTheDocument()
    const unsaved = screen.getByRole('link', { name: /Matched by a pairing/ })
    expect(within(unsaved).queryByText(usage.lookbook)).not.toBeInTheDocument()
  })

  it('loads the next page of outfits on request', async () => {
    const first = Array.from({ length: 5 }, (_, index) =>
      outfit(`o${index}`, `Look ${index}`, '2026-12-01'),
    )
    mockApi({
      outfits: (params) =>
        params.page === '2'
          ? page('outfits', [outfit('o5', 'Look 5', '2026-12-01')], 2, 6)
          : page('outfits', first, 1, 6),
      pairings: () => page('pairings', [], 1, 0),
    })

    renderUsage()

    fireEvent.click(await screen.findByRole('button', { name: loadMore }))

    expect(await screen.findByRole('link', { name: /Look 5/ })).toBeInTheDocument()
    expect(callsTo('/outfits').map((params) => params.page)).toEqual(['1', '2'])
    expect(screen.queryByRole('button', { name: loadMore })).not.toBeInTheDocument()
  })

  it('says the item is in no outfit or pairing when both lists are empty', async () => {
    mockApi({
      outfits: () => page('outfits', [], 1, 0),
      pairings: () => page('pairings', [], 1, 0),
    })

    renderUsage()

    expect(await screen.findByText(usage.empty)).toBeInTheDocument()
    expect(screen.queryByRole('list')).not.toBeInTheDocument()
  })

  it('shows one list when the item is only in pairings', async () => {
    mockApi({
      outfits: () => page('outfits', [], 1, 0),
      pairings: () => page('pairings', [pairing('p1', 'Pair', '2026-12-02')], 1, 1),
    })

    renderUsage()

    expect(await screen.findByText('Pairings (1)')).toBeInTheDocument()
    expect(screen.queryByText(/Outfits \(/)).not.toBeInTheDocument()
    expect(screen.queryByText(usage.empty)).not.toBeInTheDocument()
  })

  it('reports a failed load instead of claiming the item is unused', async () => {
    mockApi({
      outfits: () => {
        throw new Error('boom')
      },
      pairings: () => page('pairings', [], 1, 0),
    })

    renderUsage()

    expect(await screen.findByText(usage.loadFailed)).toBeInTheDocument()
    expect(screen.queryByText(usage.empty)).not.toBeInTheDocument()
  })

  it('keeps the list that loaded when the other one fails', async () => {
    mockApi({
      outfits: () => {
        throw new Error('boom')
      },
      pairings: () => page('pairings', [pairing('p1', 'Pair', '2026-12-02')], 1, 1),
    })

    renderUsage()

    expect(await screen.findByText(usage.loadFailed)).toBeInTheDocument()
    expect(await screen.findByText('Pairings (1)')).toBeInTheDocument()
    expect(screen.getByRole('link')).toHaveAttribute(
      'href',
      '/dashboard/outfits/matched-p1',
    )
  })
})
