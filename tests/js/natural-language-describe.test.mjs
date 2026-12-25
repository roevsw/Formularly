import test from 'node:test';
import assert from 'node:assert/strict';

import {
  latexToNaturalLanguage,
  naturalLanguageToEquation,
  naturalLanguageToEquationSafe,
  equationToNaturalLanguage,
  equationToNaturalLanguageSafe,
  NaturalLanguageError,
} from '../../app/js/core/natural-language.js';
import { parseLatex } from '../../app/js/core/latex.js';

const DESCRIBE_CASES = [
  ['\\frac{a}{b}', 'The fraction a over b.'],
  ['\\frac{1}{x+1}', 'The fraction 1 over x plus 1.'],
  ['\\frac{1}{2} + \\frac{1}{3} = \\frac{5}{6}', 'The fraction 1 over 2 plus the fraction 1 over 3 equals the fraction 5 over 6.'],
  ['\\binom{n}{k}', 'The equation n choose k.'],
  ['\\sqrt{x}', 'The square root of x.'],
  ['\\sqrt{x^2 + 1}', 'The square root of x squared plus 1.'],
  ['\\sqrt[3]{8}', 'The cube root of 8.'],
  ['\\sqrt[4]{16}', 'The 4th root of 16.'],
  ['\\sqrt[n]{x}', 'The nth root of x.'],
  ['x^2', 'The equation x squared.'],
  ['2^{3}', '2 cubed.'],
  ['x^{10}', 'The equation x to the power of 10.'],
  ['x^{-1}', 'The equation x to the power of negative 1.'],
  ['10^3', '10 cubed.'],
  ['1.5 \\times 10^3', '1.5 times 10 cubed.'],
  ['x_i', 'The equation x sub i.'],
  ['x_i^2', 'The equation x sub i and superscript 2.'],
  ['\\alpha_1', 'Alpha sub 1.'],
  ['\\sin x', 'Sine of x.'],
  ['\\sin(x)', 'Sine of x.'],
  ['\\sin(x) + \\cos(x)', 'Sine of x plus cosine of x.'],
  ['\\sin^2 x', 'Sine squared of x.'],
  ['\\cos^2 \\theta', 'Cosine squared of theta.'],
  ['\\ln x', 'Natural log of x.'],
  ['\\log_2 x', 'Log base 2 of x.'],
  ['\\log_2 8', 'Log base 2 of 8.'],
  ['\\sin(x+1)', 'Sine of the quantity x plus 1.'],
  ['\\sin(2x)', 'Sine of 2x.'],
  ['\\operatorname{foo}(x)', 'Foo of x.'],
  ['f(x)', 'The equation f of x.'],
  ["f'(x)", 'The equation f prime of x.'],
  ['\\lim_{x \\to 0} \\frac{\\sin x}{x}', 'The limit as x approaches 0 of the fraction sine of x over x.'],
  ['\\lim_{x \\to \\infty} \\frac{1}{x}', 'The limit as x approaches infinity of the fraction 1 over x.'],
  ['\\sum_{i=1}^{n} i^2', 'The sum from i equals 1 to n of i squared.'],
  ['\\prod_{k=1}^{n} k', 'The product from k equals 1 to n of k.'],
  ['\\int_0^1 x^2 \\, dx', 'The integral from 0 to 1 of x squared with respect to x.'],
  ['\\int \\sin x \\, dx', 'The integral of sine of x with respect to x.'],
  ['\\int_0^\\infty e^{-x^2} dx', 'The integral from 0 to infinity of e to the power of negative x squared with respect to x.'],
  ['\\int_a^b f(x) dx', 'The integral from a to b of f of x with respect to x.'],
  ['\\int_0^\\pi \\sin x \\, dx = 2', 'The integral from 0 to pi of sine of x with respect to x equals 2.'],
  ['\\left( x+1 \\right)', 'Open parenthesis x plus 1 close parenthesis.'],
  ['\\left| x \\right|', 'The absolute value of x.'],
  ['\\left| x - 1 \\right|', 'The absolute value of x minus 1.'],
  ['\\left[ x \\right]', 'Open bracket x close bracket.'],
  ['\\langle x, y \\rangle', 'Open angle bracket x, y close angle bracket.'],
  ['\\left( \\frac{a}{b} \\right)^2', 'Open parenthesis the fraction a over b close parenthesis squared.'],
  ['\\begin{pmatrix} 1 & 2 \\\\ 3 & 4 \\end{pmatrix}', 'The equation a 2 by 2 matrix with rows 1, 2; 3, 4.'],
  ['\\begin{cases} x & x>0 \\\\ 0 & x \\le 0 \\end{cases}', 'The equation a piecewise expression with rows x, x is greater than 0; 0, x is less than or equal to 0.'],
  ['\\vec{v}', 'The equation v with a vector.'],
  ['\\hat{x}', 'The equation x with a hat.'],
  ['\\ddot{x}', 'The equation x with a double dot.'],
  ['\\overline{AB}', 'AB with a bar over it.'],
  ['\\overset{ignition}{\\to}', 'Right arrow with ignition above.'],
  ['\\boxed{x}', 'The equation x inside a box.'],
  ['\\cancel{x}', 'The equation x struck through.'],
  ['\\text{hello}', 'Hello.'],
  ['\\ce{H2O}', 'Chemical expression H2O.'],
  ['a = b', 'The equation a equals b.'],
  ['a \\le b', 'The equation a is less than or equal to b.'],
  ['a < b < c', 'The equation a is less than b is less than c.'],
  ['2 \\le x < 5', '2 is less than or equal to x is less than 5.'],
  ['x \\ne 0', 'The equation x is not equal to 0.'],
  ['x \\approx 3.14', 'The equation x is approximately equal to 3.14.'],
  ['p \\Rightarrow q', 'The equation p implies q.'],
  ['x \\in A', 'The equation x is an element of A.'],
  ['A \\cup B', 'The equation A union B.'],
  ['x^2 + 3x - 2 = 0', 'The equation x squared plus 3x minus 2 equals 0.'],
  ['2x + 3 = 7', '2x plus 3 equals 7.'],
  ['y = m x + b', 'The equation y equals mx plus b.'],
  ['a^2 + b^2 = c^2', 'The equation a squared plus b squared equals c squared.'],
  ['e^{i\\pi} + 1 = 0', 'The equation e to the power of i times pi plus 1 equals 0.'],
  ['\\frac{-b \\pm \\sqrt{b^2-4ac}}{2a}', 'The fraction negative b plus or minus the square root of b squared minus 4ac over 2a.'],
  ['\\sin^2\\theta + \\cos^2\\theta = 1', 'Sine squared of theta plus cosine squared of theta equals 1.'],
  ['\\sum_{k=0}^{n} \\frac{x^k}{k!}', 'The sum from k equals 0 to n of the fraction x to the power of k over k factorial.'],
  ['\\pi r^2', 'Pi times r squared.'],
  ['2\\pi r', '2 pi r.'],
  ['\\alpha + \\beta', 'Alpha plus beta.'],
  ['2x', '2x.'],
  ['50\\%', '50 percent.'],
  ['30 °C', '30 degrees Celsius.'],
  ['90^\\circ', '90 degrees.'],
  ['a \\cdot b', 'The equation a times b.'],
  ['a \\times b', 'The equation a times b.'],
  ['(x+1)(x-1)', 'Open parenthesis x plus 1 close parenthesis times open parenthesis x minus 1 close parenthesis.'],
  ['x!', 'The equation x factorial.'],
  ['\\frac{\\partial f}{\\partial x}', 'The fraction partial f over partial x.'],
  ['\\frac{d}{dx}\\left( x^2 \\right)', 'The fraction d over dx times open parenthesis x squared close parenthesis.'],
  ['\\{ x : x > 0 \\}', 'Open brace x: x is greater than 0 close brace.'],
  ['f: A \\to B', 'F: A approaches B.'],
  ['\\lim_{h \\to 0} \\frac{f(x+h)-f(x)}{h}', 'The limit as h approaches 0 of the fraction f of the quantity x plus h minus f of x over h.'],
  ['\\int_0^{2\\pi} \\sin \\theta \\, d\\theta', 'The integral from 0 to 2 pi of sine of theta with respect to theta.'],
  ['\\Delta x', 'Capital delta x.'],
  ['\\partial_t u', 'Partial sub t u.'],
  ['\\Omega', 'Capital omega.'],
  ['\\infty', 'Infinity.'],
  ['√(x + 1)', 'The square root of x plus 1.'],
  ['∛8', 'The cube root of 8.'],
  ['½ + ¼', 'One half plus one quarter.'],
  ['x² + 5x − 6 = 0', 'The equation x squared plus 5x minus 6 equals 0.'],
  ['π r²', 'Pi times r squared.'],
  ['\\vec{F} = G \\frac{m_1 m_2}{r^2} \\hat{r}', 'The equation F with a vector equals G times the fraction m sub 1 times m sub 2 over r squared times r with a hat.'],
];

test('LaTeX descriptions read as plain English sentences', () => {
  for (const [latex, expected] of DESCRIBE_CASES) {
    const result = latexToNaturalLanguage(latex);
    assert.equal(result.ok, true, latex);
    assert.equal(result.natural_language, expected, latex);
    assert.equal(result.description, expected, latex);
    assert.equal(result.spoken, expected, latex);
    assert.equal(typeof result.latex, 'string', latex);
  }
});

test('descriptions are also produced from an equation AST or a document wrapper', () => {
  const doc = parseLatex('\\frac{a}{b} + \\sqrt{c}').doc;
  const fromAst = latexToNaturalLanguage(doc);
  assert.equal(fromAst.ok, true);
  assert.equal(fromAst.natural_language, 'The fraction a over b plus the square root of c.');
  assert.equal(fromAst.latex, '\\frac{a}{b}+\\sqrt{c}');

  const fromWrapper = latexToNaturalLanguage({ ast: doc, latex: '\\frac{a}{b}+\\sqrt{c}' });
  assert.equal(fromWrapper.ok, true);
  assert.equal(fromWrapper.natural_language, fromAst.natural_language);

  const fromRow = latexToNaturalLanguage({ type: 'row', children: parseLatex('x^2').doc.children });
  assert.equal(fromRow.ok, true);
  assert.equal(fromRow.natural_language, 'The equation x squared.');
});

test('empty or unusable input reports an error instead of an empty sentence', () => {
  const empty = latexToNaturalLanguage('   ');
  assert.equal(empty.ok, false);
  assert.match(empty.error, /no equation/i);
  assert.equal(empty.natural_language, '');
  assert.equal(empty.description, '');

  const nothing = latexToNaturalLanguage(null);
  assert.equal(nothing.ok, false);
  assert.ok(nothing.error);
});

test('tricky LaTeX never throws and always yields a readable sentence', () => {
  const inputs = [
    'x', '\\frac{1}{\\frac{1}{2}}', '\\sqrt{\\sqrt{x}}', '\\left(\\right)', '\\begin{matrix}\\end{matrix}',
    '\\sum', '\\int', '\\prod', '\\lim', '{}_a^b X', 'a!!', '\\{1,2,3\\}',
    '\\left|\\frac{a}{b}\\right|', '\\lfloor x \\rfloor', '\\lceil x \\rceil', '\\|x\\|',
    '\\mathbb{R}^n', '\\mathcal{L}', '\\mathfrak{g}', 'a \\bmod b', 'a \\equiv b \\pmod{n}',
    '\\binom{n}{k} = \\frac{n!}{k!(n-k)!}', '\\nabla \\cdot \\vec{E} = \\frac{\\rho}{\\varepsilon_0}',
    '\\frac{\\partial^2 u}{\\partial x^2}', '\\log_b x = \\frac{\\ln x}{\\ln b}',
    '\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}^{-1}', '\\langle a | b \\rangle',
    '\\hat{\\beta}_0', '\\overline{z}', '\\Re(z) + i\\Im(z)', '\\angle A = 90^\\circ',
    '\\triangle ABC \\cong \\triangle DEF', 'P(A \\mid B)', '\\mu \\pm \\sigma', '\\sigma^2',
    '\\begin{aligned} x &= 1 \\\\ y &= 2 \\end{aligned}',
  ];
  for (const latex of inputs) {
    const result = latexToNaturalLanguage(latex);
    assert.equal(result.ok, true, latex);
    assert.ok(result.natural_language.length > 1, latex);
    assert.doesNotMatch(result.natural_language, /undefined|\[object/, latex);
    assert.match(result.natural_language, /[.!?]$/, latex);
  }
});

test('the natural_language_to_equation tool wrapper mirrors the service contract', () => {
  const result = naturalLanguageToEquation({ text: 'the log base 2 of 8' });
  assert.equal(result.ok, true);
  assert.equal(result.tool, 'natural_language_to_equation');
  assert.equal(result.pattern, 'logarithm');
  assert.equal(result.latex, '\\log_{2}\\left(8\\right)');
  assert.equal(result.result_latex, result.latex);
  assert.equal(result.summary, `LaTeX: ${result.latex}`);

  for (const key of ['natural_language', 'phrase', 'input', 'query', 'sentence']) {
    const alias = naturalLanguageToEquation({ [key]: 'x squared plus one' });
    assert.equal(alias.ok, true, key);
    assert.equal(alias.latex, 'x^2 + 1', key);
  }

  assert.throws(
    () => naturalLanguageToEquation({}),
    (error) => error instanceof NaturalLanguageError && error.code === 'invalid_arguments',
  );
  const safe = naturalLanguageToEquationSafe({});
  assert.equal(safe.ok, false);
  assert.equal(safe.tool, 'natural_language_to_equation');
  assert.equal(safe.code, 'invalid_arguments');
  assert.match(safe.error, /Missing 'text'/);
});

test('the equation_to_natural_language tool wrapper accepts LaTeX, AST and equation fields', () => {
  const fromLatex = equationToNaturalLanguage({ latex: '\\int_0^1 x^2 \\, dx' });
  assert.equal(fromLatex.ok, true);
  assert.equal(fromLatex.tool, 'equation_to_natural_language');
  assert.match(fromLatex.natural_language, /integral/i);
  assert.equal(fromLatex.summary, fromLatex.natural_language);

  const doc = parseLatex('\\frac{a}{b}').doc;
  const fromAst = equationToNaturalLanguage({ ast: doc });
  assert.equal(fromAst.ok, true);
  assert.match(fromAst.natural_language, /fraction a over b/i);
  assert.equal(fromAst.latex, '\\frac{a}{b}');

  const fromEquation = equationToNaturalLanguage({ equation: '\\sqrt{9}' });
  assert.equal(fromEquation.ok, true);
  assert.match(fromEquation.natural_language, /square root of 9/i);

  assert.throws(
    () => equationToNaturalLanguage({}),
    (error) => error instanceof NaturalLanguageError && error.code === 'invalid_arguments',
  );
  const safe = equationToNaturalLanguageSafe({});
  assert.equal(safe.ok, false);
  assert.equal(safe.tool, 'equation_to_natural_language');
  assert.equal(safe.code, 'invalid_arguments');
  assert.equal(safe.natural_language, '');
});

test('phrase to LaTeX and back keeps the mathematical meaning', () => {
  const latex = naturalLanguageToEquation({ text: 'the integral of x squared from 0 to 1' }).latex;
  assert.equal(latex, '\\int_{0}^{1} x^2\\, dx');
  const described = equationToNaturalLanguage({ latex }).natural_language;
  assert.match(described, /^The integral from 0 to 1 of x squared with respect to x\.$/);

  const quadratic = naturalLanguageToEquation({ text: 'x squared plus five x minus six equals zero' }).latex;
  const describedQuadratic = equationToNaturalLanguage({ latex: quadratic }).natural_language;
  assert.match(describedQuadratic, /equals/);
  assert.match(describedQuadratic, /x squared/);
});
