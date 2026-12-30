#!/usr/bin/env node
// Mutation check for TypeScript and JavaScript: mutants only on changed lines, judged by the repo's own vitest.
import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { parseArgs } from 'node:util';

const SWAP = { '===': '!==', '!==': '===', '==': '!=', '!=': '==', '<': '<=', '<=': '<', '>': '>=', '>=': '>',
  '&&': '||', '||': '&&', '??': '&&', '+': '-', '-': '+', '*': '/', '/': '*' };
// The same extensions as SCRIPT_EXTENSIONS in ui_lint.py, and its built-file skips.
const SOURCE = /\.([cm]?ts|tsx|[cm]?js|jsx)$/;
const SKIP = /(\.d\.ts|\.(test|spec)\.[cm]?[jt]sx?|\.config\.[cm]?[jt]s)$/;
const SKIP_JS = /((^|\/)(dist|build|vendor|node_modules|coverage|__generated__|tests?|__tests__|e2e)\/.*|[.-]min|\.(gen|generated|bundle))\.[cm]?jsx?$/;

const { values: a } = parseArgs({ options: {
  repo: { type: 'string' }, base: { type: 'string' }, tests: { type: 'string', multiple: true },
  'max-mutants': { type: 'string', default: '300' }, timeout: { type: 'string', default: '20' } } });
const repo = path.resolve(a.repo);
const git = (...args) => execFileSync('git', ['-C', repo, ...args], { encoding: 'utf8', maxBuffer: 1 << 26 });

function changedLines(diff) {
  const out = {};
  let file = null;
  for (const line of diff.split('\n')) {
    if (line.startsWith('+++ ')) file = line.startsWith('+++ b/') ? line.slice(6).replace(/\t$/, '') : null;
    const m = file && line.match(/^@@ -\S+ \+(\d+)(?:,(\d+))? @@/);
    if (!m) continue;
    const start = Number(m[1]);
    const count = m[2] === undefined ? 1 : Number(m[2]);
    for (let i = start; i < start + count; i++) (out[file] ??= new Set()).add(i);
  }
  return out;
}

function built(file) {
  if (!/\.([cm]?js|jsx)$/.test(file)) return false;
  const lines = fs.readFileSync(path.join(repo, file), 'utf8').split('\n');
  return lines.some((l, i) => l.length > 1000 || (i < 5 && l.includes('@generated')));
}

function changed() {
  const out = changedLines(git('-c', 'core.quotePath=false', 'diff', '-U0', '--no-color', '--no-ext-diff',
    '--src-prefix=a/', '--dst-prefix=b/', a.base, '--', '.'));
  const isSource = (f) => SOURCE.test(f) && !SKIP.test(f) && !SKIP_JS.test(f);
  // filtered before reading: an untracked entry can be a symlink to a folder, such as node_modules
  for (const f of git('ls-files', '-z', '--others', '--exclude-standard').split('\0').filter(isSource)) {
    const n = fs.readFileSync(path.join(repo, f), 'utf8').split('\n').length;
    out[f] = new Set(Array.from({ length: n }, (_, i) => i + 1));
  }
  return Object.fromEntries(Object.entries(out).filter(([f]) => isSource(f) && fs.existsSync(path.join(repo, f)) && !built(f)));
}

function mutantsFor(ts, file, text, lines) {
  const sf = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true);
  const found = [];
  const add = (start, end, replacement, op) => {
    const line = sf.getLineAndCharacterOfPosition(start).line + 1;
    if (lines.has(line)) found.push({ file, line, start, end, original: text.slice(start, end), replacement, op });
  };
  const inImport = (n) => { if (ts.isCallExpression(n.parent) && n.parent.expression.getText(sf) === 'require') return true; for (let p = n.parent; p; p = p.parent) if (ts.isImportDeclaration(p) || ts.isExportDeclaration(p) || ts.isTypeNode(p)) return true; return false; };
  const visit = (n) => {
    const k = ts.SyntaxKind;
    if (ts.isBinaryExpression(n)) {
      const t = n.operatorToken; const op = t.getText(sf);
      if (SWAP[op]) add(t.getStart(sf), t.getEnd(), SWAP[op], `${op} -> ${SWAP[op]}`);
    } else if (ts.isPrefixUnaryExpression(n) && n.operator === k.ExclamationToken) {
      add(n.getStart(sf), n.operand.getStart(sf), '', 'drop !');
    } else if (n.kind === k.TrueKeyword || n.kind === k.FalseKeyword) {
      const to = n.kind === k.TrueKeyword ? 'false' : 'true';
      add(n.getStart(sf), n.getEnd(), to, `${n.getText(sf)} -> ${to}`);
    } else if (ts.isReturnStatement(n) && n.expression) {
      add(n.expression.getStart(sf), n.expression.getEnd(), 'undefined', 'return undefined');
    } else if (ts.isStringLiteral(n) && n.text && !inImport(n) && !ts.isPropertyAssignment(n.parent) && !ts.isLiteralTypeNode(n.parent)) {
      add(n.getStart(sf), n.getEnd(), "''", 'empty string');
    }
    ts.forEachChild(n, visit);
  };
  visit(sf);
  return found;
}

function copyTree(work) {
  for (const f of git('ls-files', '-z', '-co', '--exclude-standard').split('\0').filter(Boolean)) {
    const src = path.join(repo, f);
    if (!fs.existsSync(src) || fs.lstatSync(src).isSymbolicLink()) continue;
    fs.mkdirSync(path.dirname(path.join(work, f)), { recursive: true });
    fs.copyFileSync(src, path.join(work, f));
  }
  fs.symlinkSync(fs.realpathSync(path.join(repo, 'node_modules')), path.join(work, 'node_modules'));
}

function vitest(work, file, timeoutMs) {
  const target = a.tests?.length ? ['run', ...a.tests] : ['related', file, '--run'];
  const r = spawnSync(path.join(work, 'node_modules/.bin/vitest'), [...target, '--bail=1', '--reporter=dot'],
    { cwd: work, encoding: 'utf8', timeout: timeoutMs, env: { ...process.env, CI: '1' } });
  const out = `${r.stdout ?? ''}${r.stderr ?? ''}`;
  if (/No test files found/i.test(out)) return 'no test';
  if (r.error?.code === 'ETIMEDOUT') return 'timeout';
  return r.status === 0 ? 'passed' : 'failed';
}

function main() {
  const lines = changed();
  const files = Object.keys(lines).sort();
  if (!files.length) { console.log('nothing to mutate: no changed TypeScript or JavaScript source lines'); return 0; }
  let ts;
  try {
    ts = createRequire(path.join(repo, 'package.json'))('typescript');
  } catch {
    console.log("mutation check not run: needs typescript in the repo's node_modules");
    return 2;
  }
  if (!fs.existsSync(path.join(repo, 'node_modules/.bin/vitest'))) {
    console.log('mutation check not run: only vitest projects are supported, not jest or node --test');
    return 2;
  }
  let all = files.flatMap((f) => mutantsFor(ts, f, fs.readFileSync(path.join(repo, f), 'utf8'), lines[f]));
  const max = Number(a['max-mutants']);
  const capped = all.length > max;
  all = all.slice(0, max);
  if (!all.length) { console.log(`nothing to mutate: no mutable expressions on the changed lines of ${files.join(', ')}`); return 0; }

  fs.mkdirSync(path.join(os.homedir(), '.cache'), { recursive: true });
  const work = fs.mkdtempSync(path.join(os.homedir(), '.cache', 'mutation-check-ts-'));
  const deadline = Date.now() + Number(a.timeout) * 60_000;
  let timedOut = false;
  try {
    copyTree(work);
    const baseline = {};
    for (const f of files) {
      const t0 = Date.now();
      baseline[f] = { status: vitest(work, f, 300_000), ms: Date.now() - t0 };
      if (baseline[f].status === 'failed') console.log(`BASELINE RED ${f}: its tests fail before any mutation; its mutants are not run`);
    }
    for (const m of all) {
      const b = baseline[m.file];
      if (b.status === 'no test') { m.status = 'no test'; continue; }
      if (b.status !== 'passed') { m.status = 'not run'; continue; }
      if (Date.now() > deadline) { timedOut = true; m.status = 'not run'; continue; }
      const target = path.join(work, m.file);
      const text = fs.readFileSync(target, 'utf8');
      fs.writeFileSync(target, text.slice(0, m.start) + m.replacement + text.slice(m.end));
      const r = vitest(work, m.file, Math.max(60_000, 3 * b.ms));
      fs.writeFileSync(target, text);
      m.status = r === 'passed' ? 'survived' : 'killed';
    }
  } finally {
    fs.rmSync(work, { recursive: true, force: true });
  }

  const n = (s) => all.filter((m) => m.status === s).length;
  console.log(`files: ${files.join(', ')}`);
  console.log(`mutants: ${all.length}  killed: ${n('killed')}  survived: ${n('survived')}  no test: ${n('no test')}  not run: ${n('not run')}`);
  if (capped) console.log(`CAPPED at --max-mutants ${max}: the changed lines have more mutants`);
  if (timedOut) console.log(`CAPPED by the ${a.timeout} minute wall-clock limit`);
  for (const m of all.filter((x) => x.status === 'survived')) console.log(`SURVIVED ${m.file}:${m.line} ${m.op}`);
  for (const m of all.filter((x) => x.status === 'no test')) console.log(`NO TEST ${m.file}:${m.line} ${m.op}`);
  if (n('not run') && !timedOut) return 2;
  return n('survived') + n('no test') ? 1 : 0;
}

process.exitCode = main();
