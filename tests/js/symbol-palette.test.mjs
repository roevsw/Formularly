import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  COMMON_MATH_SYMBOLS, isArchaicGreek, isDemotedSymbol, orderSymbols, symbolRank,
} from '../../app/js/core/symbol-palette.js';
import { styledChar } from '../../app/js/core/styled.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { setFontMetrics } from '../../app/js/core/metrics.js';
import { renderMathSvg } from '../../app/js/core/render.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const readJson = rel => JSON.parse(fs.readFileSync(path.join(ROOT, rel), 'utf8'));

setFontMetrics(readJson('app/data/font-metrics.json'));
const symbols = readJson('app/data/symbols.json').symbols;
const equations = readJson('app/data/equations.json');

test('palette common symbol list is complete and free of demoted characters', () => {
  assert.equal(COMMON_MATH_SYMBOLS.length, 120);
  assert.equal(new Set(COMMON_MATH_SYMBOLS).size, COMMON_MATH_SYMBOLS.length);
  assert.deepEqual(COMMON_MATH_SYMBOLS.slice(0, 9), ['π', '∞', '±', '∓', '×', '÷', '−', '√', '∛']);
  const byChar = new Map(symbols.map(s => [s.char, s]));
  for (const ch of COMMON_MATH_SYMBOLS) {
    assert.ok(byChar.has(ch), `missing symbol ${ch}`);
    assert.equal(isDemotedSymbol(byChar.get(ch)), false, `demoted common symbol ${ch}`);
  }
  for (const ch of ['#', '$', '%', '&', '_', '{', '|', '}', 'Ͱ', 'ͱ', 'Ͳ']) {
    assert.ok(byChar.has(ch), `missing demoted symbol ${ch}`);
    assert.equal(isDemotedSymbol(byChar.get(ch)), true, `expected demoted ${ch}`);
  }
  assert.equal(isArchaicGreek('α'), false);
  assert.equal(isArchaicGreek('Ω'), false);
  assert.equal(isArchaicGreek('Ͱ'), true);
  assert.equal(isArchaicGreek('Ͽ'), true);
});

test('palette opens with common maths symbols and pushes punctuation and archaic Greek to the end', () => {
  const ordered = orderSymbols(symbols);
  assert.equal(ordered.length, symbols.length);
  assert.deepEqual(new Set(ordered.map(s => s.char)), new Set(symbols.map(s => s.char)));
  assert.deepEqual(ordered.slice(0, 120).map(s => s.char), COMMON_MATH_SYMBOLS);
  const firstDemoted = ordered.findIndex(isDemotedSymbol);
  assert.ok(firstDemoted > 120);
  assert.ok(ordered.slice(firstDemoted).every(isDemotedSymbol));
  const tail = new Set(ordered.slice(firstDemoted).map(s => s.char));
  for (const ch of ['#', '$', '%', '&', '_', '{', '|', '}', 'Ͱ', 'ͱ', 'Ͳ']) assert.ok(tail.has(ch), ch);
  assert.ok(symbolRank('π') < symbolRank('¬'));
  assert.ok(symbolRank('¬') < symbolRank('#'));
  // Data order is kept within each rank group.
  const sample = [{ char: '#' }, { char: 'β' }, { char: 'α' }, { char: '|' }];
  assert.deepEqual(orderSymbols(sample).map(s => s.char), ['α', 'β', '#', '|']);
});

test('Greek filter still opens with standard Greek letters', () => {
  const greek = symbols.filter(s => s.block === 'Greek and Coptic');
  const ordered = orderSymbols(greek);
  const firstArchaic = ordered.findIndex(s => isArchaicGreek(s.char));
  assert.ok(firstArchaic > 40);
  const before = ordered.slice(0, firstArchaic).map(s => s.char);
  for (const ch of ['π', 'α', 'β', 'γ', 'θ', 'λ', 'μ', 'σ', 'ω', 'Γ', 'Δ', 'Ω']) {
    assert.ok(before.includes(ch), ch);
  }
  assert.ok(ordered.slice(firstArchaic).every(s => isArchaicGreek(s.char)));
  for (const ch of ['Ͱ', 'ͱ', 'Ͳ']) assert.ok(ordered.slice(firstArchaic).some(s => s.char === ch), ch);
});

test('Maxwell equation library entry contains all four differential equations', () => {
  const entry = equations.equations.find(e => e.title === "Maxwell's equations (differential)");
  assert.ok(entry, 'Maxwell entry missing');
  assert.equal(entry.category, 'Physics');
  assert.equal(equations.count, equations.equations.length);
  assert.ok(equations.equations.some(e => e.title === "Ampère-Maxwell law"));
  assert.ok(equations.equations.some(e => e.title === "Faraday's law"));
  const latex = entry.latex;
  // Gauss's law for electricity
  assert.match(latex, /\\nabla\\cdot\\mathbf\{E\}\s*&=\s*\\frac\{\\rho\}\{\\varepsilon_0\}/);
  // Gauss's law for magnetism
  assert.match(latex, /\\nabla\\cdot\\mathbf\{B\}\s*&=\s*0/);
  // Faraday's law of induction
  assert.match(latex, /\\nabla\\times\\mathbf\{E\}\s*&=\s*-\\frac\{\\partial\\mathbf\{B\}\}\{\\partial t\}/);
  // Ampère–Maxwell law
  assert.match(latex, /\\nabla\\times\\mathbf\{B\}\s*&=\s*\\mu_0\\mathbf\{J\}\s*\+\s*\\mu_0\\varepsilon_0\\frac\{\\partial\\mathbf\{E\}\}\{\\partial t\}/);

  const { doc, warnings } = parseLatex(latex);
  assert.deepEqual(warnings, []);
  assert.equal(doc.children.length, 1);
  const matrix = doc.children[0];
  assert.equal(matrix.type, 'matrix');
  assert.equal(matrix.rows.length, 2);
  assert.ok(matrix.rows.every(row => row.cells.length === 4));

  const serialized = toLatex(doc);
  assert.equal((serialized.match(/\\nabla/g) || []).length, 4);
  assert.match(serialized, /\\nabla\s*\\cdot\s*\\mathbf\{E\}/);
  assert.match(serialized, /\\nabla\s*\\cdot\s*\\mathbf\{B\}/);
  assert.match(serialized, /\\nabla\s*\\times\s*\\mathbf\{E\}/);
  assert.match(serialized, /\\nabla\s*\\times\s*\\mathbf\{B\}/);
  assert.match(serialized, /\\mu\s*_\{?0\}?\s*\\mathbf\{J\}/);
  assert.deepEqual(parseLatex(serialized).warnings, []);

  const rendered = renderMathSvg(doc, { fontSize: 18, editing: false, padding: 0.14, color: 'currentColor' });
  assert.ok(rendered.svg.startsWith('<svg'));
  assert.ok(rendered.width > 0 && rendered.height > 0);
});

test('every library entry parses and renders', () => {
  for (const entry of equations.equations) {
    const { doc, warnings } = parseLatex(entry.latex);
    assert.deepEqual(warnings, [], `${entry.id} ${entry.title}`);
    const rendered = renderMathSvg(doc, { fontSize: 18, editing: false, padding: 0.14, color: 'currentColor' });
    assert.ok(rendered.svg.startsWith('<svg'), `${entry.id} ${entry.title}`);
  }
});

test('letterlike styled characters return their Unicode glyphs', () => {
  assert.equal(styledChar('R', 'blackboard'), 'ℝ');
  assert.equal(styledChar('N', 'blackboard'), 'ℕ');
  assert.equal(styledChar('C', 'blackboard'), 'ℂ');
  assert.equal(styledChar('L', 'script'), 'ℒ');
  assert.equal(styledChar('e', 'script'), 'ℯ');
  assert.equal(styledChar('R', 'fraktur'), 'ℜ');
  assert.equal(styledChar('C', 'fraktur'), 'ℭ');
  assert.equal(styledChar('A', 'script'), '𝒜');
  const { doc, warnings } = parseLatex('\\mathbb{R}^n \\to \\mathbb{C}');
  assert.deepEqual(warnings, []);
  assert.ok(renderMathSvg(doc, { fontSize: 18 }).svg.startsWith('<svg'));
});
