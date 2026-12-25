import { LightboxProvider } from '@/lib/lightbox-context';
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { beforeEach, expect, it, vi } from 'vitest'
import { ApiError } from '@/lib/api'
import OutfitDetailPage from '@/app/dashboard/outfits/[id]/page'

const get = vi.hoisted(() => vi.fn())
const post = vi.hoisted(() => vi.fn())
const remove = vi.hoisted(() => vi.fn())
const route = vi.hoisted(() => ({ id: 'o1' }))
const replace = vi.hoisted(() => vi.fn())

vi.unmock('next-intl')
vi.mock('@/lib/api', async (original) => ({
  ...(await original<typeof import('@/lib/api')>()),
  api: { get, post, put: vi.fn(), patch: vi.fn(), delete: remove },
}))
vi.mock('next/navigation', () => ({
  useRouter: () => ({ replace, push: (path: string) => { route.id = path.split('/').pop()! } }),
  useParams: () => ({ id: route.id }),
}))
vi.mock('@/lib/hooks/use-outfit-preview', () => ({ useOutfitPreview: () => ({ preview: null, draw: vi.fn() }) }))
vi.mock('@/components/outfit-photo', () => ({ OutfitPhoto: () => null }))
vi.mock('@/components/outfit-preview', () => ({ OutfitPreview: ({ children }: { children: React.ReactNode }) => children }))
vi.mock('@/components/shared/lineage-card', () => ({ LineageCard: () => null }))
vi.mock('@/components/shared/clone-to-lookbook-dialog', () => ({ CloneToLookbookDialog: () => null }))
vi.mock('@/lib/hooks/use-user', () => ({ useUserToday: () => () => '2026-10-05' }))

const outfit = {
  id: 'o1', name: 'Look', occasion: 'casual', source: 'on_demand', scheduled_for: null,
  items: [{ id: 'socks', type: 'socks', name: 'Wool socks' }], feedback: null,
}
const wear = (id: string, day: string, photos: unknown[] = []) => ({
  id, local_date: day, note: null, modification_notes: null,
  items: [{ id: `${id}-item`, type: 'top', name: `Shirt ${id}`, thumbnail_url: null }], photos,
})
const emptyRecord = {
  id: 'o1', notes: null as string | null, rating: null as number | null, pieces: [] as unknown[],
  wears: [] as unknown[], ride_along_item_ids: [] as string[], photos: [], suggested_dates: [] as unknown[], similar: [] as unknown[],
}
let record = emptyRecord

function choose(name: string) {
  fireEvent.keyDown(screen.getByRole('button', { name: 'More actions' }), { key: 'Enter' })
  fireEvent.click(screen.getByRole('menuitem', { name }))
}

function renderPage(client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  const messages = Object.fromEntries(
    ['outfits', 'common', 'history', 'constants', 'suggest'].map((namespace) => [
      namespace,
      JSON.parse(readFileSync(resolve(__dirname, '..', 'messages', 'en', `${namespace}.json`), 'utf8')),
    ]),
  )
  const tree = () => (
    <NextIntlClientProvider locale="en" messages={messages}>
      <QueryClientProvider client={client}>
        <LightboxProvider><OutfitDetailPage /></LightboxProvider>
      </QueryClientProvider>
    </NextIntlClientProvider>
  )
  const view = render(tree())
  return { ...view, followRoute: () => view.rerender(tree()) }
}

beforeEach(() => {
  record = emptyRecord
  route.id = 'o1'
  remove.mockReset().mockResolvedValue({})
  post.mockReset().mockResolvedValue({})
  get.mockReset().mockImplementation(async (path: string) => {
    if (path === '/outfits/o1') return outfit
    if (path === '/outfit-records/o1') return record
    throw new Error(`Unexpected request ${path}`)
  })
})

it('lists both wears and the photo of a twice-worn outfit', async () => {
  record = {
    ...emptyRecord,
    wears: [
      wear('w2', '2026-10-04', [{ id: 'p1', urls: { image_url: '/photos/wear.jpg' } }]),
      wear('w1', '2026-10-01'),
    ],
  }
  renderPage()
  expect(await screen.findByText('Shirt w2')).toBeInTheDocument()
  expect(screen.getByText('Shirt w1')).toBeInTheDocument()
  expect(screen.getByRole('img', { name: 'Photo from Oct 4, 2026' })).toHaveAttribute('src', '/photos/wear.jpg')
})

it('saves a tapped star on the page and shows the new rating', async () => {
  const request = vi.fn(async () => {
    record = { ...emptyRecord, rating: 4 }
    return { ok: true }
  })
  vi.stubGlobal('fetch', request)
  renderPage()
  await screen.findByText('Not worn yet')
  fireEvent.click(screen.getByRole('button', { name: 'Rate 4 stars' }))
  await waitFor(() => expect(screen.getByRole('button', { name: 'Rate 4 stars' })).toHaveAttribute('aria-pressed', 'true'))
  expect(request).toHaveBeenCalledWith(
    expect.stringContaining('/outfits/o1/rating'),
    expect.objectContaining({ method: 'PUT', body: JSON.stringify({ rating: 4 }) }),
  )
  vi.unstubAllGlobals()
})

it('links a shoe-swap outfit as similar and marks the ride-along piece', async () => {
  record = {
    ...emptyRecord,
    ride_along_item_ids: ['socks'],
    pieces: [
      { id: 'sneakers', type: 'sneakers', name: 'White sneakers', counts: true },
      { id: 'socks', type: 'socks', name: 'Wool socks', counts: false },
    ],
    similar: [{
      id: 'o2', name: 'Boot day', rating: null, removed_item_ids: ['sneakers'],
      added_items: [{ id: 'boots', type: 'boots', name: 'Brown boots', thumbnail_url: null }],
    }],
  }
  renderPage()
  const link = await screen.findByRole('link', { name: /Boot day/ })
  expect(link).toHaveAttribute('href', '/dashboard/outfits/o2')
  expect(link).toHaveTextContent('+ Brown boots, − White sneakers')
  expect(screen.getByText('Rides along')).toBeInTheDocument()
})

it('shows no wears and the suggested dates of an unworn outfit', async () => {
  record = {
    ...emptyRecord,
    suggested_dates: [{ id: 's1', suggested_for: '2026-10-02', status: 'expired' }],
  }
  renderPage()
  expect(await screen.findByText('Not worn yet')).toBeInTheDocument()
  expect(screen.getByText('Oct 2, 2026')).toBeInTheDocument()
  expect(screen.getByText('Expired')).toBeInTheDocument()
})

it('shows the outfit notes and starts Add note empty', async () => {
  const withComment = { ...outfit, feedback: { comment: 'Earlier comment', worn_at: null } }
  get.mockImplementation(async (path: string) => (path === '/outfits/o1' ? withComment : record))
  record = { ...emptyRecord, notes: 'First line\nSecond line' }
  renderPage()
  expect(await screen.findByText(/First line/)).toHaveTextContent('First line Second line')
  choose('Add note')
  expect(screen.getByRole('textbox')).toHaveValue('')
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Third line' } })
  fireEvent.click(screen.getByRole('button', { name: 'Submit' }))
  await waitFor(() => expect(post).toHaveBeenCalledWith('/outfits/o1/feedback', { comment: 'Third line' }))
})

it('says so when the record cannot be loaded', async () => {
  get.mockImplementation(async (path: string) => {
    if (path === '/outfits/o1') return outfit
    throw new Error('boom')
  })
  renderPage()
  expect(await screen.findByRole('alert')).toHaveTextContent('Could not load outfit history')
})

it('lists the new wear after Wear on', async () => {
  post.mockImplementation(async () => {
    record = { ...emptyRecord, wears: [wear('new', '2026-10-05')] }
    return { id: 'o1' }
  })
  renderPage()
  await screen.findByText('Not worn yet')
  choose('Wear on…')
  fireEvent.click(screen.getByRole('button', { name: 'Log wear' }))
  expect(await screen.findByText('Shirt new')).toBeInTheDocument()
})

it('reloads a cached record when the page opens again', async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  const first = renderPage(client)
  await screen.findByText('Not worn yet')
  first.unmount()
  record = { ...emptyRecord, wears: [wear('elsewhere', '2026-10-05')] }
  renderPage(client)
  expect(await screen.findByText('Shirt elsewhere')).toBeInTheDocument()
})

it('lists the new wear on the copy that Wear on opens', async () => {
  get.mockImplementation(async (path: string) => {
    if (path === '/outfits/o1') return outfit
    if (path === '/outfits/o9') return { ...outfit, id: 'o9', scheduled_for: '2026-10-05' }
    // The copy answers with the record it belongs to.
    if (path === '/outfit-records/o1' || path === '/outfit-records/o9') return record
    throw new Error(`Unexpected request ${path}`)
  })
  post.mockImplementation(async () => {
    record = { ...emptyRecord, wears: [wear('new', '2026-10-05')] }
    return { id: 'o9' }
  })
  const view = renderPage()
  await screen.findByText('Not worn yet')
  choose('Wear on…')
  fireEvent.click(screen.getByRole('button', { name: 'Log wear' }))
  await waitFor(() => expect(route.id).toBe('o9'))
  view.followRoute()
  expect(await screen.findByText('Shirt new')).toBeInTheDocument()
  expect(screen.getByText('Wool socks')).toBeInTheDocument()
})

it('shows a selfie look photo once', async () => {
  const url = '/photos/selfie.jpg'
  get.mockImplementation(async (path: string) => {
    if (path === '/outfits/o1') return { ...outfit, selfie_photo: { image_url: url }, card_image_url: url }
    return record
  })
  record = {
    ...emptyRecord,
    wears: [wear('w1', '2026-10-01', [{ id: 'p1', urls: { image_url: url } }])],
  }
  renderPage()
  await screen.findByText('Shirt w1')
  const pictures = Array.from(document.querySelectorAll('img')).filter((image) => image.getAttribute('src')?.includes('selfie'))
  expect(pictures).toHaveLength(1)
  expect(screen.queryByRole('img', { name: 'Photo from Oct 1, 2026' })).not.toBeInTheDocument()
})

it('keeps the photo under its day when the list card uses the drawn picture', async () => {
  const url = '/photos/selfie.jpg'
  get.mockImplementation(async (path: string) => {
    if (path === '/outfits/o1') {
      return { ...outfit, selfie_photo: { image_url: url }, card_image_url: '/photos/preview.jpg', card_image_choice: 'preview' }
    }
    return record
  })
  record = { ...emptyRecord, wears: [wear('w1', '2026-10-01', [{ id: 'p1', urls: { image_url: url } }])] }
  renderPage()
  await screen.findByText('Shirt w1')
  expect(screen.getByRole('img', { name: 'Photo of me wearing it' })).toHaveAttribute('src', url)
  expect(screen.getByRole('img', { name: 'Photo from Oct 1, 2026' })).toHaveAttribute('src', url)
})

it('removes a photo listed under a wear', async () => {
  record = { ...emptyRecord, wears: [wear('w1', '2026-10-01', [{ id: 'p1', urls: { image_url: '/photos/wear.jpg' } }])] }
  remove.mockImplementation(async () => {
    record = { ...emptyRecord, wears: [wear('w1', '2026-10-01')] }
  })
  renderPage()
  fireEvent.click(await screen.findByRole('button', { name: 'Delete photo' }))
  await waitFor(() => expect(screen.queryByRole('img', { name: 'Photo from Oct 1, 2026' })).not.toBeInTheDocument())
  expect(remove).toHaveBeenCalledWith('/outfits/o1/photo?photo_id=p1')
})

const conflict = (error_code: string, detail = {}) => new ApiError('Refused', 409, { detail: { error_code, ...detail } })

it('undoes one wear from its row after asking about the laundry', async () => {
  record = { ...emptyRecord, wears: [wear('w2', '2026-10-04'), wear('w1', '2026-10-01')] }
  post.mockRejectedValueOnce(conflict('WASH_SINCE_WEAR', { items: [{ id: 'shirt', name: 'Blue shirt', washed_at: '2026-10-02' }] }))
  renderPage()
  fireEvent.click(await screen.findByRole('button', { name: 'Undo wear on Oct 1, 2026' }))
  expect(await screen.findByRole('checkbox', { name: 'Blue shirt' })).toBeChecked()
  post.mockImplementation(async () => {
    record = { ...emptyRecord, wears: [wear('w2', '2026-10-04')] }
    return { learning_stale: false }
  })
  fireEvent.click(screen.getByRole('button', { name: 'Confirm' }))
  await waitFor(() => expect(screen.queryByText('Shirt w1')).not.toBeInTheDocument())
  expect(screen.queryByRole('checkbox', { name: 'Blue shirt' })).not.toBeInTheDocument()
  expect(screen.getByText('Shirt w2')).toBeInTheDocument()
  expect(post).toHaveBeenLastCalledWith('/wears/w1/undo', { washed_item_ids: ['shirt'] })
})

it('leads from the menu to the wears, only when there are some', async () => {
  record = { ...emptyRecord, wears: [wear('w1', '2026-10-01')] }
  const scroll = vi.fn()
  Element.prototype.scrollIntoView = scroll
  renderPage()
  await screen.findByText('Shirt w1')
  choose('Undo a wear')
  await waitFor(() => expect(scroll).toHaveBeenCalled())
  expect(document.activeElement).toBe(scroll.mock.contexts[0])
  expect((scroll.mock.contexts[0] as Element)).toContainElement(screen.getByRole('button', { name: 'Undo wear on Oct 1, 2026' }))
  record = emptyRecord
  fireEvent.click(screen.getByRole('button', { name: 'Undo wear on Oct 1, 2026' }))
  await screen.findByText('Not worn yet')
  fireEvent.keyDown(screen.getByRole('button', { name: 'More actions' }), { key: 'Enter' })
  expect(screen.queryByRole('menuitem', { name: 'Undo a wear' })).not.toBeInTheDocument()
})

it.each([
  ['worn', [wear('w2', '2026-10-04'), wear('w1', '2026-10-01')], 'You wore it 2 times. Deleting it also undoes its wears.', '/outfits/o1?undo_wears=true'],
  ['unworn', [], 'This cannot be undone.', '/outfits/o1'],
])('asks before it deletes a %s outfit', async (_case, wears, words, address) => {
  record = { ...emptyRecord, wears }
  renderPage()
  await screen.findByRole('button', { name: 'Wear today' })
  await waitFor(() => expect(screen.queryAllByText(/^Shirt/)).toHaveLength(wears.length))
  choose('Delete')
  expect(await screen.findByRole('alertdialog')).toHaveTextContent(words)
  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
  expect(remove).not.toHaveBeenCalled()
  choose('Delete')
  fireEvent.click(await screen.findByRole('button', { name: 'Yes, delete' }))
  await waitFor(() => expect(route.id).toBe('outfits'))
  expect(remove).toHaveBeenCalledExactlyOnceWith(address)
})

it('asks again with the new count when the outfit was worn meanwhile', async () => {
  renderPage()
  await screen.findByText('Not worn yet')
  choose('Delete')
  remove.mockImplementationOnce(async () => {
    record = { ...emptyRecord, wears: [wear('w1', '2026-10-05')] }
    throw conflict('OUTFIT_HAS_WEARS')
  })
  fireEvent.click(await screen.findByRole('button', { name: 'Yes, delete' }))
  await waitFor(() => expect(screen.getByRole('alertdialog')).toHaveTextContent('You wore it 1 time.'))
  expect(route.id).toBe('o1')
  fireEvent.click(screen.getByRole('button', { name: 'Yes, delete' }))
  await waitFor(() => expect(remove).toHaveBeenLastCalledWith('/outfits/o1?undo_wears=true'))
})

it('marks the swapped ride-along piece of a copy', async () => {
  record = { ...emptyRecord, ride_along_item_ids: ['socks'], pieces: [] }
  renderPage()
  expect(await screen.findByText('Rides along')).toBeInTheDocument()
})

it('disables Delete photo while it runs and then refreshes every outfit', async () => {
  record = { ...emptyRecord, wears: [wear('w1', '2026-10-01', [{ id: 'p1', urls: { image_url: '/photos/wear.jpg' } }])] }
  let finish = () => {}
  remove.mockImplementation(() => new Promise<void>((resolve) => { finish = resolve }))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  renderPage(client)
  const button = await screen.findByRole('button', { name: 'Delete photo' })
  fireEvent.click(button)
  expect(button).toBeDisabled()
  finish()
  await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ['outfit'] }))
})

it('uses the returned outfit ID for actions reached from a merged ID', async () => {
  route.id = 'old'
  const serve = get.getMockImplementation()!
  get.mockImplementation(async (path: string) => (path === '/outfits/old' ? outfit : serve(path)))
  post.mockResolvedValue(outfit)

  const view = renderPage()
  await screen.findByRole('button', { name: 'More actions' })
    choose('Wear on…')
  fireEvent.click(await screen.findByRole('button', { name: 'Log wear' }))

  await waitFor(() => expect(post).toHaveBeenCalled())
  expect(post.mock.calls[0][0]).toBe('/outfits/o1/wear-today')
  expect(get).not.toHaveBeenCalledWith('/outfit-records/old')
  expect(replace).toHaveBeenCalledWith('/dashboard/outfits/o1')
  view.unmount()
})

it.each([
  ['the same words as the name', 'Relaxed navy layers', '"Relaxed navy layers."', 0],
  ['the name in other letter case', 'Relaxed navy layers', '  “relaxed Navy Layers!” ', 0],
  ['words of its own', 'Relaxed navy layers', 'Navy keeps it calm', 1],
  ['a sign in front that the name lacks', '5 degree layers', '-5 degree layers', 1],
  ['a mark inside that the name lacks', 'Layer 15', 'Layer 1.5', 1],
])('shows a reasoning line with %s the right number of times', async (_case, name, reasoning, lines) => {
  get.mockImplementation(async (path: string) =>
    path === '/outfits/o1' ? { ...outfit, name, reasoning } : record)
  renderPage()
  expect(await screen.findByRole('heading', { name })).toBeInTheDocument()
  expect(screen.queryAllByText(reasoning.trim(), { selector: 'p' })).toHaveLength(lines)
})
