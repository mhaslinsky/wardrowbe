import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import type { ReactNode } from 'react'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { ItemDetailDialog } from '@/components/item-detail-dialog'
import { api } from '@/lib/api'
import { createQueryClient } from '@/lib/query-client'
import { applyItemEdits, lengthKeyOf } from '@/lib/tag-edits'
import type { Item } from '@/lib/types'
import { emptyApiGet } from './api-mocks'

vi.unmock('next-intl')
vi.mock('@/lib/api', async () => ({
  ...(await vi.importActual('@/lib/api')),
  api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  setAccessToken: vi.fn(),
}))

const messages = Object.fromEntries(
  ['wardrobe', 'constants', 'common'].map((namespace) => [
    namespace,
    JSON.parse(readFileSync(resolve(__dirname, '..', 'messages', 'en', `${namespace}.json`), 'utf8')),
  ]),
)

function Wrapper({ children }: { children: ReactNode }) {
  return (
    <QueryClientProvider client={createQueryClient()}>
      <NextIntlClientProvider locale="en" messages={messages} onError={() => {}}>
        {children}
      </NextIntlClientProvider>
    </QueryClientProvider>
  )
}

const chinos = {
  id: 'i1',
  type: 'chinos',
  name: 'Tan pair',
  status: 'ready',
  favorite: false,
  colors: ['tan'],
  primary_color: 'tan',
  tags: { colors: ['tan'], primary_color: 'tan', style: [], season: [] },
  leg_length: { value: 'cropped', guessed: true },
  sock_height: null,
  image_url: 'https://example.test/i1.jpg',
  wear_count: 0,
  wears_since_wash: 0,
  effective_wash_interval: 4,
} as unknown as Item

const socks = {
  ...chinos,
  type: 'socks',
  leg_length: null,
  sock_height: { value: 'crew', guessed: false },
  tags: { ...chinos.tags, sock_height: 'crew' },
} as Item

function open(item: Item, { edit = false } = {}) {
  render(<ItemDetailDialog item={item} open onOpenChange={() => {}} />, { wrapper: Wrapper })
  if (edit) fireEvent.click(screen.getByTitle(messages.wardrobe.itemDetail.actions.editItem))
}

function pick(label: string, option: string) {
  fireEvent.keyDown(screen.getByLabelText(label), { key: 'Enter' })
  fireEvent.click(screen.getByRole('option', { name: option }))
}

async function savedTags() {
  fireEvent.click(screen.getByRole('button', { name: 'Save' }))
  await waitFor(() => expect(api.patch).toHaveBeenCalledTimes(1))
  return (vi.mocked(api.patch).mock.calls[0][1] as { tags?: unknown }).tags
}

beforeAll(() => {
  // Radix Select calls these on open; jsdom does not implement them.
  Element.prototype.scrollIntoView = vi.fn()
  Element.prototype.hasPointerCapture = vi.fn(() => false)
  Element.prototype.releasePointerCapture = vi.fn()
})

beforeEach(() => {
  vi.mocked(api.get).mockReset().mockImplementation(emptyApiGet)
  vi.mocked(api.patch).mockReset().mockResolvedValue(chinos)
})

describe('leg length and sock height', () => {
  it('shows a guess on the item page as automatic', () => {
    open(chinos)
    expect(screen.getByText('Leg length').parentElement).toHaveTextContent('Automatic: Cropped')
    expect(screen.queryByText('Sock height')).not.toBeInTheDocument()
  })

  it('shows a choice without the word automatic', () => {
    open(socks)
    expect(screen.getByText('Sock height').parentElement).toHaveTextContent('Sock heightCrew')
  })

  it('shows neither on other pieces', () => {
    open({ ...chinos, type: 'skirt', leg_length: null } as Item, { edit: true })
    expect(screen.queryByLabelText('Leg length')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Sock height')).not.toBeInTheDocument()
  })

  it('starts the form on the guess and saves a correction', async () => {
    open(chinos, { edit: true })
    expect(screen.getByLabelText('Leg length')).toHaveTextContent('Automatic: Cropped')
    pick('Leg length', 'Full length')
    expect(await savedTags()).toEqual({ leg_length: 'full' })
  })

  it('can confirm the guess itself', async () => {
    open(chinos, { edit: true })
    pick('Leg length', 'Cropped')
    expect(await savedTags()).toEqual({ leg_length: 'cropped' })
  })

  it('goes back to automatic with a null', async () => {
    open(socks, { edit: true })
    expect(screen.getByLabelText('Sock height')).toHaveTextContent('Crew')
    pick('Sock height', 'Automatic')
    expect(await savedTags()).toEqual({ sock_height: null })
  })

  it('keeps the response shape in the optimistic update', () => {
    const chosen = applyItemEdits(chinos, { tags: { leg_length: 'full' } })
    expect(chosen.leg_length).toEqual({ value: 'full', guessed: false })
    expect(chosen.tags.leg_length).toBe('full')
    const cleared = applyItemEdits(socks, { tags: { sock_height: null } })
    expect(cleared.sock_height).toEqual({ value: null, guessed: true })
    expect(cleared.tags).not.toHaveProperty('sock_height')
  })

  it.each([
    ['chinos', 'leg_length'],
    ['Shorts', 'leg_length'],
    ['socks', 'sock_height'],
    ['skirt', null],
    ['shirt', null],
    ['', null],
  ])('knows which length %s has', (type, key) => {
    expect(lengthKeyOf(type)).toBe(key)
  })
})
