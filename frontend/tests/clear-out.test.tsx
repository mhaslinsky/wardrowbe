import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { onlineManager, QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ClearOutPage from '@/app/dashboard/clear-out/page'
import { queryKeys } from '@/lib/hooks/query-keys'

const push = vi.hoisted(() => vi.fn())
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }) }))
vi.unmock('next-intl')

const NAMESPACES = ['common', 'nav', 'outfits', 'wardrobe', 'settings', 'constants']
const messages = Object.fromEntries(NAMESPACES.map((name) => [name, JSON.parse(readFileSync(resolve(process.cwd(), `messages/en/${name}.json`), 'utf8'))]))

const piece = (id: string, added = '2026-03-04') => ({
  item: { id, name: `Piece ${id}`, type: 'shirt', image_url: `/${id}.webp` }, added_on: added, turned_down: 7,
})
const server = {
  deck: { pieces: [piece('a'), piece('b')], total: 2, log_since: '2026-01-10' as string | null, days_logged: 40 },
  /** Statuses for the next saves, in order. */
  refuse: [] as number[],
  hold: null as Promise<void> | null,
  requests: [] as [string, string, unknown?][],
}
const saved = () => server.requests.filter(([method]) => method !== 'GET')
const reads = (path: string) => server.requests.filter(([method, address]) => method === 'GET' && address === path).length

afterEach(() => {
  vi.restoreAllMocks()
  onlineManager.setOnline(true)
})
beforeEach(() => {
  push.mockReset()
  Object.assign(server, { deck: { pieces: [piece('a'), piece('b')], total: 2, log_since: '2026-01-10', days_logged: 40 }, refuse: [], hold: null, requests: [] })
  vi.mocked(fetch).mockReset().mockImplementation(async (address, options) => {
    const path = String(address).replace('/api/v1', '')
    const method = options?.method ?? 'GET'
    server.requests.push(options?.body ? [method, path, JSON.parse(String(options.body))] : [method, path])
    if (method === 'GET') return Response.json(path === '/clear-out' ? server.deck : {})
    await server.hold
    const refused = server.refuse.shift()
    if (refused) return Response.json({ detail: 'Refused' }, { status: refused })
    return method === 'DELETE' ? new Response(null, { status: 204 }) : Response.json({})
  })
})

function Lists() {
  useQuery({ queryKey: queryKeys.items.all, queryFn: () => fetch('/api/v1/items').then((response) => response.json()), staleTime: Infinity })
  return null
}
function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return { client, ...render(
    <NextIntlClientProvider locale="en" timeZone="UTC" messages={messages}>
      <QueryClientProvider client={client}><ClearOutPage /><Lists /></QueryClientProvider>
    </NextIntlClientProvider>,
  ) }
}
const card = (id: string) => screen.findByRole('region', { name: `Piece ${id}` })
const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }))
const buttons = () => screen.getAllByRole('button').map((button) => button.textContent)
const drag = (picture: HTMLElement, distance: number) => {
  const at = (clientX: number) => ({ pointerId: 1, isPrimary: true, button: 0, clientX })
  fireEvent.pointerDown(picture, at(200))
  fireEvent.pointerMove(picture, at(200 + distance))
  fireEvent.pointerUp(picture, at(200 + distance))
}

describe('each way to an answer', () => {
  const says: Record<string, (picture: HTMLElement) => void> = {
    Keep: () => press('Keep'),
    'a right flick': (picture) => drag(picture, 120),
    'the right arrow': (picture) => fireEvent.keyDown(picture, { key: 'ArrowRight' }),
  }
  it.each(Object.keys(says))('keeps the piece by %s', async (way) => {
    show()
    says[way](await card('a'))
    await card('b')
    expect(saved()).toEqual([['PUT', '/clear-out/a', { outcome: 'keep' }]])
  })

  const refuses: Record<string, (picture: HTMLElement) => void> = {
    No: () => press('No'),
    'a left flick': (picture) => drag(picture, -120),
    'the left arrow': (picture) => fireEvent.keyDown(picture, { key: 'ArrowLeft' }),
  }
  it.each(Object.keys(refuses))('asks why after %s, and saves nothing yet', async (way) => {
    show()
    refuses[way](await card('a'))
    const why = screen.getByRole('group', { name: 'Why not?' })
    expect(within(why).getAllByRole('button').map((button) => button.textContent)).toEqual(['I wear it', 'Saving it', "Doesn't fit", 'Not my style'])
    expect(why).toHaveFocus()
    expect(saved()).toEqual([])
  })

  it.each([
    [['I wear it'], { outcome: 'not_logged' }, 'Saved'],
    [['Saving it'], { outcome: 'saving' }, 'Saved'],
    [["Doesn't fit", 'Sell'], { outcome: 'sell', reason: 'doesnt_fit' }, 'Archived'],
    [["Doesn't fit", 'Donate'], { outcome: 'donate', reason: 'doesnt_fit' }, 'Archived'],
    [["Doesn't fit", 'Keep'], { outcome: 'keep', reason: 'doesnt_fit' }, 'Saved'],
    [['Not my style', 'Sell'], { outcome: 'sell', reason: 'not_my_style' }, 'Archived'],
    [['Not my style', 'Donate'], { outcome: 'donate', reason: 'not_my_style' }, 'Archived'],
    [['Not my style', 'Keep'], { outcome: 'keep', reason: 'not_my_style' }, 'Saved'],
  ])('saves No, %j as %j', async (path, body, notice) => {
    show()
    await card('a')
    press('No')
    path.forEach(press)
    const following = await card('b')
    expect(saved()).toEqual([['PUT', '/clear-out/a', body]])
    expect(screen.getByRole('status')).toHaveTextContent(notice)
    await waitFor(() => expect(following).toHaveFocus())
  })

  it('saves Wear it more and opens the suggestions with the piece', async () => {
    show()
    await card('a')
    press('Wear it more')
    await waitFor(() => expect(push).toHaveBeenCalledWith('/dashboard/suggest?item=a'))
    expect(saved()).toEqual([['PUT', '/clear-out/a', { outcome: 'wear_more' }]])
  })
  it('opens nothing when the page was left before the save ended', async () => {
    let release = () => {}
    server.hold = new Promise((done) => { release = done })
    const { client, unmount } = show()
    await card('a')
    press('Wear it more')
    await waitFor(() => expect(saved()).toHaveLength(1))
    unmount()
    release()
    await waitFor(() => expect(client.isMutating()).toBe(0))
    expect(push).not.toHaveBeenCalled()
  })
})

it('steps back from each question', async () => {
  show()
  await card('a')
  press('No')
  press('Not my style')
  expect(buttons()).toEqual(['Sell', 'Donate', 'Keep', 'Back'])
  press('Back')
  expect(screen.getByRole('group', { name: 'Why not?' })).toHaveFocus()
  press('Back')
  expect(await card('a')).toHaveFocus()
  expect(buttons()).toEqual(['Wear it more', 'No', 'Keep'])
  expect(saved()).toEqual([])
})
describe.each(['touch', 'mouse'])('a second tap by %s', (pointerType) => {
  let clock = 0
  beforeEach(() => {
    clock = 10_000
    vi.spyOn(performance, 'now').mockImplementation(() => clock)
  })
  const down = (name: string) => fireEvent.pointerDown(screen.getByRole('button', { name }), { pointerType, isPrimary: true, button: 0 })
  const up = (name: string) => {
    const button = screen.getByRole('button', { name })
    fireEvent.pointerUp(button, { pointerType, isPrimary: true, button: 0 })
    // The browser sends the click to what is there after the lift.
    const target = button.isConnected ? button : screen.queryByRole('button', { name })
    if (target) fireEvent.click(target, { detail: 1 })
  }
  const tap = (name: string) => { down(name); up(name) }
  const start = async () => {
    Object.assign(server.deck, { pieces: ['a', 'b', 'c'].map((id) => piece(id)), total: 3 })
    show()
    await card('a')
    clock += 1000
  }

  it.each([
    ['Keep on the card', ['Keep'], 'Keep'],
    ['Keep on the last question', ['No', "Doesn't fit", 'Keep'], 'Wear it more'],
  ])('answers no unseen piece after %s, when the save returns between the two', async (_name, path, under) => {
    await start()
    for (const name of path) {
      clock += 1000
      tap(name)
    }
    await card('b')
    await waitFor(() => expect(screen.getByRole('button', { name: under })).toBeEnabled())
    clock += 200
    tap(under)
    expect(screen.getByRole('button', { name: under })).toBeEnabled()
    expect(saved()).toHaveLength(1)
    expect(push).not.toHaveBeenCalled()
  })
  it('counts from when the next card appears, however long the save took', async () => {
    let release = () => {}
    server.hold = new Promise((done) => { release = done })
    await start()
    tap('Keep')
    clock += 2000
    release()
    await screen.findByRole('button', { name: 'Undo' })
    clock += 100
    tap('Keep')
    expect(screen.getByRole('button', { name: 'Keep' })).toBeEnabled()
    clock += 250
    tap('Keep')
    await card('c')
    expect(saved().map(([, path]) => path)).toEqual(['/clear-out/a', '/clear-out/b'])
  })
  it('drops a press that began before the next card appeared', async () => {
    let release = () => {}
    server.hold = new Promise((done) => { release = done })
    await start()
    tap('Keep')
    clock += 600
    down('Wear it more')
    clock += 50
    release()
    await screen.findByRole('button', { name: 'Undo' })
    clock += 50
    up('Wear it more')
    expect(saved()).toHaveLength(1)
    expect(screen.getByRole('button', { name: 'Wear it more' })).toBeEnabled()
  })
  it.each([['No', 'Saving it'], ["Doesn't fit", 'Sell']])('does not answer the question that %s has just brought', async (first, under) => {
    await start()
    if (first !== 'No') tap('No')
    clock += 1000
    tap(first)
    clock += 200
    tap(under)
    expect(saved()).toEqual([])
    expect(screen.getByRole('button', { name: under })).toBeEnabled()
    clock += 150
    tap(under)
    await card('b')
    expect(saved()).toHaveLength(1)
  })
})
it('takes keyboard answers one right after the other', async () => {
  show()
  await card('a')
  press('Keep')
  fireEvent.keyDown(await card('b'), { key: 'ArrowRight' })
  await waitFor(() => expect(saved()).toHaveLength(2))
})
it.each([['ArrowRight', 'b'], ['ArrowLeft', 'a']])('ignores the end of a drag whose card %s has answered', async (key, front) => {
  show()
  const picture = await card('a')
  const at = (clientX: number) => ({ pointerId: 1, isPrimary: true, button: 0, clientX })
  fireEvent.pointerDown(picture, at(100))
  fireEvent.pointerMove(picture, at(250))
  fireEvent.keyDown(picture, { key })
  const now = await card(front)
  if (key === 'ArrowRight') await screen.findByRole('button', { name: 'Undo' })
  const before = saved().length
  fireEvent.pointerUp(now, at(250))
  await waitFor(() => expect(screen.getAllByRole('button').every((button) => !(button as HTMLButtonElement).disabled)).toBe(true))
  expect(saved()).toHaveLength(before)
})
describe('offline', () => {
  const goOffline = () => {
    onlineManager.setOnline(false)
    vi.mocked(fetch).mockRejectedValue(new TypeError('Failed to fetch'))
  }
  it('fails an answer at once and keeps the card', async () => {
    const { client } = show()
    await card('a')
    goOffline()
    press('No')
    press("Doesn't fit")
    press('Sell')
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Could not save'))
    expect(screen.getByRole('button', { name: 'Sell' })).toBeEnabled()
    expect(client.isMutating()).toBe(0)
  })
  it('fails Undo at once and keeps it', async () => {
    show()
    await card('a')
    press('Keep')
    await card('b')
    goOffline()
    press('Undo')
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Could not save'))
    expect(screen.getByRole('button', { name: 'Undo' })).toBeEnabled()
  })
})
it('passes over a deleted piece on Undo and reaches the one before', async () => {
  show()
  await card('a')
  press('Keep')
  await card('b')
  press('Keep')
  await screen.findByText('That is all for now')
  server.refuse = [404]
  press('Undo')
  await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('No longer in your closet: Piece b'))
  press('Undo')
  await card('a')
  expect(saved().slice(2)).toEqual([['DELETE', '/clear-out/b'], ['DELETE', '/clear-out/a']])
})
it('takes one answer while a save runs', async () => {
  let release = () => {}
  server.hold = new Promise((done) => { release = done })
  show()
  const picture = await card('a')
  press('Keep')
  drag(picture, 120)
  for (const name of ['No', 'Keep', 'Wear it more']) expect(screen.getByRole('button', { name })).toBeDisabled()
  release()
  await screen.findByRole('button', { name: 'Undo' })
  expect(saved()).toHaveLength(1)
})
it('shows the same marks as Today while the picture leans', async () => {
  show()
  const picture = await card('a')
  const at = (clientX: number) => ({ pointerId: 1, isPrimary: true, button: 0, clientX })
  fireEvent.pointerDown(picture, at(200))
  fireEvent.pointerMove(picture, at(150))
  expect(picture.querySelector('[data-word="no"]')).not.toHaveClass('hidden')
  expect(picture.querySelector('[data-word="yes"]')).toHaveClass('hidden')
  fireEvent.pointerUp(picture, at(150))
  expect(screen.getByRole('button', { name: 'Wear it more' })).toBeInTheDocument()
})

it('brings the last card back with Undo', async () => {
  show()
  await card('a')
  press('Keep')
  await card('b')
  press('Undo')
  await card('a')
  expect(saved().at(-1)).toEqual(['DELETE', '/clear-out/a'])
  expect(screen.getByRole('status')).toHaveTextContent('Undone')
  expect(screen.queryByRole('button', { name: 'Undo' })).not.toBeInTheDocument()
})
it('keeps the answer and Undo when Undo fails', async () => {
  show()
  await card('a')
  press('Keep')
  await card('b')
  server.refuse = [500]
  press('Undo')
  await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Could not save'))
  expect(await card('b')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Undo' })).toBeEnabled()
})

it.each([[12, '7 left for another time'], [5, 'That is all for now']])('ends after five of %i, without asking for more', async (total, line) => {
  const ids = ['a', 'b', 'c', 'd', 'e']
  Object.assign(server.deck, { pieces: ids.map((id) => piece(id)), total })
  show()
  for (const id of ids) {
    await card(id)
    press('Keep')
  }
  expect(await screen.findByText(line)).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Closet' })).toHaveAttribute('href', '/dashboard/wardrobe')
  expect(saved().map(([, path]) => path)).toEqual(ids.map((id) => `/clear-out/${id}`))
  expect(reads('/clear-out')).toBe(1)
  press('Undo')
  await card('e')
})

it('says when there is nothing to ask about', async () => {
  Object.assign(server.deck, { pieces: [], total: 0 })
  show()
  expect(await screen.findByText('Nothing to ask about')).toBeInTheDocument()
  expect(screen.queryByRole('button')).not.toBeInTheDocument()
})

it.each([
  ['the card', ['Keep'], 'Wear it more'],
  ['the last question', ['No', "Doesn't fit", 'Sell'], 'Donate'],
])('keeps %s after a failed save and says so', async (_name, path, still) => {
  server.refuse = [500]
  show()
  await card('a')
  path.forEach(press)
  await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Could not save'))
  expect(await card('a')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: still })).toBeEnabled()
  press(path.at(-1)!)
  await card('b')
})
it.each([404, 409])('goes on past a piece that left the closet (%i)', async (status) => {
  server.refuse = [status]
  show()
  await card('a')
  press('Keep')
  await card('b')
  expect(screen.getByRole('status')).toHaveTextContent('No longer in your closet: Piece a')
  expect(screen.queryByRole('button', { name: 'Undo' })).not.toBeInTheDocument()
})

it('reads the closet lists again after an answer and after Undo', async () => {
  show()
  await card('a')
  await waitFor(() => expect(reads('/items')).toBe(1))
  press('Keep')
  await waitFor(() => expect(reads('/items')).toBe(2))
  await card('b')
  press('Undo')
  await waitFor(() => expect(reads('/items')).toBe(3))
})

it.each([
  ['the day it was added', '2026-03-04', '2026-01-10', 'Mar 4, 2026'],
  ['the start of the log', '2025-11-02', '2026-01-10', 'Jan 10, 2026'],
  ['the day it was added without a log', '2025-11-02', null, 'Nov 2, 2025'],
])('says since %s that no wear is logged', async (_name, added, since, date) => {
  Object.assign(server.deck, { pieces: [piece('a', added)], log_since: since })
  show()
  await card('a')
  expect(screen.getByText(`No wear logged since ${date}`)).toBeInTheDocument()
  expect(document.body).not.toHaveTextContent(/never|worn|turned down|7/i)
})
it('claims in no message that a piece is not worn', () => {
  expect(JSON.stringify(messages.wardrobe.clearOut)).not.toMatch(/never|n't wear|not worn|unworn|turned down/i)
})
