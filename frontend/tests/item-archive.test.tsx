import { readdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import WardrobePage from '@/app/dashboard/wardrobe/page'
import { ItemDetailDialog } from '@/components/item-detail-dialog'
import { api, ApiError } from '@/lib/api'
import { emptyApiGet } from './api-mocks'
import type { Item } from '@/lib/types'

vi.unmock('next-intl')
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  setAccessToken: vi.fn(),
}))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))

const english = resolve(__dirname, '..', 'messages', 'en')
const messages = Object.fromEntries(
  readdirSync(english).map((file) => [
    file.replace('.json', ''),
    JSON.parse(readFileSync(resolve(english, file), 'utf8')),
  ])
)

function item(id: string, extra: Partial<Item> = {}): Item {
  return {
    id,
    name: `Shirt ${id}`,
    type: 'shirt',
    status: 'ready',
    is_archived: false,
    tags: { colors: [], style: [], season: [] },
    images: [],
    wear_count: 0,
    wears_since_wash: 0,
    effective_wash_interval: 3,
    quantity: 1,
    updated_at: '2026-01-01T00:00:00Z',
    ...extra,
  } as unknown as Item
}

let stored: Item[] = []

function list(params: Record<string, string> = {}) {
  const items = stored.filter((one) => String(one.is_archived) === (params.is_archived ?? 'false'))
  return { items, total: items.length, page: 1, page_size: 20, has_more: false }
}

function refusal(...reasons: string[]) {
  return new ApiError('This item can only be archived', 409, {
    detail: { error_code: 'ITEM_ARCHIVE_ONLY', reasons },
  })
}

function setArchived(path: string) {
  const [, id, action] = path.match(/^\/items\/([^/]+)\/(archive|restore)$/) ?? []
  stored = stored.map((one) => (one.id === id ? { ...one, is_archived: action === 'archive' } : one))
}

function wrap(children: ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return (
    <QueryClientProvider client={client}>
      <NextIntlClientProvider locale="en" messages={messages} onError={() => {}}>
        {children}
      </NextIntlClientProvider>
    </QueryClientProvider>
  )
}

const posted = () => vi.mocked(api.post).mock.calls.map(([path]) => path)

beforeEach(() => {
  stored = [item('i1'), item('i2'), item('i3'), item('i4', { is_archived: true })]
  vi.mocked(api.get).mockReset()
  vi.mocked(api.get).mockImplementation(((path: string, options?: { params?: Record<string, string> }) => {
    if (path === '/items') return Promise.resolve(list(options?.params))
    const found = stored.find((one) => path === `/items/${one.id}`)
    return found ? Promise.resolve(found) : emptyApiGet(path)
  }) as typeof api.get)
  vi.mocked(api.post).mockReset()
  vi.mocked(api.post).mockImplementation((async (path: string) => {
    setArchived(path)
    return {}
  }) as typeof api.post)
  vi.mocked(api.delete).mockReset()
})

describe('a refused delete in the item dialog', () => {
  function dialog(shown: Item, open = true) {
    return <ItemDetailDialog item={shown} open={open} onOpenChange={() => {}} />
  }

  async function confirmDelete() {
    fireEvent.click(screen.getByRole('button', { name: 'Delete item' }))
    const confirm = await screen.findByRole('alertdialog')
    fireEvent.click(within(confirm).getByRole('button', { name: 'Delete' }))
  }

  it.each([
    [['worn'], "You've worn this or its outfit, so it can only be archived."],
    [['rated_outfit'], "It's in a rated outfit, so it can only be archived."],
    [['worn', 'rated_outfit'], "You've worn this or its outfit, so it can only be archived."],
  ])('says why for %s and archives only on a tap', async (reasons, line) => {
    vi.mocked(api.delete).mockRejectedValue(refusal(...reasons))
    render(wrap(dialog(stored[0])))

    await confirmDelete()

    expect(await screen.findByText(line)).toBeInTheDocument()
    expect(api.post).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Archive' }))

    await waitFor(() => expect(posted()).toEqual(['/items/i1/archive']))
  })

  it('offers no Archive for an item that is already archived', async () => {
    vi.mocked(api.delete).mockRejectedValue(refusal('worn'))
    render(wrap(dialog(stored[3])))

    await confirmDelete()

    expect(await screen.findByText('It has history, so it stays archived.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Archive' })).not.toBeInTheDocument()
  })

  it.each(['another item', 'a closed dialog'])('shows nothing to %s', async (now) => {
    let refuse: (error: Error) => void = () => {}
    vi.mocked(api.delete).mockReturnValue(new Promise((_, reject) => (refuse = reject)))
    const client = new QueryClient()
    const view = (node: ReactNode) => (
      <QueryClientProvider client={client}>
        <NextIntlClientProvider locale="en" messages={messages} onError={() => {}}>
          {node}
        </NextIntlClientProvider>
      </QueryClientProvider>
    )
    const { rerender } = render(view(dialog(stored[0])))
    await confirmDelete()
    await waitFor(() => expect(api.delete).toHaveBeenCalled())

    rerender(view(now === 'another item' ? dialog(stored[1]) : dialog(stored[0], false)))
    refuse(refusal('worn'))
    await waitFor(() => expect(client.isMutating()).toBe(0))

    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  })
})

describe('the wardrobe page', () => {
  async function openFilters(container: HTMLElement) {
    fireEvent.click(container.querySelector('.lucide-sliders-horizontal')!.closest('button')!)
  }

  async function bulkDelete() {
    for (const box of screen.getAllByRole('checkbox')) fireEvent.click(box)
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    const confirm = await screen.findByRole('alertdialog')
    fireEvent.click(within(confirm).getByRole('button', { name: 'Delete' }))
  }

  // The shape api/items.py sends: `failed` counts the archive-only items too.
  function reply(deleted: string[], archiveOnly: string[], failed: string[] = []) {
    return {
      deleted: deleted.length,
      failed: failed.length + archiveOnly.length,
      errors: [],
      deleted_ids: deleted,
      archive_only: archiveOnly.map((id) => ({ id, reasons: ['worn'] })),
      failed_ids: failed,
    }
  }

  function serve(body: ReturnType<typeof reply>, archive: (path: string) => Promise<unknown> = async (path) => setArchived(path)) {
    vi.mocked(api.post).mockImplementation((async (path: string) => {
      if (path !== '/items/bulk/delete') return archive(path)
      stored = stored.filter((one) => !body.deleted_ids.includes(one.id))
      return body
    }) as typeof api.post)
  }

  async function deleteAllShown() {
    render(wrap(<WardrobePage />))
    await screen.findByText('Shirt i2')
    await bulkDelete()
    return screen.findByRole('alertdialog', { name: "Some items weren't deleted" })
  }

  it('shows each bulk delete count and archives only the refused items', async () => {
    serve(reply(['i1'], ['i2'], ['i3']))
    const result = await deleteAllShown()

    expect(within(result).getByText('1 item deleted')).toBeInTheDocument()
    expect(within(result).getByText('1 item can only be archived')).toBeInTheDocument()
    expect(within(result).getByText('1 item failed')).toBeInTheDocument()
    expect(posted()).toEqual(['/items/bulk/delete'])

    fireEvent.click(within(result).getByRole('button', { name: 'Archive all' }))

    await waitFor(() => expect(posted()).toEqual(['/items/bulk/delete', '/items/i2/archive']))
    await waitFor(() => expect(screen.queryByText('Shirt i2')).not.toBeInTheDocument())
    expect(screen.getByText('Shirt i3')).toBeInTheDocument()
  })

  it('shows no failed line when the rest can only be archived', async () => {
    serve(reply(['i1'], ['i2', 'i3']))
    const result = await deleteAllShown()

    expect(within(result).getByText('2 items can only be archived')).toBeInTheDocument()
    expect(within(result).queryByText(/failed/)).not.toBeInTheDocument()
  })

  it('shows no deleted line when nothing was deleted', async () => {
    serve(reply([], ['i1', 'i2', 'i3']))
    const result = await deleteAllShown()

    expect(within(result).queryByText(/items? deleted$/)).not.toBeInTheDocument()
  })

  it('does not start Archive all again while it runs', async () => {
    serve(reply([], ['i1', 'i2', 'i3']), () => new Promise(() => {}))
    const result = await deleteAllShown()
    fireEvent.click(within(result).getByRole('button', { name: 'Archive all' }))
    await waitFor(() => expect(posted()).toHaveLength(4))

    await screen.findByText('Shirt i1')
    await bulkDelete()
    const again = await screen.findByRole('alertdialog', { name: "Some items weren't deleted" })

    expect(within(again).getByRole('button', { name: 'Archive all' })).toBeDisabled()
  })

  async function showView(archived: boolean, container: HTMLElement) {
    if (!archived) return
    await openFilters(container)
    fireEvent.click(screen.getByRole('button', { name: 'Archived' }))
    await screen.findByText('Shirt i4')
  }

  it.each([false, true])(
    'deletes all matching with is_archived %s, the view shown',
    async (archived) => {
      // More matches than the page holds, so "select all matching" is offered.
      vi.mocked(api.get).mockImplementation(((path: string, options?: { params?: Record<string, string> }) =>
        path === '/items'
          ? Promise.resolve({ ...list(options?.params), total: 30, has_more: true })
          : emptyApiGet(path)) as typeof api.get)
      serve(reply([], []))
      const { container } = render(wrap(<WardrobePage />))
      await screen.findByText('Shirt i1')
      await showView(archived, container)

      for (const box of screen.getAllByRole('checkbox')) fireEvent.click(box)
      fireEvent.click(screen.getByRole('button', { name: 'Select all 30 matching' }))
      fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
      const confirm = await screen.findByRole('alertdialog')
      fireEvent.click(within(confirm).getByRole('button', { name: 'Delete' }))

      await waitFor(() => expect(posted()).toEqual(['/items/bulk/delete']))
      expect(vi.mocked(api.post).mock.calls[0][1]).toMatchObject({
        select_all: true,
        filters: { is_archived: archived },
      })
    }
  )

  it('clears the selection when the Archived filter is switched', async () => {
    const { container } = render(wrap(<WardrobePage />))
    await screen.findByText('Shirt i1')
    for (const box of screen.getAllByRole('checkbox')) fireEvent.click(box)
    expect(screen.getByRole('button', { name: 'Delete' })).toBeInTheDocument()

    await showView(true, container)

    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument()
  })

  it('lists archived items under Archived and restores one', async () => {
    const { container } = render(wrap(<WardrobePage />))
    await screen.findByText('Shirt i1')
    expect(screen.queryByText('Shirt i4')).not.toBeInTheDocument()

    await openFilters(container)
    fireEvent.click(screen.getByRole('button', { name: 'Archived' }))

    await screen.findByText('Shirt i4')
    expect(screen.queryByText('Shirt i1')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Restore' }))

    await waitFor(() => expect(posted()).toEqual(['/items/i4/restore']))
    expect(await screen.findByText('No archived items')).toBeInTheDocument()
  })
})
