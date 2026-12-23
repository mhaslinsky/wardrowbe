import { readdirSync, readFileSync } from 'node:fs';
import { expect, it } from 'vitest';

it('calls saved outfits by the word on the bar in every language', () => {
  const left = readdirSync('messages').flatMap((locale) => readdirSync(`messages/${locale}`).flatMap((file) =>
    Array.from(readFileSync(`messages/${locale}/${file}`, 'utf8').matchAll(/: "[^"\n]*(?:look ?book|ルックブック|룩북|造型[册冊])[^\n]*"/gi), () => `${locale}/${file}`)));
  expect(left).toEqual([]);
});
