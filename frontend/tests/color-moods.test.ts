import { describe, expect, it } from 'vitest'
import { CHART_COLORS, MOODS } from '@/components/look/closet/color-moods'
import { CLOTHING_COLORS } from '@/lib/generated/garment-vocabulary'

const vocabulary = CLOTHING_COLORS.map((color) => color.value)

describe('the color moods', () => {
  it.each(MOODS)('names only vocabulary colors for $name', (mood) => {
    expect(vocabulary).toEqual(expect.arrayContaining([...mood.colors]))
  })

  it('charts every vocabulary color once', () => {
    expect(CHART_COLORS.map((color) => color.value).sort()).toEqual([...vocabulary].sort())
  })
})
