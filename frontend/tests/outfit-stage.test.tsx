import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { OutfitStage } from '@/components/look/outfit-stage'
import type { Outfit } from '@/lib/hooks/use-outfits'

const measure = vi.hoisted(() => vi.fn())
vi.mock('@/components/look/photo-tone', async (original) => ({
  ...(await original<typeof import('@/components/look/photo-tone')>()),
  measureWords: measure,
}))
vi.mock('@/lib/hooks/use-outfit-preview', () => ({ useOutfitPreview: () => ({ preview: null }) }))

const stage = (picture: string) => (
  <OutfitStage current={{ label: 'label', outfit: { id: 'a', name: 'Look', occasion: 'casual', items: [], card_image_url: picture } as unknown as Outfit }} />
)

afterEach(() => vi.restoreAllMocks())
beforeEach(() => {
  measure.mockReset().mockReturnValue({ tl: 'light', tr: 'light', bl: 'dark', br: 'dark', top: 0.5, bottom: 0, topHeight: 113, bottomHeight: 0 })
  // jsdom computes no colors from classes.
  const style = window.getComputedStyle
  vi.spyOn(window, 'getComputedStyle').mockImplementation((element) =>
    element.classList.contains('text-photo-ink') ? ({ color: 'rgb(22, 28, 43)' } as CSSStyleDeclaration) : style(element))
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
