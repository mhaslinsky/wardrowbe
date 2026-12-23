import { describe, expect, it, vi } from 'vitest'
import { inkFor, measureInks } from '@/components/look/photo-tone'

const image = { naturalWidth: 400, naturalHeight: 700, clientWidth: 400, clientHeight: 700 } as HTMLImageElement
const canvas = (getImageData: () => unknown) =>
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({ clearRect: vi.fn(), drawImage: vi.fn(), getImageData } as never)

describe('ink on a picture', () => {
  it('is dark on a light picture and light on a dark one', () => {
    expect(inkFor([0.6, 0.7])).toBe('dark')
    expect(inkFor([0.01, 0.02])).toBe('light')
  })
  it('is neither where the corner is mixed', () => {
    expect(inkFor([...Array(8).fill(0.8), ...Array(2).fill(0.02)])).toBe('busy')
  })
  it('is measured for each corner', () => {
    const levels = [220, 10, 220, 10]
    const spy = canvas(() => ({ data: new Uint8ClampedArray(16 * 16 * 4).fill(levels.shift() as number) }))
    expect(measureInks(image)).toEqual({ tl: 'dark', tr: 'light', bl: 'dark', br: 'light' })
    spy.mockRestore()
  })
  it('is unknown when the picture cannot be read', () => {
    const spy = canvas(() => { throw new Error('tainted') })
    expect(measureInks(image)).toBeUndefined()
    spy.mockRestore()
  })
})
