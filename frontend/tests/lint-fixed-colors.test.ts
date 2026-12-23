// @vitest-environment node
// @ts-expect-error ESLint 8 ships no types
import { ESLint } from 'eslint';
import { describe, expect, it } from 'vitest';

const eslint = new ESLint();

async function refused(code: string): Promise<boolean> {
  const [result] = await eslint.lintText(code, { filePath: 'components/sample.tsx' });
  expect(result.fatalErrorCount).toBe(0);
  return result.messages.some((message: { ruleId: string | null }) => message.ruleId === 'no-restricted-syntax');
}

describe('the fixed color lint rule', () => {
  it.each([
    'text-green-600',
    'dark:bg-red-950',
    '[&>div]:bg-amber-500',
    'hover:!border-blue-400',
    'bg-black/60',
    'text-white',
    'border-t-zinc-200',
    'bg-[#ff0000]',
    'text-[rgb(0,0,0)]',
  ])('refuses %s in a string and in a template', async (name) => {
    expect(await refused(`export const classes = '${name}';`)).toBe(true);
    expect(await refused(`export const classes = (extra: string) => \`${name} \${extra}\`;`)).toBe(true);
  });

  it.each(['text-success', 'bg-photo-ink/60', 'bg-[hsl(var(--plate))]', 'whitespace-nowrap', '#C44536'])(
    'passes %s',
    async (name) => {
      expect(await refused(`export const classes = '${name}';`)).toBe(false);
    },
  );
});
