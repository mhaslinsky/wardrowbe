import { readdirSync, readFileSync } from 'node:fs';
import ts from 'typescript';
import { expect, it } from 'vitest';

it.each(['en', 'de', 'fr', 'it', 'ja', 'ko', 'zh-CN', 'zh-TW'])('R1-7: %s approximate location notice includes the reason', (locale) => {
  const catalog = JSON.parse(readFileSync(`messages/${locale}/settings.json`, 'utf8'));
  expect(catalog.location.approximateDetectedWithReason).toContain('{reason}');
});

it('R1-9: changed event handlers use descriptive parameter names', () => {
  const parameters: string[] = [];
  const visit = (node: ts.Node, source: ts.SourceFile) => {
    if (ts.isJsxAttribute(node) && node.name.getText(source) === 'onChange' && node.initializer && ts.isJsxExpression(node.initializer) && node.initializer.expression && ts.isArrowFunction(node.initializer.expression)) {
      parameters.push(...node.initializer.expression.parameters.map((parameter) => parameter.name.getText(source)));
    }
    ts.forEachChild(node, (child) => visit(child, source));
  };
  for (const file of readdirSync('components/settings')) {
    const source = ts.createSourceFile(file, readFileSync(`components/settings/${file}`, 'utf8'), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
    visit(source, source);
  }
  expect(parameters).toContain('event');
  expect(parameters).not.toContain('e');
});
