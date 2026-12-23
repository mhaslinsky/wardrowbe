import { CLOTHING_COLORS } from '@/lib/generated/garment-vocabulary';

type Color = (typeof CLOTHING_COLORS)[number]['value'];

export const MOODS: readonly { name: 'earth' | 'deep' | 'dark' | 'soft' | 'bright'; colors: readonly Color[] }[] = [
  { name: 'earth', colors: ['beige', 'tan', 'brown', 'orange', 'yellow', 'olive'] },
  { name: 'deep', colors: ['green', 'navy', 'purple', 'burgundy'] },
  { name: 'dark', colors: ['black', 'gray', 'navy', 'brown'] },
  { name: 'soft', colors: ['silver', 'white', 'cream', 'light-blue'] },
  { name: 'bright', colors: ['orange', 'yellow', 'blue', 'red'] },
];

const CHART_ORDER: readonly Color[] = [
  'black', 'gray', 'silver', 'white', 'cream', 'beige',
  'tan', 'brown', 'orange', 'yellow', 'olive', 'green',
  'light-blue', 'blue', 'navy', 'purple', 'burgundy', 'red',
];

const place = (color: Color) => {
  const index = CHART_ORDER.indexOf(color);
  return index < 0 ? CHART_ORDER.length : index;
};

/** Every vocabulary color, in the chart's order; one the order does not name goes last. */
export const CHART_COLORS = [...CLOTHING_COLORS].sort((one, two) => place(one.value) - place(two.value));

/** Whether the words on a chip of this color should be dark. */
export function isLight(hex: string): boolean {
  const [red, green, blue] = [1, 3, 5].map((start) => parseInt(hex.slice(start, start + 2), 16));
  return red * 299 + green * 587 + blue * 114 > 128_000;
}
