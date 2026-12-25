import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const metricsData = JSON.parse(fs.readFileSync(path.join(ROOT, 'app/data/font-metrics.json'), 'utf8'));
import { setFontMetrics } from '../../app/js/core/metrics.js';
import * as A from '../../app/js/core/ast.js';
import { parseLatex } from '../../app/js/core/latex.js';
import { layoutMath } from '../../app/js/core/layout.js';
import { renderMathSvg } from '../../app/js/core/render.js';
import { renderEquationMetrics } from '../../app/js/core/equation-object.js';
import * as F from '../../app/js/core/format-core.js';
import {
  DEFAULT_EQP, spacingFactory, spacingNumber, spacingPref, parseEqp, serializeEqp, mergeEqp, SPACING_UNITS,
} from '../../app/js/core/preferences.js';
import { SPACING_GROUPS, SPACING_CATALOG, SPACING_NAMES } from '../../app/js/core/pref-catalog.js';
import { linesNode } from '../../app/js/core/lines-align.js';

setFontMetrics(metricsData);

const close = (actual, expected, eps = 1e-6, message = '') =>
  assert.ok(Math.abs(actual - expected) <= eps, `${message} ${actual} vs ${expected}`);

const round = n => +Number(n).toFixed(6);

function sumLimitsLine() {
  const nary = {
    type: 'template', template: 'nary',
    props: { op: '∑', limits: 'auto', integral: false },
    slots: [
      [A.char('x')],
      [A.char('k', 'variable'), A.char('=', 'relation'), A.char('1', 'number')],
      [A.char('n', 'variable')], [], [],
    ],
  };
  const second = [...'x=1'].map(ch => A.char(ch, ch === '=' ? 'relation' : null));
  return A.createMath([linesNode([[nary], second])]);
}

function makeCases() {
  return {
    lines: () => sumLimitsLine(),
    pile: () => A.createMath([A.pile([[A.char('x')], [A.char('y')]], { align: 'c' })]),
    matrix: () => parseLatex('\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}').doc,
    matrixLines: () => parseLatex('\\begin{array}{c|c}1&2\\\\\\hline3&4\\end{array}').doc,
    piece: () => A.createMath([A.template('frac', [[A.char('a')], [A.char('b')]], { variant: 'piece' })]),
    preScript: () => A.createMath([A.template('scripts', [[A.char('x')], [A.char('i')], [A.char('2')], [], []], { tensor: true })]),
    scripts: () => parseLatex('x^{y^z}').doc,
    fracScript: () => A.createMath([A.template('scripts', [[A.template('frac', [[A.char('a')], [A.char('b')]], {})], [], [A.char('2')]], {})]),
    sub: () => parseLatex('x_{i_j}').doc,
    sum: () => parseLatex('\\sum_{k=1}^{n} x').doc,
    sumSide: () => parseLatex('\\sum\\nolimits_{k=1}^{n} x').doc,
    sumSideInline: () => parseLatex('\\sum\\nolimits_{k=1}^{n} x').doc,
    fraction: () => parseLatex('\\frac{a+b}{c-d}').doc,
    nestedFrac: () => parseLatex('\\frac{\\frac{a}{b}}{c}').doc,
    fence: () => parseLatex('\\left(\\frac{a}{b}\\right)').doc,
    fenceMiddle: () => A.createMath([A.template('fence', [[A.char('a')], [A.char('b')]], { left: '(', right: ')', middle: '|' })]),
    rootIndex: () => parseLatex('\\sqrt[3]{x+1}').doc,
    radical: () => parseLatex('\\sqrt{x+1}').doc,
    arrow: () => parseLatex('\\xrightarrow[below]{above} x').doc,
    brace: () => parseLatex('\\overbrace{a+b}^{n}').doc,
    box: () => parseLatex('\\boxed{x}').doc,
    strike: () => parseLatex('\\cancel{x}').doc,
    accent: () => parseLatex('\\hat{x}').doc,
    primeAccent: () => A.createMath([A.accent('prime', [A.char('f')])]),
    primeScript: () => parseLatex("f'(x)").doc,
    parens: () => parseLatex('(x)').doc,
    integralDisplay: () => parseLatex('\\int_{-\\infty}^{\\infty} e^{-x^2}\\,dx').doc,
    integralInline: () => parseLatex('\\int_{0}^{1} x\\,dx').doc,
    inlineSymbol: () => parseLatex('x^{\\infty}').doc,
  };
}

function layoutCase(cases, name, opts = {}) {
  const level = name === 'integralInline' || name === 'sumSideInline' ? 'T' : 'D';
  return layoutMath(cases[name](), { editing: false, level, ...opts });
}

function signature(layout) {
  return JSON.stringify([layout.w, layout.h, layout.d, layout.ops || []]);
}

const SPACING_CASE = {
  LineSpacing: 'lines',
  MatrixRowSpacing: 'matrix',
  MatrixColSpacing: 'matrix',
  LimLineSpacing: 'sumSide',
  SuperscriptHeight: 'scripts',
  SubscriptDepth: 'sub',
  SubSupGap: 'scripts',
  LimHeight: 'sum',
  LimDepth: 'sum',
  NumerHeight: 'fraction',
  DenomDepth: 'fraction',
  FractBarOver: 'fraction',
  FractBarThick: 'fraction',
  SubFractBarThick: 'nestedFrac',
  FractGap: 'fraction',
  FenceOver: 'fence',
  OperSpacing: 'fraction',
  NonOperSpacing: 'primeScript',
  CharWidth: 'scripts',
  MinGap: 'parens',
  VertRadGap: 'radical',
  HorizRadGap: 'radical',
  RadWidth: 'radical',
  EmbellGap: 'accent',
  PrimeHeight: 'primeAccent',
  BoxStrokeThick: 'box',
  StrikeThruThick: 'strike',
  MatrixLineThick: 'matrixLines',
  RadStrokeThick: 'radical',
  HorizFenceGap: 'fence',
  IntegralUpperGap: 'integralDisplay',
  IntegralUpperHeight: 'integralDisplay',
  IntegralLowerGap: 'integralDisplay',
  IntegralLowerShift: 'integralDisplay',
  IntegralBodyGap: 'integralDisplay',
  IntegralInlineUpperGap: 'integralInline',
  IntegralInlineUpperHeight: 'integralInline',
  IntegralInlineLowerGap: 'integralInline',
  IntegralInlineLowerShift: 'integralInline',
  IntegralInlineBodyGap: 'integralInline',
  LimitAboveGap: 'sum',
  LimitBelowGap: 'sum',
  LimitBesideGap: 'sumSide',
  OperatorBodyGap: 'sumSide',
  LimitMinHeight: 'sumSideInline',
  LimitMinDepth: 'sumSideInline',
  ScriptGap: 'fracScript',
  ScriptMinHeight: 'scripts',
  ScriptMinDepth: 'sub',
  ScriptLineGap: 'scripts',
  ScriptSideGap: 'preScript',
  RootIndexGap: 'rootIndex',
  RootIndexRaise: 'rootIndex',
  LabelGap: 'brace',
  ArrowLabelGap: 'arrow',
  FractionGap: 'fraction',
  PieceFractionGap: 'piece',
  FractionPad: 'fraction',
  FenceGap: 'fence',
  FencePad: 'fence',
  FenceMatrixGap: 'matrix',
};

function bumpSpacing(key) {
  const value = spacingNumber(DEFAULT_EQP.spacing[key], 0);
  if (Math.abs(value) < 1e-9) return key === 'CharWidth' ? 10 : 0.13;
  return value * 1.5;
}

test('factory spacing reproduces the 0.4.1.0 geometry measurements', () => {
  const cases = makeCases();
  const casesExpected = {
    fraction: [2.717444, 1.242, 0.726],
    matrix: [2.484, 1.238, 0.722],
    rootIndex: [3.126344, 0.8, 0.26],
    scripts: [1.11216, 0.9092, 0.14],
    sum: [2.0362, 1.64335, 1.22885],
    integralDisplay: [4.606597, 1.41805, 1.04125],
    integralInline: [3.095267, 1.203625, 0.780425],
  };
  for (const [name, expected] of Object.entries(casesExpected)) {
    const layout = layoutCase(cases, name);
    close(layout.w, expected[0], 1e-6, `${name} w`);
    close(layout.h, expected[1], 1e-6, `${name} h`);
    close(layout.d, expected[2], 1e-6, `${name} d`);
  }
  // Integral placement: the upper limit hugs the top hook and stands above
  // the sign; the lower limit sits under the sign; the body follows the
  // furthest-right part by 0.16 em.
  const display = layoutCase(cases, 'integralDisplay');
  const glyph = (layout, text) => layout.ops.find(op => op.t === 'text' && op.text === text);
  const sign = glyph(display, '∫');
  const upper = display.ops.filter(op => op.t === 'text' && op.text === '∞').sort((a, b) => a.y - b.y)[0];
  const lower = display.ops.filter(op => op.t === 'text' && op.text === '∞').sort((a, b) => a.y - b.y)[1];
  const body = glyph(display, '𝑒');
  close(sign.size, 1.7, 1e-9, 'integral sign size');
  close(upper.size, 0.58, 1e-9, 'integral limit size');
  close(upper.y, -1.03525, 1e-6, 'upper limit height');
  close(lower.y, 0.99485, 1e-6, 'lower limit position');
  close(upper.x, 1.20107, 1e-6, 'upper limit x');
  close(body.x, 1.91381, 1e-6, 'integrand starts after the limits');
  // Inline integrals use the same placement at their own sign size.
  const inline = layoutCase(cases, 'integralInline');
  close(glyph(inline, '∫').size, 1.25, 1e-9, 'inline integral size');
  close(glyph(inline, '0').size, 0.58, 1e-9, 'inline limit size');
  close(glyph(inline, '0').y, 0.768825, 1e-6, 'inline upper limit');
  close(glyph(inline, '1').y, -0.832425, 1e-6, 'inline lower limit');
  // The quadratic formula keeps its published 0.4.1.0 measurements.
  const quad = layoutMath(parseLatex('x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}').doc, { editing: false });
  close(quad.w, 8.935544, 1e-6, 'quadratic width');
  close(quad.h, 1.6132, 1e-6, 'quadratic height');
  close(quad.d, 0.726, 1e-6, 'quadratic depth');
});

test('every spacing preference changes the measured geometry', () => {
  const cases = makeCases();
  const keys = Object.keys(DEFAULT_EQP.spacing);
  for (const key of keys) {
    const name = SPACING_CASE[key];
    assert.ok(name, `no geometry case for ${key}`);
    const base = layoutCase(cases, name);
    const modified = layoutCase(cases, name, {
      spacing: { ...DEFAULT_EQP.spacing, [key]: bumpSpacing(key) },
    });
    assert.notEqual(signature(base), signature(modified), `${key} must change ${name} geometry`);
  }
});

test('spacing metadata gives plain names, units, groups and a factory value for every key', () => {
  const keys = Object.keys(DEFAULT_EQP.spacing);
  assert.equal(keys.length, 61, 'thirty classic values plus the user placement values');
  const grouped = SPACING_GROUPS.flatMap(group => group.keys);
  assert.deepEqual([...grouped].sort(), [...keys].sort());
  for (const key of keys) {
    const name = SPACING_NAMES[key];
    assert.ok(name && name.label && name.label !== key, `plain label for ${key}`);
    assert.ok(name.hint, `explanation for ${key}`);
    assert.ok(SPACING_UNITS[key], `unit for ${key}`);
    assert.equal(spacingFactory(key), spacingNumber(DEFAULT_EQP.spacing[key], 0));
  }
  assert.equal(SPACING_CATALOG.length, keys.length);
  assert.equal(spacingPref({ LineSpacing: { value: 200, unit: '%' } }, 'LineSpacing'), 200);
  assert.equal(spacingPref({}, 'LineSpacing'), 150);
  assert.equal(spacingPref({ IntegralBodyGap: { value: 0.4, unit: 'em' } }, 'IntegralBodyGap'), 0.4);
});

test('EQP files save and load every spacing value and size preference', () => {
  const text = serializeEqp(DEFAULT_EQP);
  const parsed = parseEqp(text);
  assert.equal(Object.keys(parsed.spacing).length, 61);
  assert.equal(parsed.spacing.LineSpacing.value, 150);
  assert.equal(parsed.spacing.LineSpacing.unit, '%');
  assert.equal(parsed.spacing.IntegralBodyGap.value, 0.16);
  assert.equal(parsed.spacing.IntegralBodyGap.unit, 'em');
  assert.equal(parsed.spacing.FractBarThick.value, 5);
  assert.equal(parsed.sizes.Script.value, 58);
  assert.equal(parsed.sizes.ScriptScript.value, 42);
  const merged = mergeEqp(DEFAULT_EQP, parsed);
  const baseDoc = parseLatex('\\int_{0}^{1} x^2\\,dx').doc;
  const base = layoutMath(baseDoc, { editing: false, spacing: DEFAULT_EQP.spacing, sizes: DEFAULT_EQP.sizes });
  const loaded = parseEqp([
    '[Sizes]', 'Full=18 pt', 'Script=70 %', 'ScriptScript=60 %', 'Symbol=200 %',
    '[Spacing]', 'LineSpacing=260 %', 'SuperscriptHeight=60 %', 'IntegralBodyGap=0.4 em',
    'FenceMatrixGap=0.3 em', 'LimitBesideGap=0.25 em', 'RootIndexRaise=0.6 em',
  ].join('\n'));
  const prefs = mergeEqp(DEFAULT_EQP, loaded);
  const changed = layoutMath(parseLatex('\\int_{0}^{1} x^2\\,dx').doc, {
    editing: false, spacing: prefs.spacing, sizes: prefs.sizes,
  });
  assert.notEqual(signature(base), signature(changed), 'loaded .eqp spacing and sizes redraw the equation');
  assert.equal(layoutMath(parseLatex('x^2').doc, { editing: false, sizes: prefs.sizes }).ops.find(o => o.text === '2').size, 0.7);
  assert.equal(layoutMath(parseLatex('x^2').doc, { editing: false, sizes: prefs.sizes }).fontSize, 36);
  // An older preset with only the original 30 values keeps the factory
  // values for the newer placement controls.
  const legacy = parseEqp('[Spacing]\nLineSpacing=200 %\nMatrixColSpacing=150 %\n');
  const legacyPrefs = mergeEqp(DEFAULT_EQP, legacy);
  assert.equal(legacyPrefs.spacing.IntegralBodyGap, 0.16);
  assert.equal(spacingPref(legacyPrefs.spacing, 'IntegralBodyGap'), 0.16);
  assert.equal(spacingPref(legacyPrefs.spacing, 'LineSpacing'), 200);
});

test('the seven defined sizes drive scripts, limits, operators and symbols', () => {
  const sizesWith = (key, value) => ({
    ...DEFAULT_EQP.sizes,
    [key]: { value, unit: key === 'Full' ? 'pt' : '%' },
  });
  const textOp = (layout, text) => layout.ops.find(op => op.t === 'text' && op.text === text);
  // Script and ScriptScript sizes for scripts and scripts of scripts.
  const scriptBase = layoutMath(parseLatex('x^{y^z}').doc, { editing: false, sizes: DEFAULT_EQP.sizes });
  const scriptBig = layoutMath(parseLatex('x^{y^z}').doc, { editing: false, sizes: sizesWith('Script', 80) });
  close(textOp(scriptBase, '𝑦').size, 0.58, 1e-9);
  close(textOp(scriptBig, '𝑦').size, 0.8, 1e-9);
  const deepBase = layoutMath(parseLatex('x^{y^z}').doc, { editing: false, sizes: DEFAULT_EQP.sizes });
  const deepBig = layoutMath(parseLatex('x^{y^z}').doc, { editing: false, sizes: sizesWith('ScriptScript', 60) });
  close(textOp(deepBase, '𝑧').size, 0.42, 1e-9);
  close(textOp(deepBig, '𝑧').size, 0.6, 1e-9);
  // Limits, arrow and brace labels follow the script size.
  const sumBase = layoutMath(parseLatex('\\sum_{k=1}^{n} x').doc, { editing: false, sizes: DEFAULT_EQP.sizes });
  const sumBig = layoutMath(parseLatex('\\sum_{k=1}^{n} x').doc, { editing: false, sizes: sizesWith('Script', 70) });
  close(textOp(sumBase, '𝑛').size, 0.58, 1e-9);
  close(textOp(sumBig, '𝑛').size, 0.7, 1e-9);
  const arrowBase = layoutMath(parseLatex('\\xrightarrow[below]{above} x').doc, { editing: false, sizes: DEFAULT_EQP.sizes });
  const arrowBig = layoutMath(parseLatex('\\xrightarrow[below]{above} x').doc, { editing: false, sizes: sizesWith('Script', 70) });
  const smallGlyphs = layout => layout.ops.filter(op => op.t === 'text' && op.size < 0.9);
  assert.ok(smallGlyphs(arrowBase).length >= 4, 'arrow labels present');
  assert.ok(smallGlyphs(arrowBase).every(op => Math.abs(op.size - 0.58) < 1e-9), 'arrow labels at script size');
  assert.ok(smallGlyphs(arrowBig).every(op => Math.abs(op.size - 0.7) < 1e-9), 'arrow labels follow Script size');
  const braceBase = layoutMath(parseLatex('\\overbrace{a+b}^{n}').doc, { editing: false, sizes: DEFAULT_EQP.sizes });
  const braceBig = layoutMath(parseLatex('\\overbrace{a+b}^{n}').doc, { editing: false, sizes: sizesWith('Script', 70) });
  close(textOp(braceBase, '𝑛').size, 0.58, 1e-9);
  close(textOp(braceBig, '𝑛').size, 0.7, 1e-9);
  // Root indexes follow the script-script size.
  const rootBase = layoutMath(parseLatex('\\sqrt[3]{x+1}').doc, { editing: false, sizes: DEFAULT_EQP.sizes });
  const rootBig = layoutMath(parseLatex('\\sqrt[3]{x+1}').doc, { editing: false, sizes: sizesWith('ScriptScript', 60) });
  close(textOp(rootBase, '3').size, 0.42, 1e-9);
  close(textOp(rootBig, '3').size, 0.6, 1e-9);
  // Big operators follow the Symbol size; symbols in scripts follow Sub-symbol.
  const symBase = layoutMath(parseLatex('\\sum_{k=1}^{n} x').doc, { editing: false, sizes: DEFAULT_EQP.sizes });
  const symBig = layoutMath(parseLatex('\\sum_{k=1}^{n} x').doc, { editing: false, sizes: sizesWith('Symbol', 300) });
  close(textOp(symBase, '∑').size, 1.45, 1e-9);
  close(textOp(symBig, '∑').size, 2.9, 1e-9);
  const subSymBase = layoutMath(parseLatex('x^{\\infty}').doc, { editing: false, sizes: DEFAULT_EQP.sizes });
  const subSymSmall = layoutMath(parseLatex('x^{\\infty}').doc, { editing: false, sizes: sizesWith('SubSymbol', 50) });
  close(textOp(subSymBase, '∞').size, 0.58, 1e-9);
  close(textOp(subSymSmall, '∞').size, 0.29, 1e-9);
  // User 1 and User 2 typesizes scale characters given those menu sizes.
  const userDoc = () => A.createMath([{ ...A.char('x', 'variable'), size: 'user1' }]);
  close(layoutMath(userDoc(), { editing: false, sizes: DEFAULT_EQP.sizes }).ops[0].size, 0.75, 1e-9);
  close(layoutMath(userDoc(), { editing: false, sizes: sizesWith('User1', 150) }).ops[0].size, 1.5, 1e-9);
  const user2Doc = () => A.createMath([{ ...A.char('x', 'variable'), size: 'user2' }]);
  close(layoutMath(user2Doc(), { editing: false, sizes: DEFAULT_EQP.sizes }).ops[0].size, 1.5, 1e-9);
  close(layoutMath(user2Doc(), { editing: false, sizes: sizesWith('User2', 100) }).ops[0].size, 1.0, 1e-9);
  // Full size sets the physical drawing size in layout and SVG.
  const fullBase = layoutMath(parseLatex('x').doc, { editing: false, sizes: DEFAULT_EQP.sizes });
  const fullBig = layoutMath(parseLatex('x').doc, { editing: false, sizes: sizesWith('Full', 18) });
  close(fullBase.fontSize, 24, 1e-9);
  close(fullBig.fontSize, 36, 1e-9);
  assert.equal(F.baseFontSizeForPrefs({ sizes: DEFAULT_EQP.sizes }), 29);
  assert.equal(F.baseFontSizeForPrefs({ sizes: sizesWith('Full', 18) }), 43);
  const svgBase = renderMathSvg(parseLatex('x').doc, { editing: false, sizes: DEFAULT_EQP.sizes }).svg;
  const svgBig = renderMathSvg(parseLatex('x').doc, { editing: false, sizes: sizesWith('Full', 18) }).svg;
  const attr = (svg, name) => Number(new RegExp(`\\b${name}="([0-9.]+)"`).exec(svg)[1]);
  assert.ok(attr(svgBig, 'width') > attr(svgBase, 'width') * 1.4,
    `Full size scales SVG ${attr(svgBase, 'width')} -> ${attr(svgBig, 'width')}`);
  // Equation object metrics use the same layout preferences.
  const metricsBase = renderEquationMetrics(parseLatex('x^2').doc, { fontSize: 12, sizes: DEFAULT_EQP.sizes });
  const metricsBig = renderEquationMetrics(parseLatex('x^2').doc, { fontSize: 12, sizes: sizesWith('Script', 100) });
  assert.ok(metricsBig.render.width_pt > metricsBase.render.width_pt, 'object metrics follow Script size');
  assert.notEqual(metricsBig.svg, metricsBase.svg);
});

test('stacked lines keep full limit height and add LineSpacing on top', () => {
  const base = layoutMath(sumLimitsLine(), { editing: false });
  const glyphs = base.ops.filter(op => op.t === 'text');
  const one = glyphs.find(op => op.text === '1' && op.y > 0.5 && op.y < 1.2);
  const nextX = glyphs.find(op => op.text === '𝑥' && op.y > 1.4);
  assert.ok(one && nextX, 'sum lower limit and next line present');
  // The lower limit's ink ends well above the next line: the line box keeps
  // the full depth of the sum and its limit before the line gap is added.
  const ink = ch => metricsData.ink[String(ch.codePointAt(0))];
  const oneInk = ink('1');
  const xInk = ink('𝑥');
  const oneBottom = one.y + (-oneInk[1]) * one.size;
  const nextTop = nextX.y - xInk[3] * nextX.size;
  assert.ok(oneBottom < nextTop - 0.25, `lower limit clears the next line (${oneBottom} vs ${nextTop})`);
  const spacing = { ...DEFAULT_EQP.spacing, LineSpacing: 300 };
  const wide = layoutMath(sumLimitsLine(), { editing: false, spacing });
  const glyphsWide = wide.ops.filter(op => op.t === 'text');
  const oneWide = glyphsWide.find(op => op.text === '1' && op.y > 0.5 && op.y < 1.5);
  const nextXWide = glyphsWide.find(op => op.text === '𝑥' && op.y > 1.4);
  assert.ok(nextXWide.y - oneWide.y > nextX.y - one.y + 0.2,
    `LineSpacing pushes the next line down (${nextX.y - one.y} -> ${nextXWide.y - oneWide.y})`);
  const linesBase = linesNode([[A.char('x')], [A.char('y')]]);
  const tight = layoutMath(A.createMath([linesBase]), { editing: false });
  const loose = layoutMath(A.createMath([linesBase]), { editing: false, spacing: { ...DEFAULT_EQP.spacing, LineSpacing: 300 } });
  assert.ok((loose.h + loose.d) > (tight.h + tight.d) + 0.2, 'LineSpacing adds space between plain stacked lines');
});

test('the embedded engine bundle applies spacing and size preferences', () => {
  const bundlePath = path.join(ROOT, 'native/crates/formularly-js/src/engine_bundle.js');
  new Function(fs.readFileSync(bundlePath, 'utf8'))();
  const engine = globalThis.FormularlyEngine;
  assert.ok(engine && typeof engine.invoke === 'function');
  const invoke = (method, args) => JSON.parse(engine.invoke(method, JSON.stringify(args)));
  const base = invoke('renderEquation', ['\\int_{0}^{1} x^2\\,dx', '{}']).value;
  const spaced = invoke('renderEquation', ['\\int_{0}^{1} x^2\\,dx', JSON.stringify({
    spacing: { ...DEFAULT_EQP.spacing, IntegralBodyGap: 0.4, SuperscriptHeight: 80 },
    sizes: { ...DEFAULT_EQP.sizes, Script: { value: 80, unit: '%' } },
  })]).value;
  assert.ok(spaced.width_em > base.width_em + 0.2, `bundle spacing changes width ${base.width_em} -> ${spaced.width_em}`);
  assert.notEqual(spaced.svg, base.svg);
  const fullBase = invoke('renderEquation', ['x', '{}']).value;
  const fullBig = invoke('renderEquation', ['x', JSON.stringify({
    sizes: { ...DEFAULT_EQP.sizes, Full: { value: 18, unit: 'pt' } },
  })]).value;
  assert.ok(fullBig.render.width_pt > fullBase.render.width_pt * 1.4, 'bundle Full size scales the picture metrics');
});

test('fence alignment placements draw the three classic positions', () => {
  const fenceDoc = (vAlign) => {
    const node = A.template('fence', [[A.template('scripts', [[A.char('x')], [], [A.char('2')]], { hasSup: true })]], { left: '(', right: ')' });
    if (vAlign) node.props.vAlign = vAlign;
    return A.createMath([node]);
  };
  const axis = 0.258;
  const baseline = layoutMath(fenceDoc(null), { editing: false });
  const center = layoutMath(fenceDoc('center'), { editing: false });
  const group = layoutMath(fenceDoc('group'), { editing: false });
  const bodyY = l => l.ops.find(o => o.t === 'text' && o.text === '𝑥').y;
  const close = (a, b, msg) => assert.ok(Math.abs(a - b) < 1e-6, `${msg}: ${a} vs ${b}`);
  // Centre keeps the contents on the line's axis and grows the fence around it.
  close(bodyY(center), bodyY(baseline), 'center leaves the contents in place');
  close(center.h - axis, center.d + axis, 'center fence is symmetric around the axis');
  assert.ok(center.d > baseline.d + 1e-6, 'centre fence grows below the axis to cover a raised content');
  // Group moves the whole fence and its contents to sit centred on the axis.
  close(group.h - group.d, 2 * axis, 'group is centred on the axis');
  assert.ok(Math.abs(bodyY(group) - bodyY(baseline)) > 1e-3, 'group moves the contents with the fence');
});
