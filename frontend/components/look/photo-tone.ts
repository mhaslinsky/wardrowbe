/** Ink that stands bare on the picture. `data-<corner>` on the stage says what is under each corner. */
export const PHOTO_TEXT = {
  tl: 'text-photo-ink [text-shadow:0_0_6px_hsl(var(--photo-paper)),0_0_2px_hsl(var(--photo-paper))] group-data-[tl=dark]/stage:[text-shadow:none] group-data-[tl=light]/stage:text-photo-paper group-data-[tl=light]/stage:[text-shadow:none]',
  tr: 'text-photo-ink [text-shadow:0_0_6px_hsl(var(--photo-paper)),0_0_2px_hsl(var(--photo-paper))] group-data-[tr=dark]/stage:[text-shadow:none] group-data-[tr=light]/stage:text-photo-paper group-data-[tr=light]/stage:[text-shadow:none]',
  bl: 'text-photo-ink [text-shadow:0_0_6px_hsl(var(--photo-paper)),0_0_2px_hsl(var(--photo-paper))] group-data-[bl=dark]/stage:[text-shadow:none] group-data-[bl=light]/stage:text-photo-paper group-data-[bl=light]/stage:[text-shadow:none]',
  br: 'text-photo-ink [text-shadow:0_0_6px_hsl(var(--photo-paper)),0_0_2px_hsl(var(--photo-paper))] group-data-[br=dark]/stage:[text-shadow:none] group-data-[br=light]/stage:text-photo-paper group-data-[br=light]/stage:[text-shadow:none]',
};

export type Corner = keyof typeof PHOTO_TEXT;
/** `busy`: neither ink reads bare everywhere in the corner, so the words keep their glow. */
export type Ink = 'dark' | 'light' | 'busy';

// Relative luminance of the two inks: photo-ink and photo-paper (WCAG 2).
const DARK_INK = 0.011;
const LIGHT_INK = 1;

/** Takes the luminance of every sample under the words. */
export function inkFor(samples: number[]): Ink {
  const contrast = (first: number, second: number) => (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05);
  const mean = samples.reduce((total, sample) => total + sample, 0) / samples.length;
  const ink = contrast(mean, DARK_INK) >= contrast(mean, LIGHT_INK) ? 'dark' : 'light';
  // The twentieth of the samples that suit the ink least may be anything.
  const sorted = [...samples].sort((first, second) => (ink === 'dark' ? first - second : second - first));
  const worst = sorted[Math.floor(sorted.length / 20)];
  return contrast(worst, ink === 'dark' ? DARK_INK : LIGHT_INK) >= 4.5 ? ink : 'busy';
}

// Where the words of each corner sit, in screen pixels.
const WIDTH = 132;
const HEIGHT: Record<Corner, number> = { tl: 92, tr: 76, bl: 104, br: 60 };

/** Undefined when the picture cannot be read. It is shown `object-cover object-top`. */
export function measureInks(image: HTMLImageElement): Record<Corner, Ink> | undefined {
  const { naturalWidth, naturalHeight, clientWidth, clientHeight } = image;
  if (!naturalWidth || !naturalHeight || !clientWidth || !clientHeight) return;
  const scale = Math.max(clientWidth / naturalWidth, clientHeight / naturalHeight);
  const left = (clientWidth - naturalWidth * scale) / 2;
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 16;
  try {
    const context = canvas.getContext('2d', { willReadFrequently: true });
    if (!context) return;
    const measure = (corner: Corner): Ink => {
      const cornerLeft = corner.endsWith('l') ? 0 : clientWidth - WIDTH;
      const cornerTop = corner.startsWith('t') ? 0 : clientHeight - HEIGHT[corner];
      context.clearRect(0, 0, 16, 16);
      context.drawImage(image, (cornerLeft - left) / scale, cornerTop / scale, WIDTH / scale, HEIGHT[corner] / scale, 0, 0, 16, 16);
      const { data } = context.getImageData(0, 0, 16, 16);
      const samples: number[] = [];
      for (let offset = 0; offset < data.length; offset += 4) {
        const [red, green, blue] = [0, 1, 2].map((channel) => {
          const value = data[offset + channel] / 255;
          return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
        });
        samples.push(0.2126 * red + 0.7152 * green + 0.0722 * blue);
      }
      return inkFor(samples);
    };
    return { tl: measure('tl'), tr: measure('tr'), bl: measure('bl'), br: measure('br') };
  } catch {
    return;
  }
}
