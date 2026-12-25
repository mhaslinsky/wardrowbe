/** Ink that stands bare on the picture. `data-<corner>` on the stage says what is under each corner. */
export const PHOTO_TEXT = {
  tl: 'text-photo-ink [text-shadow:0_0_6px_hsl(var(--photo-paper)),0_0_2px_hsl(var(--photo-paper))] group-data-[tl=dark]/stage:[text-shadow:none] group-data-[tl=light]/stage:text-photo-paper group-data-[tl=light]/stage:[text-shadow:none] group-data-[tl=plate]/stage:text-plate-foreground group-data-[tl=plate]/stage:[text-shadow:none]',
  tr: 'text-photo-ink [text-shadow:0_0_6px_hsl(var(--photo-paper)),0_0_2px_hsl(var(--photo-paper))] group-data-[tr=dark]/stage:[text-shadow:none] group-data-[tr=light]/stage:text-photo-paper group-data-[tr=light]/stage:[text-shadow:none] group-data-[tr=plate]/stage:text-plate-foreground group-data-[tr=plate]/stage:[text-shadow:none]',
  bl: 'text-photo-ink [text-shadow:0_0_6px_hsl(var(--photo-paper)),0_0_2px_hsl(var(--photo-paper))] group-data-[bl=dark]/stage:[text-shadow:none] group-data-[bl=light]/stage:text-photo-paper group-data-[bl=light]/stage:[text-shadow:none] group-data-[bl=plate]/stage:text-plate-foreground group-data-[bl=plate]/stage:[text-shadow:none]',
  br: 'text-photo-ink [text-shadow:0_0_6px_hsl(var(--photo-paper)),0_0_2px_hsl(var(--photo-paper))] group-data-[br=dark]/stage:[text-shadow:none] group-data-[br=light]/stage:text-photo-paper group-data-[br=light]/stage:[text-shadow:none] group-data-[br=plate]/stage:text-plate-foreground group-data-[br=plate]/stage:[text-shadow:none]',
};

export type Corner = keyof typeof PHOTO_TEXT;
/** Which ink to use: dark on a light picture, light on a dark one, the plate's own without a picture. */
export type Ink = 'dark' | 'light' | 'plate';
export type Edge = 'top' | 'bottom';
type Rgb = [number, number, number];

/** One line of words, with the picture under it. `depth` runs from the edge (0) to the end of its shade (1). */
export interface Word {
  corner: Corner;
  large: boolean;
  pixels: { rgb: Rgb; depth: number }[];
}

/** The inks, and how strong the shade of each edge is (0 for none). */
export type Tone = Partial<Record<Corner, Ink>> & Record<Edge, number>;

// The shade keeps most of its strength to where the words end, then fades to nothing.
export const SHADE_WORDS_END = 0.75;
export const SHADE_AT_WORDS_END = 0.85;

function shadeAt(depth: number) {
  if (depth <= SHADE_WORDS_END) return 1 - (1 - SHADE_AT_WORDS_END) * (depth / SHADE_WORDS_END);
  return Math.max(0, SHADE_AT_WORDS_END * ((1 - depth) / (1 - SHADE_WORDS_END)));
}

// Relative luminance and contrast as WCAG 2 has them.
function luminance(rgb: Rgb) {
  const [red, green, blue] = rgb.map((channel) => {
    const value = channel / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

const contrast = (first: number, second: number) => (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05);

/** Whether all but the worst twentieth of a word's pixels stand out enough from the ink. */
function reads(word: Word, ink: number, under: number[]) {
  const worstFirst = under.map((value) => contrast(value, ink)).sort((first, second) => first - second);
  return worstFirst[Math.floor(worstFirst.length / 20)] >= (word.large ? 3 : 4.5);
}

/** `shade` is the color of the dark ink, which is also the shade's; the light ink is white. */
export function judge(words: Word[], shade: Rgb): Tone {
  const tone: Tone = { top: 0, bottom: 0 };
  const darkInk = luminance(shade);
  for (const edge of ['top', 'bottom'] as const) {
    const corners = (edge === 'top' ? ['tl', 'tr'] : ['bl', 'br']) as Corner[];
    let mixed = false;
    for (const corner of corners) {
      const inCorner = words.filter((word) => word.corner === corner);
      if (!inCorner.length) continue;
      const under = inCorner.flatMap((word) => word.pixels.map(({ rgb }) => luminance(rgb)));
      const mean = under.reduce((total, value) => total + value, 0) / under.length;
      const ink: Ink = contrast(mean, darkInk) >= contrast(mean, 1) ? 'dark' : 'light';
      tone[corner] = ink;
      mixed ||= inCorner.some((word) => !reads(word, ink === 'dark' ? darkInk : 1, word.pixels.map(({ rgb }) => luminance(rgb))));
    }
    if (!mixed) continue;
    const onEdge = words.filter((word) => corners.includes(word.corner));
    // One ink for the whole edge may read everywhere, and then nothing needs shading.
    const bare = (['light', 'dark'] as const).find((ink) =>
      onEdge.every((word) => reads(word, ink === 'dark' ? darkInk : 1, word.pixels.map(({ rgb }) => luminance(rgb)))));
    for (const corner of corners) if (onEdge.some((word) => word.corner === corner)) tone[corner] = bare ?? 'light';
    if (bare) continue;
    const enough = (strength: number) => onEdge.every((word) => reads(word, 1, word.pixels.map(({ rgb, depth }) => {
      const cover = strength * shadeAt(depth);
      return luminance(rgb.map((channel, index) => channel * (1 - cover) + shade[index] * cover) as Rgb);
    })));
    let step = 1;
    while (step < 20 && !enough(step / 20)) step += 1;
    tone[edge] = step / 20;
  }
  return tone;
}

export interface Measured extends Tone {
  /** How far each shade reaches from its edge, in pixels. */
  topHeight: number;
  bottomHeight: number;
}

// Enough to find the worst twentieth of a line, and cheap on a slow phone.
const SAMPLES_ACROSS = 64;
const SAMPLES_DOWN = 16;

/** The last measurement, so that nothing is read again while nothing it depends on has moved. */
export interface Measurement {
  key: string;
  result: Measured;
}

/**
 * The words are the text inside the stage's `data-words` corners; the picture is shown
 * `object-contain`, on its own background. Undefined when the picture cannot be read.
 */
export function measureWords(stage: HTMLElement, image: HTMLImageElement, shade: Rgb, last: { current?: Measurement }): Measured | undefined {
  const { naturalWidth, naturalHeight, clientWidth, clientHeight } = image;
  if (!naturalWidth || !naturalHeight || !clientWidth || !clientHeight) return;
  const scale = Math.min(clientWidth / naturalWidth, clientHeight / naturalHeight);
  const left = (clientWidth - naturalWidth * scale) / 2;
  const top = (clientHeight - naturalHeight * scale) / 2;
  const { backgroundColor } = getComputedStyle(image);
  try {
    const context = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
    if (!context) return;
    const frame = stage.getBoundingClientRect();
    const lines: { corner: Corner; large: boolean; box: DOMRect }[] = [];
    for (const holder of Array.from(stage.querySelectorAll<HTMLElement>('[data-words]'))) {
      const walker = document.createTreeWalker(holder, NodeFilter.SHOW_TEXT);
      for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        if (!node.textContent?.trim() || !node.parentElement) continue;
        const large = parseFloat(getComputedStyle(node.parentElement).fontSize) >= 24;
        const range = document.createRange();
        range.selectNodeContents(node);
        for (const box of Array.from(range.getClientRects())) lines.push({ corner: holder.dataset.words as Corner, large, box });
      }
    }
    const key = JSON.stringify([image.src, backgroundColor, clientWidth, clientHeight, shade, lines.map(({ corner, large, box }) =>
      [corner, large, box.left - frame.left, box.top - frame.top, box.width, box.height].map((part) => (typeof part === 'number' ? Math.round(part) : part)))]);
    if (last.current?.key === key) return last.current.result;
    const fromEdge = (corner: Corner, position: number) => (corner.startsWith('t') ? position - frame.top : frame.bottom - position);
    const reach = (letter: string) => Math.max(0, ...lines.filter(({ corner }) => corner.startsWith(letter))
      .map(({ corner, box }) => fromEdge(corner, corner.startsWith('t') ? box.bottom : box.top)));
    const topHeight = Math.round(reach('t') / SHADE_WORDS_END);
    const bottomHeight = Math.round(reach('b') / SHADE_WORDS_END);
    const words = lines.map(({ corner, large, box }): Word => {
      const width = Math.max(1, Math.min(SAMPLES_ACROSS, Math.round(box.width)));
      const height = Math.max(1, Math.min(SAMPLES_DOWN, Math.round(box.height)));
      context.canvas.width = width;
      context.canvas.height = height;
      // Averaging neighbors would hide the worst pixels, so each sample is one of them.
      context.imageSmoothingEnabled = false;
      context.fillStyle = backgroundColor;
      context.fillRect(0, 0, width, height);
      context.drawImage(image, (box.left - frame.left - left) / scale, (box.top - frame.top - top) / scale, box.width / scale, box.height / scale, 0, 0, width, height);
      const { data } = context.getImageData(0, 0, width, height);
      const edgeHeight = corner.startsWith('t') ? topHeight : bottomHeight;
      const pixels = Array.from({ length: data.length / 4 }, (_, index) => ({
        rgb: [data[index * 4], data[index * 4 + 1], data[index * 4 + 2]] as Rgb,
        depth: fromEdge(corner, box.top + (Math.floor(index / width) + 0.5) * (box.height / height)) / edgeHeight,
      }));
      return { corner, large, pixels };
    });
    const result = { ...judge(words, shade), topHeight, bottomHeight };
    last.current = { key, result };
    return result;
  } catch {
    return;
  }
}
