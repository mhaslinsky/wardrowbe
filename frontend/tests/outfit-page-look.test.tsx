import { LightboxProvider } from '@/lib/lightbox-context';
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { beforeEach, expect, it, vi } from 'vitest'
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
const ai = vi.hoisted(() => ({ preview: null as null | { image_url: string; medium_url: string }, drawing: false, draw: vi.fn() }))
vi.mock('@/lib/hooks/use-outfit-preview', () => ({ useOutfitPreview: () => ai }))
vi.mock('@/components/outfit-photo', () => ({ OutfitPhoto: () => null }))
vi.mock('@/components/outfit-preview', () => ({ OutfitPreview: () => null }))
vi.mock('@/components/shared/lineage-card', () => ({ LineageCard: () => null }))
vi.mock('@/components/shared/clone-to-lookbook-dialog', () => ({ CloneToLookbookDialog: () => null }))
const clock = vi.hoisted(() => ({ today: '2026-10-05' }))
vi.mock('@/lib/hooks/use-user', () => ({ useUserToday: () => () => clock.today }))

const base = {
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
let outfit: Record<string, unknown> = base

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
  outfit = base
  clock.today = '2026-10-05'
  ai.preview = null
  ai.drawing = false
  ai.draw.mockReset()
  route.id = 'o1'
  remove.mockReset().mockResolvedValue({})
  post.mockReset().mockResolvedValue({})
  get.mockReset().mockImplementation(async (path: string) => {
    if (path === '/outfits/o1') return outfit
    if (path === '/outfit-records/o1') return record
    throw new Error(`Unexpected request ${path}`)
  })
})

const photo = { image_url: '/photos/own.jpg', medium_url: '/photos/own_medium.jpg' }
const generated = { image_url: '/photos/ai.jpg', medium_url: '/photos/ai_medium.jpg' }
const hero = () => document.querySelector('[data-layout="picture-beside"] button img')
const piece = () => screen.getByRole('link', { name: /Wool socks/ })

it.each([
  ['the own photo over the AI picture', photo, generated, '/photos/own_medium.jpg'],
  ['the AI picture without an own photo', null, generated, '/photos/ai_medium.jpg'],
])('shows %s beside the pieces, with Edit at the thumb', async (_name, own, drawn, src) => {
  outfit = { ...base, selfie_photo: own }
  ai.preview = drawn
  renderPage()
  await screen.findByText('Not worn yet')
  expect(hero()).toHaveAttribute('src', src)
  expect(piece().closest('[data-layout="column"]')).not.toBeNull()
  expect(screen.getByRole('link', { name: 'Edit' })).toHaveAttribute('href', '/dashboard/outfits/new?edit=o1')
  expect(screen.queryByRole('button', { name: 'See it on me' })).not.toBeInTheDocument()
})

it('shows only the pieces with neither picture, and draws when asked', async () => {
  renderPage()
  await screen.findByText('Not worn yet')
  expect(hero()).toBeNull()
  expect(piece().closest('[data-layout="grid"]')).not.toBeNull()
  expect(ai.draw).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'See it on me' }))
  expect(ai.draw).toHaveBeenCalledTimes(1)
})

it('holds an empty frame beside the pieces while the first picture is drawn', async () => {
  ai.drawing = true
  renderPage()
  await screen.findByText('Not worn yet')
  expect(hero()).toBeNull()
  const beside = document.querySelector('[data-layout="picture-beside"]')
  expect(beside).toContainElement(screen.getByRole('status'))
  expect(beside).toContainElement(piece())
  expect(screen.getByRole('status')).toHaveTextContent('Drawing your pictureAbout a minute')
})

it('says over the AI picture that a new one is being drawn', async () => {
  ai.preview = generated
  ai.drawing = true
  renderPage()
  await screen.findByText('Not worn yet')
  expect(hero()).toHaveAttribute('src', '/photos/ai_medium.jpg')
  expect(document.querySelector('[data-layout="picture-beside"]')).toContainElement(screen.getByRole('status'))
})

it('leaves the own photo clear and gives the drawing a place of its own', async () => {
  outfit = { ...base, selfie_photo: photo }
  ai.drawing = true
  renderPage()
  await screen.findByText('Not worn yet')
  expect(document.querySelector('[data-layout="picture-beside"]')).not.toContainElement(screen.getByRole('status'))
})

it('still offers to draw from the menu when only the own photo exists', async () => {
  outfit = { ...base, selfie_photo: photo }
  renderPage()
  await screen.findByText('Not worn yet')
  choose('See it on me')
  expect(ai.draw).toHaveBeenCalledTimes(1)
})

it('dates an outfit worn several times by its last wear and names the others once', async () => {
  record = { ...emptyRecord, wears: [wear('w3', '2026-10-04'), wear('w2', '2026-10-01'), wear('w1', '2026-10-01')] }
  renderPage()
  expect(await screen.findByText('Sunday, Oct 4')).toBeInTheDocument()
  expect(screen.getByText('Also worn Oct 1')).toBeInTheDocument()
  expect(screen.queryByText('Not worn yet')).not.toBeInTheDocument()
})

it('keeps every action of the page within reach', async () => {
  renderPage()
  await screen.findByText('Not worn yet')
  expect(screen.getByRole('link', { name: 'History' })).toHaveAttribute('href', '/dashboard/history')
  expect(screen.getByRole('group', { name: 'Your rating' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Wear today' })).toBeEnabled()
  fireEvent.keyDown(screen.getByRole('button', { name: 'More actions' }), { key: 'Enter' })
  expect(screen.getAllByRole('menuitem').map((item) => item.textContent)).toEqual(
    ['Wear on…', 'Edit', 'New outfit from this', 'Add note', 'Save to Outfits', 'Back to Outfits', 'Delete'],
  )
})

it('clears a rating from the menu and shows the occasion without inner labels', async () => {
  record = { ...emptyRecord, rating: 2 }
  const request = vi.fn(async () => ({ ok: true }))
  vi.stubGlobal('fetch', request)
  renderPage()
  await screen.findByText('Not worn yet')
  expect(screen.getByText('Casual')).toBeInTheDocument()
  expect(screen.queryByText(/Saved outfit|Manual|On demand/)).not.toBeInTheDocument()
  choose('Clear rating')
  await waitFor(() => expect(request).toHaveBeenCalledWith(
    expect.stringContaining('/outfits/o1/rating'),
    expect.objectContaining({ method: 'PUT', body: JSON.stringify({ rating: null }) }),
  ))
  vi.unstubAllGlobals()
})

it('calls a watch strap a band', async () => {
  outfit = { ...base, items: [{ id: 'strap', type: 'accessories', subtype: 'watch', name: 'Navy strap' }] }
  renderPage()
  expect(await screen.findByText('Band')).toBeInTheDocument()
})

it('logs today from Wear today', async () => {
  post.mockResolvedValue({ id: 'o1' })
  renderPage()
  fireEvent.click(await screen.findByRole('button', { name: 'Wear today' }))
  await waitFor(() => expect(post).toHaveBeenCalledWith('/outfits/o1/wear-today', { scheduled_for: '2026-10-05' }))
})

it('offers a new outfit from this one, unless a piece is not bought', async () => {
  const view = renderPage()
  await screen.findByText('Not worn yet')
  fireEvent.keyDown(screen.getByRole('button', { name: 'More actions' }), { key: 'Enter' })
  expect(screen.getByRole('menuitem', { name: 'New outfit from this' })).toHaveAttribute('href', '/dashboard/outfits/new?from=o1')
  view.unmount()
  outfit = { ...base, unowned_item_ids: ['socks'] }
  renderPage()
  await screen.findByText('Not worn yet')
  fireEvent.keyDown(screen.getByRole('button', { name: 'More actions' }), { key: 'Enter' })
  expect(screen.getByRole('menuitem', { name: 'New outfit from this' })).toHaveAttribute('aria-disabled', 'true')
})

it('puts small pieces together after the main ones', async () => {
  outfit = { ...base, items: [{ id: 'belt', type: 'belt', name: 'Belt' }, { id: 'jeans', type: 'jeans', name: 'Jeans' }, ...base.items] }
  renderPage()
  await screen.findByText('Not worn yet')
  const links = screen.getAllByRole('link').filter((link) => link.getAttribute('href')?.startsWith('/dashboard/wardrobe'))
  expect(links.map((link) => link.getAttribute('href')!.split('=')[1])).toEqual(['jeans', 'belt', 'socks'])
})

// Each save stays open until the test answers it.
function heldRatingSaves() {
  const sent: (number | null)[] = []
  const answers: ((ok: boolean) => void)[] = []
  vi.stubGlobal('fetch', vi.fn((_url: string, init: { body: string }) => {
    sent.push(JSON.parse(init.body).rating)
    return new Promise((resolve) => answers.push((ok) => resolve({ ok })))
  }))
  return { sent, answer: (ok: boolean) => answers.shift()!(ok) }
}
const stars = (count: number) => screen.getByRole('button', { name: `Rate ${count} stars` })
const filled = () => screen.getAllByRole('button', { name: /^Rate \d/ }).filter((star) => star.querySelector('svg')!.classList.contains('fill-highlight')).length

it('keeps the stars usable and sends only the last tap, one save at a time', async () => {
  const saves = heldRatingSaves()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  renderPage(client)
  await screen.findByText('Not worn yet')
  fireEvent.click(stars(2))
  await waitFor(() => expect(saves.sent).toEqual([2]))
  expect(stars(3)).toBeEnabled()
  fireEvent.click(stars(3))
  fireEvent.click(stars(5))
  await waitFor(() => expect(filled()).toBe(5))
  expect(saves.sent).toEqual([2])
  record = { ...emptyRecord, rating: 2 }
  saves.answer(true)
  await waitFor(() => expect(saves.sent).toEqual([2, 5]))
  record = { ...emptyRecord, rating: 5 }
  saves.answer(true)
  await waitFor(() => expect(client.isMutating()).toBe(0))
  expect(stars(5)).toHaveAttribute('aria-pressed', 'true')
  expect(saves.sent).toEqual([2, 5])
  vi.unstubAllGlobals()
})

it('keeps the last choice when the page is left and opened again during a save', async () => {
  const saves = heldRatingSaves()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const first = renderPage(client)
  await screen.findByText('Not worn yet')
  fireEvent.click(stars(2))
  await waitFor(() => expect(saves.sent).toEqual([2]))
  fireEvent.click(stars(5))
  await waitFor(() => expect(filled()).toBe(5))
  first.unmount()
  route.id = 'o2'
  get.mockImplementation(async (path: string) => {
    if (path === '/outfits/o1') return outfit
    if (path === '/outfits/o2') return { ...base, id: 'o2' }
    if (path === '/outfit-records/o1') return record
    if (path === '/outfit-records/o2') return { ...emptyRecord, id: 'o2' }
    throw new Error(`Unexpected request ${path}`)
  })
  const other = renderPage(client)
  await screen.findByText('Not worn yet')
  expect(filled()).toBe(0)
  other.unmount()
  route.id = 'o1'
  renderPage(client)
  await screen.findByText('Not worn yet')
  expect(filled()).toBe(5)
  fireEvent.click(stars(4))
  await waitFor(() => expect(filled()).toBe(4))
  expect(saves.sent).toEqual([2])
  saves.answer(true)
  // The replaced 5 is skipped, so 4 is what follows.
  await waitFor(() => expect(saves.sent).toEqual([2, 4]))
  record = { ...emptyRecord, rating: 4 }
  saves.answer(true)
  await waitFor(() => expect(client.isMutating()).toBe(0))
  expect(filled()).toBe(4)
  expect(saves.sent).toEqual([2, 4])
  vi.unstubAllGlobals()
})

it('goes back to the saved rating when a save fails, with the pointer still on the stars', async () => {
  record = { ...emptyRecord, rating: 2 }
  const saves = heldRatingSaves()
  renderPage()
  await screen.findByText('Not worn yet')
  fireEvent.mouseEnter(stars(5))
  fireEvent.click(stars(5))
  await waitFor(() => expect(saves.sent).toEqual([5]))
  expect(filled()).toBe(5)
  saves.answer(false)
  await waitFor(() => expect(filled()).toBe(2))
  vi.unstubAllGlobals()
})

it('logs the date of the tap when the day changed since the page was drawn', async () => {
  post.mockResolvedValue({ id: 'o1' })
  renderPage()
  const button = await screen.findByRole('button', { name: 'Wear today' })
  await screen.findByText('Not worn yet')
  clock.today = '2026-10-06'
  fireEvent.click(button)
  await waitFor(() => expect(post).toHaveBeenCalledWith('/outfits/o1/wear-today', { scheduled_for: '2026-10-06' }))
})

it('lets the menu scroll on a short screen', async () => {
  renderPage()
  await screen.findByText('Not worn yet')
  fireEvent.keyDown(screen.getByRole('button', { name: 'More actions' }), { key: 'Enter' })
  expect(screen.getByRole('menu')).toHaveClass('max-h-[var(--radix-dropdown-menu-content-available-height)]', 'overflow-y-auto')
})

it('keeps the piece column tall enough beside a very wide photo', async () => {
  outfit = { ...base, selfie_photo: photo }
  renderPage()
  await screen.findByText('Not worn yet')
  expect(document.querySelector('[data-layout="picture-beside"]')).toHaveClass('lg:min-h-64')
})

it('keeps every piece reachable when there are more than fit', async () => {
  outfit = { ...base, selfie_photo: photo, items: Array.from({ length: 12 }, (_, index) => ({ id: `top-${index}`, type: 'shirt', name: `Shirt ${index}` })) }
  renderPage()
  await screen.findByText('Not worn yet')
  const column = document.querySelector('[data-layout="column"]')!
  expect(column).toHaveClass('overflow-y-auto')
  expect(column.querySelectorAll('a[href^="/dashboard/wardrobe?item="]')).toHaveLength(12)
})
