import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';

const read = (file: string) => readFileSync(new URL(`../${file}`, import.meta.url), 'utf8');

// `hidden` makes its box a scroll container, so the sticky bar on top scrolls away with the page.
it('cuts sideways overflow without making the page or main a scroll container', () => {
  expect(read('app/globals.css')).toMatch(/html, body \{[^}]*overflow-x: clip;/);
  expect(read('app/dashboard/layout.tsx')).toMatch(/<main className="overflow-x-clip /);
});
