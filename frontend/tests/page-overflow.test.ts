import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';

const read = (file: string) => readFileSync(`${process.cwd()}/${file}`, 'utf8');

// `hidden` makes its box a scroll container, so the sticky bar on top scrolls away with the page.
it('writes overflow-x: clip, not hidden, in the source for the page and main', () => {
  expect(read('app/globals.css')).toMatch(/html, body \{[^}]*overflow-x: clip;/);
  expect(read('app/dashboard/layout.tsx')).toMatch(/<main className="overflow-x-clip /);
});
