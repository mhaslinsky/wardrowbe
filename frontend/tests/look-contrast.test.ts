import { readFileSync } from 'node:fs';
import postcss, { type Rule } from 'postcss';
import { describe, expect, it } from 'vitest';
import { ACCENTS, LOOK_BACKGROUNDS, accentCss } from '@/lib/look';

const MODES = ['light', 'dark'] as const;
type Mode = (typeof MODES)[number];

const sheet = readFileSync('app/globals.css', 'utf8');

function rules(css: string): Rule[] {
  const found: Rule[] = [];
  postcss.parse(css).walkRules((rule) => {
    found.push(rule);
  });
  return found;
}

// jsdom matches the selectors; the cascade is applied by specificity, then source order.
function variables(mode: Mode, accent: string): Map<string, string> {
  const root = document.documentElement;
  root.className = mode === 'dark' ? 'dark' : '';
  root.setAttribute('data-accent', accent);
  const matched: { weight: number; property: string; value: string }[] = [];
  for (const rule of [...rules(sheet), ...rules(accentCss())]) {
    for (const selector of rule.selectors.filter((candidate) => /^(:root|\.dark)/.test(candidate))) {
      if (!root.matches(selector)) continue;
      const weight = selector.match(/:root|\.[\w-]+|\[[^\]]+\]/g)!.length;
      rule.walkDecls(/^--/, (declaration) => {
        matched.push({ weight, property: declaration.prop, value: declaration.value });
      });
    }
  }
  matched.sort((first, second) => first.weight - second.weight);
  return new Map(matched.map(({ property, value }) => [property, value]));
}

function resolve(values: Map<string, string>, property: string): string {
  const value = values.get(property);
  if (!value) throw new Error(`${property} is not defined`);
  const reference = value.match(/^var\((--[\w-]+)\)$/);
  return reference ? resolve(values, reference[1]) : value;
}

function luminance(hsl: string): number {
  const [hue, saturation, lightness] = hsl.split(' ').map((part) => parseFloat(part));
  const chroma = (saturation / 100) * Math.min(lightness / 100, 1 - lightness / 100);
  const channel = (offset: number) => {
    const position = (offset + hue / 30) % 12;
    const value = lightness / 100 - chroma * Math.max(-1, Math.min(position - 3, 9 - position, 1));
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(0) + 0.7152 * channel(8) + 0.0722 * channel(4);
}

function contrast(values: Map<string, string>, first: string, second: string): number {
  const [low, high] = [first, second].map((property) => luminance(resolve(values, property))).sort((one, two) => one - two);
  return (high + 0.05) / (low + 0.05);
}

const STATUS = ['success', 'warning', 'information', 'danger'];

describe.each(MODES)('%s mode', (mode) => {
  it.each(ACCENTS.map((accent) => accent.key))('reads at 4.5 to 1 with %s', (accent) => {
    const values = variables(mode, accent);
    const surfaces = ['--background', '--card'];
    for (const text of ['--highlight', '--foreground', '--muted-foreground', ...STATUS.map((name) => `--${name}`)]) {
      for (const surface of surfaces) {
        expect(contrast(values, text, surface), `${text} on ${surface}`).toBeGreaterThanOrEqual(4.5);
      }
    }
    for (const name of [...STATUS, 'highlight', 'primary', 'secondary', 'accent', 'muted', 'popover', 'card']) {
      const text = name === 'muted' ? '--foreground' : `--${name}-foreground`;
      expect(contrast(values, text, `--${name}`), `${text} on --${name}`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it('gives the browser bar the background color', () => {
    const hex = LOOK_BACKGROUNDS[mode];
    const [red, green, blue] = [1, 3, 5].map((start) => parseInt(hex.slice(start, start + 2), 16) / 255);
    const linear = (value: number) => (value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4);
    const expected = 0.2126 * linear(red) + 0.7152 * linear(green) + 0.0722 * linear(blue);
    expect(luminance(resolve(variables(mode, 'orange'), '--background'))).toBeCloseTo(expected, 2);
  });
});

it('keeps raw colors out of the purpose tokens', () => {
  const purpose = rules(sheet).filter((rule) => rule.selector === ':root,\n  .dark');
  expect(purpose).toHaveLength(1);
  purpose[0].walkDecls(/^--/, (declaration) => {
    expect(declaration.value, declaration.prop).toMatch(/^var\(--palette-[\w-]+\)$/);
  });
});
