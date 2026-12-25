import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { OutfitStage } from '@/components/look/outfit-stage'
import type { Outfit } from '@/lib/hooks/use-outfits'

const measure = vi.hoisted(() => vi.fn())
vi.mock('@/components/look/photo-tone', async (original) => ({
  ...(await original<typeof import('@/components/look/photo-tone')>()),
  measureWords: measure,
}))
const drawn = vi.hoisted(() => ({ current: null as { image_url: string } | null, drawing: false, failed: false, unread: false }))
vi.mock('@/lib/hooks/use-outfit-preview', () => ({ useOutfitPreview: () => ({ preview: drawn.current, drawing: drawn.drawing, drawingFailed: drawn.failed, error: drawn.failed || drawn.unread }) }))

const stage = (picture: string) => (
  <OutfitStage current={{ label: 'label', outfit: { id: 'a', name: 'Look', occasion: 'casual', items: [], card_image_url: picture } as unknown as Outfit }} />
)

afterEach(() => vi.restoreAllMocks())
beforeEach(() => {
  drawn.current = null
  drawn.drawing = false
  drawn.failed = false
  drawn.unread = false
  measure.mockReset().mockReturnValue({ tl: 'light', tr: 'light', bl: 'dark', br: 'dark', top: 0.5, bottom: 0, topHeight: 113, bottomHeight: 0 })
  // jsdom computes no colors from classes.
  const style = window.getComputedStyle
  vi.spyOn(window, 'getComputedStyle').mockImplementation((element) =>
    element.classList.contains('text-photo-ink') ? ({ color: 'rgb(22, 28, 43)' } as CSSStyleDeclaration) : style(element))
})

it.each([
  ['a drawn card picture', { card_image_url: '/ai.webp', card_image_choice: 'preview' }, true],
  ['the pieces', {}, true],
  ['the own photo', { card_image_url: '/own.webp', card_image_choice: 'automatic' }, false],
  ['the own photo of another day', { other_day_photo_url: '/own.webp' }, false],
])('says over %s that a picture is being drawn: %s', (_name, picture, said) => {
  drawn.drawing = true
  render(<OutfitStage current={{ label: 'label', outfit: { id: 'a', name: 'Look', occasion: 'casual', items: [], ...picture } as unknown as Outfit }} />)
  expect(screen.queryAllByRole('status').map((line) => line.textContent)).toEqual(said ? ['drawingdrawingTime'] : [])
})

it('puts the inks and the shade on the page', async () => {
  render(stage('/one.webp'))
  fireEvent.load(screen.getByRole('img'))
  const section = screen.getByRole('region')
  await waitFor(() => expect(section).toHaveAttribute('data-tl', 'light'))
  expect(section).toHaveAttribute('data-bl', 'dark')
  expect(section.querySelector('[data-shade="top"]')).toHaveStyle({ height: '113px' })
  expect(section.querySelector('[data-shade="bottom"]')).toBeNull()
})
it('measures a new picture of the same outfit', async () => {
  const { rerender } = render(stage('/one.webp'))
  fireEvent.load(screen.getByRole('img'))
  await waitFor(() => expect(measure).toHaveBeenCalled())
  rerender(stage('/two.webp'))
  measure.mockClear()
  fireEvent.load(screen.getByRole('img'))
  await waitFor(() => expect(measure.mock.calls.some((call) => call[1].getAttribute('src') === '/two.webp')).toBe(true))
})

it('puts the words on the plate in its own ink and leaves a picture to be measured', async () => {
  const items = [{ id: 'shirt', type: 'shirt', name: 'Shirt', image_url: '/shirt.webp' }]
  const look = (picture: string | null) => (
    <OutfitStage current={{ label: 'label', outfit: { id: 'a', name: 'Look', occasion: 'casual', items, card_image_url: picture } as unknown as Outfit }} />
  )
  const { rerender } = render(look(null))
  const section = screen.getByRole('region')
  for (const corner of ['tl', 'tr', 'bl', 'br']) expect(section).toHaveAttribute(`data-${corner}`, 'plate')
  expect(screen.getByText('label').parentElement).toHaveClass('group-data-[bl=plate]/stage:text-plate-foreground')
  expect(screen.getByRole('img', { name: 'Shirt' })).toHaveClass('clothes-picture')

  rerender(look('/person.webp'))
  const photo = screen.getByRole('img')
  expect(photo).not.toHaveClass('clothes-picture')
  fireEvent.load(photo)
  await waitFor(() => expect(section).toHaveAttribute('data-tl', 'light'))
})

it('does not measure when the fonts arrive for a picture that was swiped away', async () => {
  let fontsLoaded = () => {}
  const ready = new Promise<void>((resolve) => { fontsLoaded = resolve })
  Object.defineProperty(document, 'fonts', { configurable: true, value: { ready } })
  try {
    const { rerender } = render(stage('/one.webp'))
    fireEvent.load(screen.getByRole('img'))
    await waitFor(() => expect(measure).toHaveBeenCalled())
    rerender(stage('/two.webp'))
    measure.mockClear()
    fontsLoaded()
    await ready
    expect(measure).not.toHaveBeenCalled()
  } finally {
    Reflect.deleteProperty(document, 'fonts')
  }
})

const pictured = (fields: Partial<Outfit>) => (
  <OutfitStage current={{ label: 'label', outfit: { id: 'a', name: 'Look', occasion: 'casual', items: [], ...fields } as unknown as Outfit }} />
)

it('shows a photo from another day before an AI picture, and the day’s picture before both', () => {
  drawn.current = { image_url: '/drawn.webp' }
  const { rerender } = render(pictured({ other_day_photo_url: '/other-day.webp' }))
  expect(screen.getByRole('img')).toHaveAttribute('src', '/other-day.webp')
  rerender(pictured({ card_image_url: '/today.webp', other_day_photo_url: '/other-day.webp' }))
  expect(screen.getByRole('img')).toHaveAttribute('src', '/today.webp')
  rerender(pictured({}))
  expect(screen.getByRole('img')).toHaveAttribute('src', '/drawn.webp')
})

it.each([
  ['a drawn card picture', { card_image_url: '/ai.webp', card_image_choice: 'preview' }, true],
  ['the own photo', { card_image_url: '/own.webp', card_image_choice: 'automatic' }, false],
] as const)('says over %s that a drawing failed, with a way to its page: %s', (_name, picture, said) => {
  drawn.failed = true
  render(pictured(picture))
  expect(screen.queryAllByRole('alert')).toHaveLength(said ? 1 : 0)
  if (said) expect(screen.getByRole('link', { name: 'failed' })).toHaveAttribute('href', '/dashboard/outfits/a')
})

it('keeps quiet about a failed drawing of the next picture behind', () => {
  drawn.failed = true
  const look = (id: string, choice: string) => ({ id, label: id, outfit: { id, name: id, occasion: 'casual', items: [], card_image_url: `/${id}.webp`, card_image_choice: choice } as unknown as Outfit })
  const { container } = render(<OutfitStage current={look('own', 'automatic')} next={look('drawn', 'preview')} />)
  expect(container.querySelector('[role="alert"]')).toBeNull()
})

it('measures again when dark mode is switched', async () => {
  render(stage('/one.webp'))
  fireEvent.load(screen.getByRole('img'))
  await waitFor(() => expect(measure).toHaveBeenCalled())
  measure.mockClear()
  document.documentElement.classList.add('dark')
  try { await waitFor(() => expect(measure).toHaveBeenCalled()) }
  finally { document.documentElement.classList.remove('dark') }
})

it('does not call an unread picture a failed drawing', () => {
  drawn.unread = true
  render(pictured({ card_image_url: '/ai.webp', card_image_choice: 'preview' }))
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

it('shows the whole picture in a box of its shape, and gives pieces all the room', () => {
  const { rerender } = render(pictured({ card_image_url: '/square.webp' }))
  const section = screen.getByRole('region')
  const picture = screen.getByRole('img')
  expect(picture).toHaveClass('object-contain')
  expect(Number(section.style.getPropertyValue('--picture'))).toBeCloseTo(2 / 3)
  Object.defineProperties(picture, { naturalWidth: { value: 900 }, naturalHeight: { value: 900 } })
  fireEvent.load(picture)
  expect(section.style.getPropertyValue('--picture')).toBe('1')
  rerender(pictured({}))
  expect(section.style.getPropertyValue('--picture')).toBe('')
})
