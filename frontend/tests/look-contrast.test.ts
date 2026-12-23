import { readFileSync } from 'node:fs';
import postcss, { type Rule } from 'postcss';
import { describe, expect, it } from 'vitest';
import { ACCENTS, LOOK_BACKGROUNDS, accentCss } from '@/lib/look';

const MODES = ['light', 'dark'] as const;
type Mode = (typeof MODES)[number];

const sheet = readFileSync('app/globals.css', 'utf8').replaceAll('\r\n', '\n');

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

function channels(hsl: string): number[] {
  const [hue, saturation, lightness] = hsl.split(' ').map((part) => parseFloat(part));
  const chroma = (saturation / 100) * Math.min(lightness / 100, 1 - lightness / 100);
  return [0, 8, 4].map((offset) => {
    const position = (offset + hue / 30) % 12;
    return lightness / 100 - chroma * Math.max(-1, Math.min(position - 3, 9 - position, 1));
  });
}

function relativeLuminance(parts: number[]): number {
  const [red, green, blue] = parts.map((value) => (value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4));
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

function luminance(hsl: string): number {
  return relativeLuminance(channels(hsl));
}

function ratio(first: number, second: number): number {
  return (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05);
}

function contrast(values: Map<string, string>, first: string, second: string): number {
  return ratio(luminance(resolve(values, first)), luminance(resolve(values, second)));
}

// Words on a tenth of their own color, as badges and notices are painted.
function tintContrast(values: Map<string, string>, text: string, surface: string): number {
  const over = channels(resolve(values, text));
  const under = channels(resolve(values, surface));
  const mixed = over.map((value, index) => value * 0.1 + under[index] * 0.9);
  return ratio(luminance(resolve(values, text)), relativeLuminance(mixed));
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

  it.each(ACCENTS.map((accent) => accent.key))('reads on the plate with %s', (accent) => {
    const values = variables(mode, accent);
    for (const text of ['--plate-foreground', '--highlight', '--muted-foreground', '--destructive']) {
      expect(contrast(values, text, '--plate'), `${text} on --plate`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it.each(ACCENTS.map((accent) => accent.key))('reads on its own tint with %s', (accent) => {
    const values = variables(mode, accent);
    for (const name of STATUS) {
      for (const surface of ['--background', '--card']) {
        expect(tintContrast(values, `--${name}`, surface), `--${name} on its tint over ${surface}`).toBeGreaterThanOrEqual(4.5);
      }
    }
    expect(contrast(values, '--foreground', '--highlight-soft')).toBeGreaterThanOrEqual(4.5);
  });

  it('gives the browser bar the background color', () => {
    const background = channels(resolve(variables(mode, 'orange'), '--background'));
    const hex = background.map((value) => Math.round(value * 255).toString(16).padStart(2, '0')).join('');
    expect(`#${hex}`).toBe(LOOK_BACKGROUNDS[mode]);
  });
});

it('reads the analyzing label over a white photo', () => {
  const dialog = readFileSync('components/item-detail-dialog.tsx', 'utf8');
  const shade = Number(dialog.match(/bg-photo-ink\/(\d+) flex flex-col/)![1]) / 100;
  const values = variables('light', 'orange');
  const ink = channels(resolve(values, '--photo-ink'));
  const paper = channels(resolve(values, '--photo-paper'));
  const mixed = ink.map((value, index) => value * shade + paper[index] * (1 - shade));
  expect(ratio(luminance(resolve(values, '--photo-paper')), relativeLuminance(mixed))).toBeGreaterThanOrEqual(4.5);
});

it('keeps raw colors out of the purpose tokens', () => {
  const purpose = rules(sheet).filter((rule) => rule.selector === ':root,\n  .dark');
  expect(purpose).toHaveLength(1);
  purpose[0].walkDecls(/^--/, (declaration) => {
    expect(declaration.value, declaration.prop).toMatch(/^var\(--palette-[\w-]+\)$/);
  });
});
