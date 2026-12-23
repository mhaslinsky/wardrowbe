/** Ink that stands bare on the picture. `data-<corner>` on the stage says what is under each corner. */
export const PHOTO_TEXT = {
  tl: 'text-photo-ink [text-shadow:0_0_6px_hsl(var(--photo-paper)),0_0_2px_hsl(var(--photo-paper))] group-data-[tl=dark]/stage:[text-shadow:none] group-data-[tl=light]/stage:text-photo-paper group-data-[tl=light]/stage:[text-shadow:none]',
  tr: 'text-photo-ink [text-shadow:0_0_6px_hsl(var(--photo-paper)),0_0_2px_hsl(var(--photo-paper))] group-data-[tr=dark]/stage:[text-shadow:none] group-data-[tr=light]/stage:text-photo-paper group-data-[tr=light]/stage:[text-shadow:none]',
  bl: 'text-photo-ink [text-shadow:0_0_6px_hsl(var(--photo-paper)),0_0_2px_hsl(var(--photo-paper))] group-data-[bl=dark]/stage:[text-shadow:none] group-data-[bl=light]/stage:text-photo-paper group-data-[bl=light]/stage:[text-shadow:none]',
  br: 'text-photo-ink [text-shadow:0_0_6px_hsl(var(--photo-paper)),0_0_2px_hsl(var(--photo-paper))] group-data-[br=dark]/stage:[text-shadow:none] group-data-[br=light]/stage:text-photo-paper group-data-[br=light]/stage:[text-shadow:none]',
};

export type Corner = keyof typeof PHOTO_TEXT;
/** Which ink to use: dark ink on a light picture, light ink on a dark one. */
export type Ink = 'dark' | 'light';

// Relative luminance of the two inks: photo-ink and photo-paper (WCAG 2).
const DARK_INK = 0.011;
const LIGHT_INK = 1;

export function inkFor(luminance: number): Ink {
  const contrast = (first: number, second: number) => (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05);
  return contrast(luminance, DARK_INK) >= contrast(luminance, LIGHT_INK) ? 'dark' : 'light';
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
      const x = corner.endsWith('l') ? 0 : clientWidth - WIDTH;
      const y = corner.startsWith('t') ? 0 : clientHeight - HEIGHT[corner];
      context.clearRect(0, 0, 16, 16);
      context.drawImage(image, (x - left) / scale, y / scale, WIDTH / scale, HEIGHT[corner] / scale, 0, 0, 16, 16);
      const { data } = context.getImageData(0, 0, 16, 16);
      let total = 0;
      for (let offset = 0; offset < data.length; offset += 4) {
        const [red, green, blue] = [0, 1, 2].map((channel) => {
          const value = data[offset + channel] / 255;
          return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
        });
        total += 0.2126 * red + 0.7152 * green + 0.0722 * blue;
      }
      return inkFor(total / (data.length / 4));
    };
    return { tl: measure('tl'), tr: measure('tr'), bl: measure('bl'), br: measure('br') };
  } catch {
    return;
  }
}
