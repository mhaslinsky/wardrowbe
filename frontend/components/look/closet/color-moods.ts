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

function luminance(channels: number[]): number {
  const [red, green, blue] = channels.map((channel) => {
    const part = channel / 255;
    return part <= 0.04045 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

// --palette-photo-ink and --palette-photo-paper in globals.css, the same in both schemes.
const INK = luminance([22, 27, 43]);
const PAPER = luminance([255, 255, 255]);

/** The ink that reads best on a tile, and whether even it needs a plate to reach 4.5 to 1. */
export function tileInk(hex: string): { dark: boolean; plate: boolean } {
  const tile = luminance([1, 3, 5].map((start) => parseInt(hex.slice(start, start + 2), 16)));
  const ink = (tile + 0.05) / (INK + 0.05);
  const paper = (PAPER + 0.05) / (tile + 0.05);
  return { dark: ink > paper, plate: Math.max(ink, paper) < 4.5 };
}
