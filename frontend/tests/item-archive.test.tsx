import { readdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import type { ReactNode } from 'react'
import { toast } from 'sonner'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import WardrobePage from '@/app/dashboard/wardrobe/page'
import { ItemDetailDialog } from '@/components/item-detail-dialog'
import { api, ApiError } from '@/lib/api'
import { emptyApiGet } from './api-mocks'
import { createQueryClient } from '@/lib/query-client'
import type { Item } from '@/lib/types'

const address = vi.hoisted(() => ({ query: '' }))
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn(), back: vi.fn() }),
  usePathname: () => '/dashboard/wardrobe',
  useSearchParams: () => new URLSearchParams(address.query),
}))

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
  const size = Number(params.page_size ?? 20)
  const start = (Number(params.page ?? 1) - 1) * size
  return {
    items: items.slice(start, start + size),
    total: items.length,
    page: 1,
    page_size: size,
    has_more: start + size < items.length,
  }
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

function wrap(children: ReactNode, client = new QueryClient({
  defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
})) {
  return (
    <QueryClientProvider client={client}>
      <NextIntlClientProvider locale="en" messages={messages} onError={() => {}}>
        {children}
      </NextIntlClientProvider>
    </QueryClientProvider>
  )
}

/** The checkboxes on the pieces, without the toolbar's own. */
const boxes = () => within(screen.getByRole('list')).getAllByRole('checkbox', { hidden: true })

async function startSelecting() {
  fireEvent.keyDown(screen.getByRole('button', { name: 'More closet actions' }), { key: 'Enter' })
  fireEvent.click(await screen.findByRole('menuitem', { name: 'Select' }))
}

const stopSelecting = () => fireEvent.click(screen.getByRole('button', { name: 'Done selecting' }))

const posted = () => vi.mocked(api.post).mock.calls.map(([path]) => path)

beforeEach(() => {
  address.query = ''
  vi.mocked(toast.success).mockClear()
  vi.mocked(toast.error).mockClear()
  vi.mocked(toast.info).mockClear()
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
    fireEvent.click(within(container).getByRole('button', { name: 'Filter' }))
  }

  async function bulkDelete() {
    await startSelecting()
    for (const box of boxes()) fireEvent.click(box)
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    const confirm = await screen.findByRole('alertdialog')
    fireEvent.click(within(confirm).getByRole('button', { name: 'Delete' }))
  }

  it('puts a refused item back in the list without waiting for a reload', async () => {
    let refuse: (error: Error) => void = () => {}
    vi.mocked(api.delete).mockReturnValue(new Promise((_, reject) => (refuse = reject)))
    render(wrap(<WardrobePage />))
    fireEvent.click(await screen.findByText('Shirt i1'))
    fireEvent.click(await screen.findByRole('button', { name: 'Delete item' }))
    const confirm = await screen.findByRole('alertdialog')
    // Only the rollback can bring the item back once the list cannot be loaded again.
    vi.mocked(api.get).mockImplementation((() => new Promise(() => {})) as typeof api.get)
    fireEvent.click(within(confirm).getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(screen.queryByText('Shirt i1', { selector: 'li button' })).not.toBeInTheDocument())

    refuse(refusal('worn'))

    await waitFor(() => expect(screen.getByText('Shirt i1', { selector: 'li button' })).toBeInTheDocument())
  })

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
    expect(within(result).getByText("Couldn't delete 1 item")).toBeInTheDocument()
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
    expect(within(result).queryByText(/Couldn't delete/)).not.toBeInTheDocument()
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
    fireEvent.click(screen.getByRole('button', { name: 'More' }))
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

      await startSelecting()
      for (const box of boxes()) fireEvent.click(box)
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

  it('clears the selection when the group is switched', async () => {
    render(wrap(<WardrobePage />))
    await screen.findByText('Shirt i1')
    await startSelecting()
    for (const box of boxes()) fireEvent.click(box)
    expect(screen.getByRole('button', { name: 'Delete' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Tops' }))

    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument()
  })

  it('asks again with the new number when more pieces match than were confirmed', async () => {
    vi.mocked(api.get).mockImplementation(((path: string, options?: { params?: Record<string, string> }) =>
      path === '/items'
        ? Promise.resolve({ ...list(options?.params), total: 30, has_more: true })
        : emptyApiGet(path)) as typeof api.get)
    vi.mocked(api.post).mockRejectedValueOnce(
      new ApiError('changed', 409, { detail: { error_code: 'SELECTION_CHANGED', count: 31 } })
    )
    vi.mocked(api.post).mockResolvedValue({ deleted: 31, failed: 0, errors: [], deleted_ids: [], failed_ids: [], archive_only: [] })
    render(wrap(<WardrobePage />, createQueryClient()))
    await screen.findByText('Shirt i1')
    await startSelecting()
    for (const box of boxes()) fireEvent.click(box)
    fireEvent.click(screen.getByRole('button', { name: 'Select all 30 matching' }))
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    fireEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Delete' }))

    const again = await screen.findByRole('alertdialog', { name: 'Delete 31 items?' })
    expect(within(again).getByText(/The number changed/)).toBeInTheDocument()
    expect(vi.mocked(api.post).mock.calls[0][1]).toMatchObject({ expected_count: 30 })
    expect(toast.error).not.toHaveBeenCalled()

    fireEvent.click(within(again).getByRole('button', { name: 'Delete' }))

    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('31 items deleted'))
    expect(vi.mocked(api.post).mock.calls[1][1]).toMatchObject({ select_all: true, expected_count: 31 })
  })

  const changed = (count: number) => new ApiError('changed', 409, { detail: { error_code: 'SELECTION_CHANGED', count } })

  /** All 30 matching but the first, with the delete confirmed and not yet answered. */
  async function deleteAllButOne() {
    vi.mocked(api.get).mockImplementation(((path: string, options?: { params?: Record<string, string> }) =>
      path === '/items'
        ? Promise.resolve({ ...list(options?.params), total: 30, has_more: true })
        : emptyApiGet(path)) as typeof api.get)
    let refuse: (error: Error) => void = () => {}
    vi.mocked(api.post).mockReturnValueOnce(new Promise((_, reject) => (refuse = reject)))
    vi.mocked(api.post).mockResolvedValue({ deleted: 31, failed: 0, errors: [], deleted_ids: [], failed_ids: [], archive_only: [] })
    render(wrap(<WardrobePage />, createQueryClient()))
    await screen.findByText('Shirt i1')
    await startSelecting()
    for (const box of boxes()) fireEvent.click(box)
    fireEvent.click(screen.getByRole('button', { name: 'Select all 30 matching' }))
    fireEvent.click(boxes()[0])
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    fireEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(api.post).toHaveBeenCalled())
    return (error: Error) => refuse(error)
  }

  it('asks again about the delete that was confirmed, whatever is pressed while it runs', async () => {
    const refuse = await deleteAllButOne()
    const selectAll = screen.getByRole('button', { name: 'Select all' })
    await waitFor(() => expect(selectAll).toHaveAttribute('aria-disabled', 'true'))
    expect(screen.getByRole('button', { name: 'Done selecting' })).toBeDisabled()
    fireEvent.click(selectAll)

    refuse(changed(31))
    const again = await screen.findByRole('alertdialog', { name: 'Delete 31 items?' })
    fireEvent.click(within(again).getByRole('button', { name: 'Delete' }))

    await waitFor(() => expect(api.post).toHaveBeenCalledTimes(2))
    const [first, second] = vi.mocked(api.post).mock.calls.map((call) => call[1] as object)
    expect(first).toMatchObject({ select_all: true, excluded_ids: ['i1'], expected_count: 29 })
    expect(second).toEqual({ ...first, expected_count: 31 })
  })

  it.each([
    ['nothing matches any more', 0, false],
    ['the view has changed', 31, true],
  ])('says nothing was deleted when %s', async (_, count, leave) => {
    const refuse = await deleteAllButOne()
    if (leave) fireEvent.click(screen.getByRole('button', { name: 'Tops' }))

    refuse(changed(count))

    await waitFor(() => expect(toast.info).toHaveBeenCalledWith('Nothing was deleted.'))
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  })

  it('lists archived items under Archived and restores one', async () => {
    const { container } = render(wrap(<WardrobePage />))
    await screen.findByText('Shirt i1')
    expect(screen.queryByText('Shirt i4')).not.toBeInTheDocument()

    await openFilters(container)
    fireEvent.click(screen.getByRole('button', { name: 'More' }))
    fireEvent.click(screen.getByRole('button', { name: 'Archived' }))

    await screen.findByText('Shirt i4')
    expect(screen.queryByText('Shirt i1')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Restore Shirt i4' }))

    await waitFor(() => expect(posted()).toEqual(['/items/i4/restore']))
    expect(await screen.findByText('No archived items')).toBeInTheDocument()
  })
})

describe('what has left the view', () => {
  const card = (name: string) => screen.getByText(name).closest('li') as HTMLElement
  async function select(...names: string[]) {
    if (!screen.queryByRole('button', { name: 'Done selecting' })) await startSelecting()
    names.forEach((name) => fireEvent.click(within(card(name)).getByRole('checkbox')))
  }

  async function deleteSelected() {
    vi.mocked(api.post).mockClear()
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    const confirm = await screen.findByRole('alertdialog')
    fireEvent.click(within(confirm).getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(posted()).toEqual(['/items/bulk/delete']))
    return vi.mocked(api.post).mock.calls[0][1]
  }

  async function deleteFromDialog(name: string) {
    fireEvent.click(screen.getByText(name))
    fireEvent.click(await screen.findByRole('button', { name: 'Delete item' }))
    const confirm = await screen.findByRole('alertdialog')
    fireEvent.click(within(confirm).getByRole('button', { name: 'Delete' }))
  }

  async function archiveFromDialog(name: string) {
    vi.mocked(api.delete).mockRejectedValue(refusal('worn'))
    await deleteFromDialog(name)
    fireEvent.click(await screen.findByRole('button', { name: 'Archive' }))
    await waitFor(() => expect(screen.queryByText(name)).not.toBeInTheDocument())
  }

  it('leaves a restored item out of the next delete', async () => {
    address.query = 'archived=true'
    stored = [item('i4', { is_archived: true }), item('i5', { is_archived: true })]
    render(wrap(<WardrobePage />))
    await screen.findByText('Shirt i4')
    await select('Shirt i4', 'Shirt i5')

    fireEvent.click(screen.getByRole('button', { name: 'Restore Shirt i4' }))
    await waitFor(() => expect(screen.queryByText('Shirt i4')).not.toBeInTheDocument())

    expect(await deleteSelected()).toMatchObject({ item_ids: ['i5'] })
  })

  it('leaves an item archived from its dialog out of the next delete', async () => {
    render(wrap(<WardrobePage />))
    await screen.findByText('Shirt i1')
    await select('Shirt i1', 'Shirt i2')

    await archiveFromDialog('Shirt i1')

    expect(await deleteSelected()).toMatchObject({ item_ids: ['i2'] })
  })

  it('leaves an item deleted from its dialog out of the next delete', async () => {
    vi.mocked(api.delete).mockImplementation((async () => {
      stored = stored.filter((one) => one.id !== 'i1')
    }) as typeof api.delete)
    render(wrap(<WardrobePage />))
    await screen.findByText('Shirt i1')
    await select('Shirt i1', 'Shirt i2')

    await deleteFromDialog('Shirt i1')
    await waitFor(() => expect(screen.queryByText('Shirt i1')).not.toBeInTheDocument())

    expect(await deleteSelected()).toMatchObject({ item_ids: ['i2'] })
  })

  it('leaves it out of the exceptions when all matching are selected', async () => {
    vi.mocked(api.get).mockImplementation(((path: string, options?: { params?: Record<string, string> }) => {
      if (path === '/items') {
        const found = list(options?.params)
        return Promise.resolve({ ...found, total: found.total + 27, has_more: true })
      }
      const found = stored.find((one) => path === `/items/${one.id}`)
      return found ? Promise.resolve(found) : emptyApiGet(path)
    }) as typeof api.get)
    render(wrap(<WardrobePage />))
    await screen.findByText('Shirt i1')
    await select('Shirt i1', 'Shirt i2', 'Shirt i3')
    fireEvent.click(screen.getByRole('button', { name: 'Select all 30 matching' }))
    await select('Shirt i1')

    await archiveFromDialog('Shirt i1')

    expect(await deleteSelected()).toMatchObject({ select_all: true, excluded_ids: [] })
  })

  it('keeps what Archive all could not archive selected', async () => {
    vi.mocked(api.post).mockImplementation((async (path: string) => {
      if (path === '/items/bulk/delete') {
        return { deleted: 0, failed: 2, errors: [], deleted_ids: [], failed_ids: [],
          archive_only: ['i1', 'i2'].map((id) => ({ id, reasons: ['worn'] })) }
      }
      if (path === '/items/i2/archive') throw new ApiError('boom', 500, {})
      setArchived(path)
      return {}
    }) as typeof api.post)
    render(wrap(<WardrobePage />))
    await screen.findByText('Shirt i1')
    await select('Shirt i1', 'Shirt i2')
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    const confirm = await screen.findByRole('alertdialog')
    fireEvent.click(within(confirm).getByRole('button', { name: 'Delete' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Archive all' }))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Couldn't archive 1 item"))
    await waitFor(() => expect(screen.queryByText('Shirt i1')).not.toBeInTheDocument())

    expect(await deleteSelected()).toMatchObject({ item_ids: ['i2'] })
  })
})

describe('what the archive screens say and offer', () => {
  const raw = 'Server text nobody should read'

  it.each(['delete', 'archive', 'restore'])('shows no server text when %s fails', async (action) => {
    address.query = action === 'restore' ? 'archived=true' : ''
    vi.mocked(api.delete).mockRejectedValue(
      new ApiError(raw, 409, { detail: { error_code: 'ITEM_ARCHIVE_ONLY', reasons: ['worn'] } })
    )
    vi.mocked(api.post).mockRejectedValue(new ApiError(raw, 500, {}))
    render(wrap(<WardrobePage />, createQueryClient()))

    if (action === 'restore') {
      fireEvent.click(await screen.findByRole('button', { name: 'Restore Shirt i4' }))
      await waitFor(() => expect(toast.error).toHaveBeenCalled())
    } else {
      fireEvent.click(await screen.findByText('Shirt i1'))
      fireEvent.click(await screen.findByRole('button', { name: 'Delete item' }))
      const confirm = await screen.findByRole('alertdialog')
      fireEvent.click(within(confirm).getByRole('button', { name: 'Delete' }))
      const offer = await screen.findByRole('button', { name: 'Archive' })
      if (action === 'archive') {
        fireEvent.click(offer)
        await waitFor(() => expect(toast.error).toHaveBeenCalled())
      }
    }

    expect(vi.mocked(toast.error).mock.calls.flat()).not.toContain(raw)
    expect(toast.error).toHaveBeenCalledTimes(action === 'delete' ? 0 : 1)
  })

  it('does not restore twice while it runs', async () => {
    address.query = 'archived=true'
    vi.mocked(api.post).mockReturnValue(new Promise(() => {}))
    render(wrap(<WardrobePage />))
    const restore = await screen.findByRole('button', { name: 'Restore Shirt i4' })

    fireEvent.click(restore)
    await waitFor(() => expect(restore).toBeDisabled())
    fireEvent.click(restore)

    expect(posted()).toEqual(['/items/i4/restore'])
  })

  it('does not offer Archive again while it runs', async () => {
    vi.mocked(api.delete).mockRejectedValue(refusal('worn'))
    vi.mocked(api.post).mockReturnValue(new Promise(() => {}))
    render(wrap(<ItemDetailDialog item={stored[0]} open onOpenChange={() => {}} />))
    const refuse = async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Delete item' }))
      const confirm = await screen.findByRole('alertdialog')
      fireEvent.click(within(confirm).getByRole('button', { name: 'Delete' }))
      return screen.findByRole('button', { name: 'Archive' })
    }
    fireEvent.click(await refuse())
    await waitFor(() => expect(posted()).toHaveLength(1))

    expect(await refuse()).toBeDisabled()
  })

  it('closes, not cancels, the refusal of an archived item', async () => {
    vi.mocked(api.delete).mockRejectedValue(refusal('worn'))
    render(wrap(<ItemDetailDialog item={stored[3]} open onOpenChange={() => {}} />))
    fireEvent.click(screen.getByRole('button', { name: 'Delete item' }))
    const confirm = await screen.findByRole('alertdialog')
    fireEvent.click(within(confirm).getByRole('button', { name: 'Delete' }))
    await screen.findByText('It has history, so it stays archived.')

    expect(screen.getByRole('button', { name: 'Close' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument()
  })

  it('offers no Export in the Archived view', async () => {
    render(wrap(<WardrobePage />))
    await screen.findByText('Shirt i1')
    await startSelecting()
    fireEvent.click(boxes()[0])
    expect(screen.getByRole('button', { name: 'Export' })).toBeInTheDocument()
    stopSelecting()
    fireEvent.click(screen.getByRole('button', { name: 'Filter' }))
    fireEvent.click(screen.getByRole('button', { name: 'More' }))
    const toggle = screen.getByRole('button', { name: 'Archived' })
    expect(toggle).toHaveAttribute('aria-pressed', 'false')

    fireEvent.click(toggle)
    await screen.findByText('Shirt i4')

    expect(toggle).toHaveAttribute('aria-pressed', 'true')
    await startSelecting()
    fireEvent.click(boxes()[0])
    expect(screen.getByRole('button', { name: 'Delete' })).toBeInTheDocument()
    expect(screen.queryAllByRole('button', { name: 'Export' })).toHaveLength(0)
  })

  it('leaves the Archived view on Clear filters when nothing matches', async () => {
    address.query = 'archived=true&needsWash=true'
    stored = []
    render(wrap(<WardrobePage />))
    fireEvent.click(screen.getByRole('button', { name: 'Filter 2' }))
    const none = await screen.findByText('No items found matching your filters.')

    fireEvent.click(within(none.parentElement!).getByRole('button'))

    expect(screen.getByRole('button', { name: 'Archived' })).toHaveAttribute('aria-pressed', 'false')
  })

  it('says refused items stay archived in the Archived view', async () => {
    address.query = 'archived=true'
    vi.mocked(api.post).mockResolvedValue({ deleted: 0, failed: 1, errors: [], deleted_ids: [],
      failed_ids: [], archive_only: [{ id: 'i4', reasons: ['worn'] }] })
    render(wrap(<WardrobePage />))
    await screen.findByText('Shirt i4')
    await startSelecting()
    fireEvent.click(boxes()[0])
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    const confirm = await screen.findByRole('alertdialog')
    fireEvent.click(within(confirm).getByRole('button', { name: 'Delete' }))

    expect(await screen.findByText('1 item stays archived')).toBeInTheDocument()
    expect(screen.queryByText(/can only be archived/)).not.toBeInTheDocument()
  })
})

describe('a delete leaves alone what has left the view', () => {
  const none = { deleted: 0, failed: 0, errors: [], deleted_ids: [], failed_ids: [],
    archive_only: [] as { id: string; reasons: string[] }[], skipped_ids: [] as string[] }

  async function confirmDelete() {
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    const confirm = await screen.findByRole('alertdialog')
    fireEvent.click(within(confirm).getByRole('button', { name: 'Delete' }))
  }

  const sent = () =>
    vi.mocked(api.post).mock.calls.find(([path]) => path === '/items/bulk/delete')?.[1]

  it.each([false, true])(
    'sends the filters of the view with a hand selection (archived %s)',
    async (archived) => {
      address.query = archived ? 'archived=true' : ''
      vi.mocked(api.post).mockResolvedValue(none)
      render(wrap(<WardrobePage />))
      await screen.findByText(archived ? 'Shirt i4' : 'Shirt i1')
      await startSelecting()
      fireEvent.click(boxes()[0])

      await confirmDelete()

      await waitFor(() => expect(sent()).toBeDefined())
      expect(sent()).toEqual({
        item_ids: [archived ? 'i4' : 'i1'],
        filters: { is_archived: archived },
      })
    }
  )

  it('still asks for archived items only when a restored card is picked before the reload', async () => {
    address.query = 'archived=true'
    vi.mocked(api.post).mockResolvedValue(none)
    render(wrap(<WardrobePage />))
    const restore = await screen.findByRole('button', { name: 'Restore Shirt i4' })
    vi.mocked(api.get).mockImplementation((() => new Promise(() => {})) as typeof api.get)
    fireEvent.click(restore)
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Item restored'))

    await startSelecting()
    fireEvent.click(boxes()[0])
    await confirmDelete()

    await waitFor(() => expect(sent()).toBeDefined())
    expect(sent()).toMatchObject({ item_ids: ['i4'], filters: { is_archived: true } })
  })

  it('says how many were left alone', async () => {
    vi.mocked(api.post).mockResolvedValue({ ...none, skipped_ids: ['i1', 'i2'] })
    render(wrap(<WardrobePage />))
    await screen.findByText('Shirt i1')
    await startSelecting()
    fireEvent.click(boxes()[0])

    await confirmDelete()

    await waitFor(() =>
      expect(toast.info).toHaveBeenCalledWith('2 items are no longer in this view')
    )
    expect(toast.success).not.toHaveBeenCalled()
  })

  it('says it in the summary too', async () => {
    vi.mocked(api.post).mockResolvedValue({
      ...none,
      failed: 1,
      archive_only: [{ id: 'i2', reasons: ['worn'] }],
      skipped_ids: ['i1'],
    })
    render(wrap(<WardrobePage />))
    await screen.findByText('Shirt i1')
    await startSelecting()
    fireEvent.click(boxes()[0])

    await confirmDelete()

    const result = await screen.findByRole('alertdialog', { name: "Some items weren't deleted" })
    expect(within(result).getByText('1 item is no longer in this view')).toBeInTheDocument()
  })

  it('selects nothing again from a summary of a view that was left', async () => {
    let answer: (body: unknown) => void = () => {}
    vi.mocked(api.post).mockImplementation(((path: string) => {
      if (path === '/items/bulk/delete') return new Promise<unknown>((resolve) => (answer = resolve))
      return Promise.reject(new ApiError('boom', 500, {}))
    }) as typeof api.post)
    render(wrap(<WardrobePage />))
    await screen.findByText('Shirt i1')
    await startSelecting()
    fireEvent.click(boxes()[0])
    await confirmDelete()
    await waitFor(() => expect(sent()).toBeDefined())

    fireEvent.click(screen.getByRole('button', { name: 'Tops' }))
    answer({ ...none, failed: 1, archive_only: [{ id: 'i1', reasons: ['worn'] }] })

    const result = await screen.findByRole('alertdialog', { name: "Some items weren't deleted" })
    fireEvent.click(within(result).getByRole('button', { name: 'Archive all' }))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Couldn't archive 1 item"))

    vi.mocked(api.post).mockClear()
    vi.mocked(api.post).mockResolvedValue(none)
    fireEvent.click(boxes()[1])
    await confirmDelete()
    await waitFor(() => expect(sent()).toBeDefined())
    expect(sent()).toMatchObject({ item_ids: ['i2'] })
  })

  async function openFilters(container: HTMLElement) {
    fireEvent.click(within(container).getByRole('button', { name: 'Filter' }))
  }
})
