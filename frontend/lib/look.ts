type Colors = { accent: string; tint: string };

export const ACCENTS = [
  { key: 'orange', light: { accent: '#9a3c25', tint: '#f3e2d9' }, dark: { accent: '#f5a080', tint: '#45332a' } },
  { key: 'gold', light: { accent: '#735800', tint: '#ebe4d2' }, dark: { accent: '#e3c04d', tint: '#3e3623' } },
  { key: 'green', light: { accent: '#35691f', tint: '#dce9da' }, dark: { accent: '#9fd07a', tint: '#2d3b2b' } },
  { key: 'teal', light: { accent: '#006a70', tint: '#d2eaea' }, dark: { accent: '#4fd3d0', tint: '#213c3c' } },
  { key: 'blue', light: { accent: '#1256b2', tint: '#dbe5f6' }, dark: { accent: '#8dbafb', tint: '#2c3748' } },
  { key: 'violet', light: { accent: '#6e3ca3', tint: '#e8e1f3' }, dark: { accent: '#c6a2fb', tint: '#3a3345' } },
  { key: 'pink', light: { accent: '#a8246b', tint: '#f3dee5' }, dark: { accent: '#fb93bf', tint: '#453037' } },
  { key: 'mono', light: { accent: '#161c2b', tint: '#e0e1e4' }, dark: { accent: '#f4f2e9', tint: '#2c3444' } },
] as const satisfies readonly { key: string; light: Colors; dark: Colors }[];

export type AccentKey = (typeof ACCENTS)[number]['key'];

export const DEFAULT_ACCENT: AccentKey = 'orange';
export const ACCENT_STORAGE_KEY = 'wardrowbe-accent';

// The browser bar takes literal colors, so these repeat --palette-paper; a test holds them together.
export const LOOK_BACKGROUNDS = { light: '#faf9f6', dark: '#10151f' } as const;

export function toAccent(value: unknown): AccentKey {
  return ACCENTS.find((accent) => accent.key === value)?.key ?? DEFAULT_ACCENT;
}

// Tailwind composes opacity into hsl(), so the palette is written as HSL parts.
function hslParts(hex: string): string {
  const [red, green, blue] = [1, 3, 5].map((start) => parseInt(hex.slice(start, start + 2), 16) / 255);
  const max = Math.max(red, green, blue);
  const span = max - Math.min(red, green, blue);
  const lightness = max - span / 2;
  let hue = 0;
  if (span) {
    if (max === red) hue = ((green - blue) / span + 6) % 6;
    else if (max === green) hue = (blue - red) / span + 2;
    else hue = (red - green) / span + 4;
  }
  const saturation = span ? span / (1 - Math.abs(2 * lightness - 1)) : 0;
  const round = (value: number) => Math.round(value * 10) / 10;
  return `${round(hue * 60)} ${round(saturation * 100)}% ${round(lightness * 100)}%`;
}

function paint(selector: string, { accent, tint }: Colors): string {
  return `${selector} { --palette-accent: ${hslParts(accent)}; --palette-accent-tint: ${hslParts(tint)}; }`;
}

export function accentCss(): string {
  const fallback = ACCENTS.find((accent) => accent.key === DEFAULT_ACCENT)!;
  return [
    paint(':root', fallback.light),
    paint(':root.dark', fallback.dark),
    ...ACCENTS.map((accent) => paint(`:root[data-accent="${accent.key}"]`, accent.light)),
    ...ACCENTS.map((accent) => paint(`:root.dark[data-accent="${accent.key}"]`, accent.dark)),
  ].join('\n');
}

// Null when storage is blocked or holds no accent we know.
export function storedAccent(): AccentKey | null {
  try {
    const value = window.localStorage.getItem(ACCENT_STORAGE_KEY);
    return ACCENTS.find((accent) => accent.key === value)?.key ?? null;
  } catch {
    return null;
  }
}

export function showAccent(accent: AccentKey): void {
  document.documentElement.setAttribute('data-accent', accent);
}

// The html attribute is the accent in use, even when storage cannot hold it.
export function shownAccent(): AccentKey {
  return toAccent(document.documentElement.getAttribute('data-accent'));
}

export function watchAccent(changed: () => void): () => void {
  const observer = new MutationObserver(changed);
  observer.observe(document.documentElement, { attributeFilter: ['data-accent'] });
  return () => observer.disconnect();
}

export function chooseAccent(accent: AccentKey): void {
  showAccent(accent);
  try {
    window.localStorage.setItem(ACCENT_STORAGE_KEY, accent);
  } catch {
    // Blocked storage keeps the choice for this page only.
  }
}

// Runs in the head, so the first paint already has the stored accent.
export function accentScript(): string {
  const keys = JSON.stringify(ACCENTS.map((accent) => accent.key));
  return `!function(){var accent;try{accent=window.localStorage.getItem('${ACCENT_STORAGE_KEY}')}catch(error){}document.documentElement.setAttribute('data-accent',${keys}.indexOf(accent)>-1?accent:'${DEFAULT_ACCENT}')}()`;
}
