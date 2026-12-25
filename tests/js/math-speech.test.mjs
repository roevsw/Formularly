import test from 'node:test';
import assert from 'node:assert/strict';
import { speakMath, astToSpeech, latexToSpeech, chemSpeech } from '../../app/js/core/math-speech.js';

const ch = (value, role) => ({ type: 'char', value, role });
const tx = (text, role = 'text') => ({ type: 'text', text, role });
const tpl = (template, slots, props = {}) => ({ type: 'template', template, slots, props });

test('LaTeX fractions, roots and scripts read naturally', () => {
  assert.equal(latexToSpeech('\\frac{1}{2}'), '1 over 2');
  assert.equal(latexToSpeech('\\frac{1}{3}+\\frac{1}{6}'), '1 over 3 plus 1 over 6');
  assert.equal(latexToSpeech('\\dfrac{a+b}{c}'), 'a plus b over c');
  assert.equal(latexToSpeech('\\sqrt{2}'), 'square root of 2');
  assert.equal(latexToSpeech('\\sqrt[3]{x}'), 'cube root of x');
  assert.equal(latexToSpeech('\\sqrt[n]{x}'), 'n root of x');
  assert.equal(latexToSpeech('x^2-5x+6=0'), 'x squared minus 5 x plus 6 equals 0');
  assert.equal(latexToSpeech('x^{n+1}'), 'x to the power of n plus 1');
  assert.equal(latexToSpeech('x_i^3'), 'x subscript i cubed');
  assert.equal(latexToSpeech('12.5*2'), '12.5 times 2');
});

test('LaTeX functions, n-ary operators and matrices read naturally', () => {
  assert.equal(latexToSpeech('\\sin(30)'), 'sine of 30');
  assert.equal(latexToSpeech('\\frac{\\sin x}{x}'), 'sine x over x');
  assert.equal(latexToSpeech('\\ln(e^2)'), 'natural log of e squared');
  assert.equal(latexToSpeech('\\int_0^1 x^2 \\, dx'), 'integral from 0 to 1 of x squared d x');
  assert.equal(latexToSpeech('\\sum_{k=1}^{n} k^2'), 'sum from k equals 1 to n of k squared');
  assert.equal(latexToSpeech('\\lim_{x \\to 0} \\frac{\\sin x}{x}'), 'limit as x right arrow 0 of sine x over x');
  assert.equal(latexToSpeech('\\begin{pmatrix} 1 & 2 \\\\ 3 & 4 \\end{pmatrix}'), '2 by 2 matrix: 1, 2; 3, 4');
  assert.equal(latexToSpeech('\\begin{cases} x & x \\ge 0 \\\\ -x & x < 0 \\end{cases}'), 'cases: x comma x greater than or equal to 0; minus x comma x less than 0');
  assert.equal(latexToSpeech('\\text{speed} = \\frac{d}{t}'), 'speed equals d over t');
  assert.equal(latexToSpeech('\\operatorname{sin}^2 x'), 'sine squared x');
});

test('LaTeX symbols, accents and arrows', () => {
  assert.equal(latexToSpeech('\\alpha + \\beta \\le \\infty'), 'alpha plus beta less than or equal to infinity');
  assert.equal(latexToSpeech('a \\times b \\div c'), 'a times b divided by c');
  assert.equal(latexToSpeech('\\vec{v}'), 'vector v');
  assert.equal(latexToSpeech('\\hat{x}'), 'x hat');
  assert.equal(latexToSpeech('\\overline{AB}'), 'A B bar');
  assert.equal(latexToSpeech('\\overset{+}{x}'), 'x with plus above');
  assert.equal(latexToSpeech('\\xrightarrow[heat]{ignition}'), 'right arrow with ignition above and heat below');
  assert.equal(latexToSpeech('90^\\circ'), '90 degrees');
  assert.equal(latexToSpeech('10!'), '10 factorial');
  assert.equal(latexToSpeech('\\binom{5}{2}'), '5 choose 2');
});

test('AST fractions, roots, scripts, n-ary, matrices, fences and accents', () => {
  assert.equal(astToSpeech(tpl('frac', [[ch('1')], [ch('2')]])), '1 over 2');
  assert.equal(astToSpeech(tpl('mixed', [[ch('2')], [ch('1')], [ch('2')]])), '2 and 1 over 2');
  assert.equal(astToSpeech(tpl('root', [[ch('x')]])), 'square root of x');
  assert.equal(astToSpeech(tpl('root', [[ch('x')], [ch('3')]], { index: true })), 'cube root of x');
  assert.equal(astToSpeech(tpl('root', [[ch('y')], [ch('5')]], { index: true })), '5 root of y');
  assert.equal(astToSpeech(tpl('scripts', [[ch('x')], [], [ch('2')]], { hasSup: true })), 'x squared');
  assert.equal(astToSpeech(tpl('scripts', [[ch('x')], [ch('n')], [ch('3')]], { hasSub: true, hasSup: true })), 'x subscript n cubed');
  assert.equal(astToSpeech(tpl('scripts', [[ch('x')], [], [ch('n')]], { hasSup: true })), 'x to the power of n');
  assert.equal(astToSpeech(tpl('binom', [[ch('5')], [ch('2')]])), '5 choose 2');
  assert.equal(
    astToSpeech(tpl('nary', [[tpl('scripts', [[ch('x')], [], [ch('2')]])], [ch('0')], [ch('1')]], { op: '∫' })),
    'integral from 0 to 1 of x squared',
  );
  assert.equal(
    astToSpeech(tpl('nary', [[ch('k')], [ch('k'), ch('='), ch('1')], [ch('n')]], { op: '∑' })),
    'sum from k equals 1 to n of k',
  );
  const matrix = {
    type: 'matrix',
    rows: [
      { cells: [[ch('1')], [ch('2')]] },
      { cells: [[ch('3')], [ch('4')]] },
    ],
    props: {},
  };
  assert.equal(astToSpeech(matrix), '2 by 2 matrix: 1, 2; 3, 4');
  assert.equal(astToSpeech(tpl('fence', [[ch('x'), ch('+'), ch('1')]], { left: '(', right: ')' })), 'open parenthesis x plus 1 close parenthesis');
  assert.equal(astToSpeech(tpl('cases', [[ch('x'), ch('≥'), ch('0')], [ch('−'), ch('x')]])), 'cases: x greater than or equal to 0; minus x');
  assert.equal(astToSpeech(tpl('accent', [[ch('x')]], { kind: 'hat' })), 'x hat');
  assert.equal(astToSpeech(tpl('accent', [[ch('v')]], { kind: 'vec' })), 'vector v');
  assert.equal(astToSpeech(tpl('overunder', [[ch('x')], [tx('label')]], { kind: 'overset' })), 'x with label above');
  assert.equal(astToSpeech(tpl('arrow', [[tx('heat')], []], { kind: 'rightarrow' })), 'right arrow with heat above');
  assert.equal(astToSpeech(tpl('chem-formula', [[ch('H', 'chem'), tpl('scripts', [[], [ch('2')], []]), ch('O', 'chem')]])), 'H 2 O');
});

test('AST text, function nodes and multi-digit numbers', () => {
  assert.equal(astToSpeech([ch('1'), ch('2'), ch('.', 'punctuation'), ch('5')]), '12.5');
  assert.equal(astToSpeech([ch('x'), ch('='), ch('2')]), 'x equals 2');
  assert.equal(astToSpeech([tx('sin', 'function'), ch('('), ch('x'), ch(')')]), 'sine of x');
  assert.equal(astToSpeech([tx('cos', 'function'), ch(' '), ch('x')]), 'cosine x');
  assert.equal(astToSpeech([ch('∫')]), 'integral');
});

test('speakMath accepts LaTeX, plain text, AST roots, arrays and parse results', () => {
  assert.equal(speakMath('\\frac{1}{2}'), '1 over 2');
  assert.equal(speakMath('2+3×4'), '2 plus 3 times 4');
  assert.equal(speakMath('speed of light'), 'speed of light');
  assert.equal(speakMath(''), '');
  assert.equal(speakMath(null), '');
  assert.equal(speakMath(42), '42');
  assert.equal(speakMath({ type: 'math', children: [ch('x'), ch('='), ch('2')] }), 'x equals 2');
  assert.equal(speakMath({ doc: tpl('frac', [[ch('1')], [ch('2')]]), warnings: [] }), '1 over 2');
  assert.equal(speakMath({ latex: 'x^2' }), 'x squared');
  assert.equal(speakMath([ch('a'), ch('+'), ch('b')]), 'a plus b');
  assert.equal(speakMath({ latex: '\\ce{H2O}' }), 'H 2 O');
});

test('chemSpeech handles reactions, conditions, charges, states and hydrates', () => {
  assert.equal(chemSpeech('2H2 + O2 -> 2H2O'), '2 H 2 plus O 2 yields 2 H 2 O');
  assert.equal(chemSpeech('CaCO3 ->[heat] CaO + CO2'), 'Ca C O 3 yields with heat Ca O plus C O 2');
  assert.equal(chemSpeech('2H2 + O2 <=> 2H2O'), '2 H 2 plus O 2 in equilibrium with 2 H 2 O');
  assert.equal(chemSpeech('AgNO3 + NaCl -> AgCl(s) + NaNO3'), 'Ag N O 3 plus Na Cl yields Ag Cl solid plus Na N O 3');
  assert.equal(chemSpeech('HCl(aq) + NaOH(aq) -> NaCl(aq) + H2O(l)'), 'H Cl aqueous plus Na O H aqueous yields Na Cl aqueous plus H 2 O liquid');
  assert.equal(chemSpeech('Fe^{2+} + MnO4^- -> Fe^{3+} + Mn^{2+}'), 'Fe 2 positive plus Mn O 4 negative yields Fe 3 positive plus Mn 2 positive');
  assert.equal(chemSpeech('MnO4^-'), 'Mn O 4 negative');
  assert.equal(chemSpeech('Fe^2+'), 'Fe 2 positive');
  assert.equal(chemSpeech('\\ce{CuSO4·5H2O -> CuSO4 + 5H2O}'), 'Cu S O 4 dot 5 H 2 O yields Cu S O 4 plus 5 H 2 O');
  assert.equal(chemSpeech('\\ce{CH4 + 2O2 ->[ignition] CO2 + 2H2O}'), 'C H 4 plus 2 O 2 yields with ignition C O 2 plus 2 H 2 O');
  assert.equal(chemSpeech('H₂O'), 'H 2 O');
  assert.equal(chemSpeech('Fe²⁺ + Cl⁻'), 'Fe 2 positive plus Cl negative');
});

test('spoken output never leaks raw LaTeX markup for common input', () => {
  const inputs = [
    '\\frac{1}{3}+\\frac{1}{6}',
    'x^2-5x+6=0',
    '\\sqrt[3]{x^2+1}',
    '\\int_0^1 \\frac{x^2}{2} \\, dx',
    '\\sum_{k=1}^{n} k',
    '\\ce{2H2 + O2 -> 2H2O}',
    '\\ce{Fe^{2+} + MnO4^- -> Fe^{3+} + Mn^{2+}}',
    '\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}',
  ];
  for (const input of inputs) {
    const spoken = speakMath(input);
    assert.ok(spoken.length > 0, `empty speech for ${input}`);
    assert.equal(/[\\^_{}]/.test(spoken), false, `raw markup leaked for ${input}: ${spoken}`);
  }
});
