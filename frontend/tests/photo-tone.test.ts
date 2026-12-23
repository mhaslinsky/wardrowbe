import { describe, expect, it } from 'vitest'
import { judge, type Word } from '@/components/look/photo-tone'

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
