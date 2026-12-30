#!/usr/bin/env node
// Prints function spans, parameter counts, complexity and swallowed catch blocks per file as JSON, parsed with the repo's own typescript.
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';

const [repo, ...files] = process.argv.slice(2);
let ts;
try {
  ts = createRequire(path.join(path.resolve(repo), 'noop.js'))('typescript');
} catch (err) {
  console.error(err.message);
  process.exit(3);
}
const LOGGER = /^(console|logger|log)\./;

function nameOf(node, sf) {
  if (node.name) return node.name.getText(sf);
  const p = node.parent;
  if (p && (ts.isVariableDeclaration(p) || ts.isPropertyAssignment(p) || ts.isPropertyDeclaration(p)) && p.name) return p.name.getText(sf);
  if (p && ts.isBinaryExpression(p) && p.right === node) return p.left.getText(sf);
  return '<anonymous>';
}

const BRANCH_OPERATORS = new Set(['AmpersandAmpersandToken', 'BarBarToken', 'QuestionQuestionToken']);

function complexity(fn) {
  let count = 1;
  const visit = (n) => {
    if (ts.isFunctionLike(n)) return;
    if (ts.isIfStatement(n) || ts.isConditionalExpression(n) || ts.isCaseClause(n) || ts.isCatchClause(n)
      || ts.isForStatement(n) || ts.isForInStatement(n) || ts.isForOfStatement(n) || ts.isWhileStatement(n) || ts.isDoStatement(n)) count += 1;
    if (ts.isBinaryExpression(n) && BRANCH_OPERATORS.has(ts.SyntaxKind[n.operatorToken.kind])) count += 1;
    ts.forEachChild(n, visit);
  };
  ts.forEachChild(fn.body, visit);
  return count;
}

const out = {};
for (const file of files) {
  const text = fs.readFileSync(file, 'utf8');
  const sf = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true);
  const line = (pos) => sf.getLineAndCharacterOfPosition(pos).line + 1;
  const result = { lines: text.split('\n').length - (text.endsWith('\n') ? 1 : 0), functions: [], catches: [] };
  const visit = (n) => {
    if (ts.isFunctionLike(n) && n.body) result.functions.push({ name: nameOf(n, sf), start: line(n.getStart(sf)), end: line(n.getEnd()), params: n.parameters.length, complexity: complexity(n) });
    if (ts.isCatchClause(n)) {
      const body = n.block.statements;
      const logOnly = body.length > 0 && body.every((s) => ts.isExpressionStatement(s) && ts.isCallExpression(s.expression) && LOGGER.test(s.expression.expression.getText(sf)));
      if (!body.length) result.catches.push({ line: line(n.getStart(sf)), kind: 'empty-catch' });
      else if (logOnly) result.catches.push({ line: line(n.getStart(sf)), kind: 'log-only-catch' });
    }
    ts.forEachChild(n, visit);
  };
  visit(sf);
  out[file] = result;
}
console.log(JSON.stringify(out));
