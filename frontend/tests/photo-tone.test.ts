import { afterEach, describe, expect, it, vi } from 'vitest'
import { judge, measureWords, type Measurement, type Word } from '@/components/look/photo-tone'

type Rgb = [number, number, number]
const LIGHT: Rgb = [230, 230, 230]
const DARK: Rgb = [8, 9, 12]
const SHADE: Rgb = [22, 28, 43]
// Eight parts of the first color to two of the second: more than a twentieth is the second.
const word = (corner: Word['corner'], first: Rgb, second = first, large = false): Word => ({
  corner,
  large,
  pixels: [...Array(8).fill(first), ...Array(2).fill(second)].map((rgb) => ({ rgb, depth: 0.5 })),
})

describe('words on a picture', () => {
  it('take dark ink on a light corner and light ink on a dark one, with no shade', () => {
    expect(judge([word('tl', LIGHT), word('br', DARK)], SHADE)).toEqual({ tl: 'dark', br: 'light', top: 0, bottom: 0 })
  })
  it('shade a whole edge when one of its corners is mixed, and leave the other edge', () => {
    const result = judge([word('tl', LIGHT, DARK), word('tr', LIGHT), word('bl', LIGHT)], SHADE)
    expect(result).toMatchObject({ tl: 'light', tr: 'light', bl: 'dark', bottom: 0 })
    expect(result.top).toBeGreaterThan(0)
  })
  it('give two corners of one edge their own inks, with no shade, where each reads', () => {
    expect(judge([word('tl', LIGHT), word('tr', DARK)], SHADE)).toEqual({ tl: 'dark', tr: 'light', top: 0, bottom: 0 })
  })
  it('use the other ink on the whole edge before shading, where it reads everywhere', () => {
    const gray: Rgb = [117, 117, 117]
    const pixels = [...Array(38).fill(gray), ...Array(2).fill([255, 255, 255] as Rgb)].map((rgb) => ({ rgb, depth: 0.5 }))
    expect(judge([{ corner: 'tl', large: false, pixels }], SHADE)).toEqual({ tl: 'light', top: 0, bottom: 0 })
  })
  it('shade no more than the words need, less for large ones', () => {
    const small = judge([word('bl', LIGHT, DARK)], SHADE).bottom
    const large = judge([word('bl', LIGHT, DARK, true)], SHADE).bottom
    expect(large).toBeGreaterThan(0)
    expect(large).toBeLessThan(small)
    expect(small).toBeLessThan(1)
  })
})

describe('measuring the words', () => {
  afterEach(() => vi.restoreAllMocks())

  // jsdom lays nothing out and draws nothing, so the sizes and the canvas are stood in for.
  function page(clientWidth = 400) {
    const stage = document.createElement('section')
    stage.innerHTML = '<p data-words="tl">A very long line</p>'
    const image = document.createElement('img')
    for (const [name, value] of Object.entries({ naturalWidth: 800, naturalHeight: 1200, clientWidth, clientHeight: 600 })) {
      Object.defineProperty(image, name, { value })
    }
    const box = { left: 10, top: 10, width: 300, height: 40, right: 310, bottom: 50 } as DOMRect
    Range.prototype.getClientRects = () => [box] as unknown as DOMRectList
    const read = vi.fn((_left: number, _top: number, width: number, height: number) => ({ data: new Uint8ClampedArray(width * height * 4).fill(230) }))
    const draw = vi.fn()
    const fill = vi.fn(() => canvas.style)
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      get canvas() { return canvas },
      drawImage: draw,
      fillRect: fill,
      set fillStyle(color: string) { canvas.style = color },
      getImageData: read,
    } as unknown as CanvasRenderingContext2D)
    const canvas = { width: 0, height: 0, style: '' }
    return { stage, image, read, box, draw, fill }
  }

  it('reads no more than 64 by 16 samples of a line', () => {
    const { stage, image, read } = page()
    measureWords(stage, image, SHADE, {})
    expect(read.mock.calls.map((call) => call.slice(2))).toEqual([[64, 16]])
  })
  it('reads the picture where it stands beside empty room, over the color of that room', () => {
    // The picture is 400 wide in a box of 500, so it starts 50 from the edge.
    const { stage, image, draw, fill } = page(500)
    image.style.backgroundColor = 'rgb(244, 244, 241)'
    measureWords(stage, image, SHADE, {})
    expect(draw.mock.calls[0].slice(1, 5)).toEqual([-80, 20, 600, 80])
    expect(fill).toHaveReturnedWith('rgb(244, 244, 241)')
    expect(fill.mock.invocationCallOrder[0]).toBeLessThan(draw.mock.invocationCallOrder[0])
  })
  it('reads again only when something it depends on has moved', () => {
    const { stage, image, read, box } = page()
    const last: { current?: Measurement } = {}
    const first = measureWords(stage, image, SHADE, last)
    expect(measureWords(stage, image, SHADE, last)).toBe(first)
    expect(read).toHaveBeenCalledTimes(1)
    Object.assign(box, { top: 200, bottom: 240 })
    measureWords(stage, image, SHADE, last)
    expect(read).toHaveBeenCalledTimes(2)
  })
})
