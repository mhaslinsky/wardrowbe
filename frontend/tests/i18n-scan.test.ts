// @vitest-environment node
import { createRequire } from 'node:module'
import { describe, expect, it } from 'vitest'

// Vite's SSR transform leaves the CLI shebang in the function body it evaluates.
const { scanSource, scanMessages } = createRequire(import.meta.url)('../scripts/i18n-scan.mjs') as {
  scanSource: (source: string, fileName: string) => { kind: string; value: string }[]
  scanMessages: (messages: object, fileName: string) => { kind: string; value: string }[]
}

function kinds(source: string) {
  return scanSource(source, 'component.tsx').map(({ kind, value }) => [kind, value])
}

describe('i18n scan', () => {
  it.each(['aria-label', 'title', 'alt', 'placeholder'])(
    'flags a one-word literal in %s, which the reader hears or sees as is',
    (attr) => {
      expect(kinds(`const A = () => <span ${attr}="required">*</span>`)).toEqual([
        [`attr:${attr}`, 'required'],
      ])
    },
  )

  it('flags a literal wrapped in an expression or a plain template', () => {
    expect(kinds('const A = () => <img alt={"photo"} />')).toEqual([['attr:alt', 'photo']])
    expect(kinds('const A = () => <img alt={`photo`} />')).toEqual([['attr:alt', 'photo']])
  })

  it('flags the literal text of a template with substitutions', () => {
    expect(kinds('const A = ({ n }) => <img alt={`Photo of ${n}`} />')).toEqual([
      ['attr:alt', 'Photo of'],
    ])
  })

  it('leaves translated, symbolic and brand attribute values alone', () => {
    expect(
      kinds(`const A = ({ t }) => (
        <>
          <img alt={t('photo')} />
          <a title="https://example.com" />
          <span aria-label="Twill" />
          <span title="--" />
          <img alt={\`\${name}\`} />
        </>
      )`),
    ).toEqual([])
  })

  it('flags the old product name in code and in message files', () => {
    expect(kinds('const A = () => <h1>wardrowbe</h1>')).toEqual([['jsx-text', 'wardrowbe']])
    expect(scanMessages({ nav: { brandName: 'Twill', greeting: 'Welcome to Wardrowbe!' } }, 'nav.json')).toEqual([
      expect.objectContaining({ kind: 'old-name', value: 'nav.greeting: Welcome to Wardrowbe!' }),
    ])
  })

  it('still treats identifier-like literals as non-copy outside the text attributes', () => {
    expect(kinds('const A = () => <div className="required" data-state="open" />')).toEqual([])
  })
})
