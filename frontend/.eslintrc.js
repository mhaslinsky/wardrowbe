// A class that names a palette color, black, white or a literal value ignores the mode and the accent.
const PREFIXES = 'bg|text|border(-[trblxyse])?|ring(-offset)?|fill|stroke|from|via|to|shadow|outline|decoration|divide|placeholder|accent|caret';
const PALETTE = 'slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose';
const FIXED = `(^|[^a-z0-9-])(${PREFIXES})-((white|black)(?![a-z-])|(${PALETTE})-[0-9]+|\\[(color:)?(#|(rgb|hsl)a?\\((?!var)))`;
const message =
  'Fixed color. Use a token: success, warning, information, danger, highlight, muted, foreground, background, photo-ink or photo-paper (app/globals.css).';

module.exports = {
  extends: ['next/core-web-vitals'],
  overrides: [
    {
      files: ['app/**/*.{ts,tsx}', 'components/**/*.{ts,tsx}'],
      rules: {
        'no-restricted-syntax': [
          'error',
          { selector: `Literal[value=/${FIXED}/]`, message },
          { selector: `TemplateElement[value.raw=/${FIXED}/]`, message },
        ],
      },
    },
  ],
};
