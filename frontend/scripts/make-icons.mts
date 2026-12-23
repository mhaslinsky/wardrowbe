#!/usr/bin/env node
/** Writes every app icon from public/logo.svg. Run it after changing the drawing. */
import { readFile, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import sharp from 'sharp';

const publicRoot = resolve(import.meta.dirname, '../public');
const rounded = await readFile(`${publicRoot}/logo.svg`, 'utf8');
const square = rounded.replace(/ rx="\d+"/, '');
if (square === rounded) throw new Error('logo.svg has no rounded background to square off');

const render = (svg: string, size: number) =>
  sharp(Buffer.from(svg), { density: (72 * size) / 100 }).resize(size, size).png({ compressionLevel: 9 }).toBuffer();

const small = [16, 32, 48];
const icons = new Map<number, Buffer>();
for (const size of [...small, 96, 128, 192, 256, 512]) {
  const png = await render(rounded, size);
  icons.set(size, png);
  await writeFile(`${publicRoot}/icon-${size}.png`, png);
}
// Phones cut their own corners, so these two fill the whole square.
await writeFile(`${publicRoot}/apple-touch-icon.png`, await render(square, 180));
await writeFile(`${publicRoot}/icon-maskable-512.png`, await render(square, 512));

const header = Buffer.alloc(6 + 16 * small.length);
header.writeUInt16LE(1, 2);
header.writeUInt16LE(small.length, 4);
let offset = header.length;
small.forEach((size, index) => {
  const entry = 6 + 16 * index;
  const { length } = icons.get(size)!;
  header.writeUInt8(size, entry);
  header.writeUInt8(size, entry + 1);
  header.writeUInt16LE(1, entry + 4);
  header.writeUInt16LE(32, entry + 6);
  header.writeUInt32LE(length, entry + 8);
  header.writeUInt32LE(offset, entry + 12);
  offset += length;
});
await writeFile(`${publicRoot}/favicon.ico`, Buffer.concat([header, ...small.map((size) => icons.get(size)!)]));
console.log(`Wrote ${icons.size + 3} icons`);
