import test from 'node:test';
import assert from 'node:assert/strict';

import { naturalLanguageToLatex } from '../../app/js/core/natural-language.js';

const CASES = [
  ['the integral of x squared from zero to one', 'integral', '\\int_{0}^{1} x^2\\, dx'],
  ['the sum from i equals 1 to n of i squared', 'sum', '\\sum_{i=1}^{n} i^2'],
  ['sum of k squared from k equals 1 to n', 'sum', '\\sum_{k=1}^{n} k^2'],
  ['the product of x plus 1 and x minus 1', 'product', '(x + 1) \\cdot (x - 1)'],
  ['the product from k equals 1 to n of k plus 1', 'product', '\\prod_{k=1}^{n} k + 1'],
  ['the difference between x squared and 4', 'difference', 'x^2 - 4'],
  ['the quotient of x cubed and 3', 'quotient', '\\frac{x^3}{3}'],
  ['the ratio of 3 to 4', 'ratio', '\\frac{3}{4}'],
  ['sin squared of x plus cos squared of x equals one', 'generic', '\\sin^2(x) + \\cos^2(x) = 1'],
  ['e to the power of x', 'generic', 'e^x'],
  ['x to the power of negative two', 'generic', 'x^{-2}'],
  ['x to the fourth power', 'generic', 'x^4'],
  ['two thirds plus one half', 'generic', '\\frac{2}{3} + \\frac{1}{2}'],
  ['one and a half plus a quarter', 'generic', '\\frac{3}{2} + \\frac{1}{4}'],
  ['a half plus a third', 'generic', '\\frac{1}{2} + \\frac{1}{3}'],
  ['one half times x', 'generic', '\\frac{1}{2} \\times x'],
  ['three quarters of x', 'generic', '\\frac{3}{4} x'],
  ['half of x', 'generic', '\\frac{1}{2} x'],
  ['one hundred twenty five plus two thousand twenty four', 'generic', '125 + 2024'],
  ['the log base 2 of 8', 'logarithm', '\\log_{2}\\left(8\\right)'],
  ['log base 10 of x', 'logarithm', '\\log_{10}\\left(x\\right)'],
  ['x choose 2', 'binomial', '\\binom{x}{2}'],
  ['the square of x plus 1', 'power', '\\left(x + 1\\right)^2'],
  ['the cube of x minus 1', 'power', '\\left(x - 1\\right)^3'],
  ['the fourth root of sixteen', 'root', '\\sqrt[4]{16}'],
  ['square root of x squared plus 1', 'root', '\\sqrt{x^2 + 1}'],
  ['the reciprocal of x', 'reciprocal', '\\frac{1}{x}'],
  ['x plus y all over 2', 'fraction', '\\frac{x + y}{2}'],
  ['fraction x squared plus one over two x minus three', 'fraction', '\\frac{x^2 + 1}{2 x - 3}'],
  ['the absolute value of x minus 1', 'absolute', '\\left|x - 1\\right|'],
  ['what is 20 percent of 50', 'percent', '\\frac{20}{100} \\cdot 50'],
  ['integral of sin x dx from 0 to pi', 'integral', '\\int_{0}^{\\pi} \\sin(x)\\, dx'],
  ['the integral from 0 to 1 of x squared d x', 'integral', '\\int_{0}^{1} x^2\\, dx'],
  ['find the integral of x squared with respect to x', 'indefinite_integral', '\\int x^2\\, dx'],
  ['derivative of sin x with respect to x', 'derivative', '\\frac{d}{dx}\\left(\\sin(x)\\right)'],
  ['the partial derivative of x squared y with respect to x', 'derivative', '\\frac{\\partial}{\\partial x}\\left(x^2 y\\right)'],
  ['please calculate the derivative of sin of two x with respect to x', 'derivative', '\\frac{d}{dx}\\left(\\sin(2 x)\\right)'],
  ['limit of sin x over x as x approaches 0', 'limit', '\\lim_{x \\to 0} \\sin(x) / x'],
  ['limit as x tends to infinity of 1 over x', 'limit', '\\lim_{x \\to \\infty} 1 / x'],
  ['the limit as x approaches 0 of sin x over x', 'limit', '\\lim_{x \\to 0} \\sin(x) / x'],
  ['sine of two x', 'generic', '\\sin(2 x)'],
  ['cos squared theta', 'generic', '\\cos^2 \\theta'],
  ['x squared is at least 4', 'generic', 'x^2 \\ge 4'],
  ['x is not equal to 0', 'generic', 'x \\ne 0'],
  ['x is approximately equal to 3', 'generic', 'x \\approx 3'],
  ['twice x plus three', 'generic', '2 x + 3'],
  ['solve two x plus three equals seven for x', 'generic', '2 x + 3 = 7'],
  ['sum of i squared from 1 to n', 'sum', '\\sum_{i=1}^{n} i^2'],
  ['product of k from 1 to n', 'product', '\\prod_{k=1}^{n} k'],
  ['integral from 0 to 1 x squared dx', 'integral', '\\int_{0}^{1} x^2\\, dx'],
  ['second derivative of x cubed', 'derivative', '\\frac{d^2}{dx^2}\\left(x^3\\right)'],
  ['derivative of x squared', 'derivative', '\\frac{d}{dx}\\left(x^2\\right)'],
  ['derivative with respect to x of sin x', 'derivative', '\\frac{d}{dx}\\left(\\sin(x)\\right)'],
  ['d/dx of x squared', 'derivative', '\\frac{d}{dx}\\left(x^2\\right)'],
  ['d^2/dx^2 of x cubed', 'derivative', '\\frac{d^2}{dx^2}\\left(x^3\\right)'],
  ['nth root of x', 'root', '\\sqrt[n]{x}'],
  ['factorial of n', 'factorial', '\\left(n\\right)!'],
  ['n factorial', 'factorial', '\\left(n\\right)!'],
  ['inverse sine of x', 'generic', '\\arcsin(x)'],
  ['natural log of x', 'generic', '\\ln(x)'],
  ['log of x', 'generic', '\\log(x)'],
  ['limit x approaches 0 of sin x over x', 'limit', '\\lim_{x \\to 0} \\sin(x) / x'],
];

test('natural-language phrasing converts to LaTeX', () => {
  for (const [text, pattern, expected] of CASES) {
    const result = naturalLanguageToLatex(text);
    assert.equal(result.ok, true, text);
    assert.equal(result.pattern, pattern, text);
    assert.equal(result.latex, expected, text);
  }
});

test('empty input reports an error', () => {
  const result = naturalLanguageToLatex('   ');
  assert.equal(result.ok, false);
  assert.ok(result.error);
});

const SPOKEN_GRAMMAR_CASES = [
  ['open parenthesis x plus 1 close parenthesis squared', 'generic', '(x + 1)^2'],
  ['open parenthesis a plus b close parenthesis times open parenthesis a minus b close parenthesis', 'generic', '(a + b) \\times (a - b)'],
  ['open bracket 1 comma 2 close bracket', 'generic', '[ 1, 2 ]'],
  ['open brace x greater than 0 close brace', 'generic', '\\{ x > 0 \\}'],
  ['three point five', 'generic', '3.5'],
  ['negative two point five', 'generic', '-2.5'],
  ['twelve point twenty five', 'generic', '12.25'],
  ['zero point one two five', 'generic', '0.125'],
  ['x sub 1 plus x sub 2', 'generic', 'x_1 + x_2'],
  ['x subscript n', 'generic', 'x_n'],
  ['x superscript 2', 'generic', 'x^2'],
  ['f of x equals x squared', 'generic', 'f(x) = x^2'],
  ['f of x equals x squared plus one', 'generic', 'f(x) = x^2 + 1'],
  ['g of x', 'generic', 'g(x)'],
  ['f of open parenthesis x plus 1 close parenthesis', 'generic', 'f(x + 1)'],
  ['square root of open parenthesis x plus 1 close parenthesis', 'root', '\\sqrt{(x + 1)}'],
  ['sine of open parenthesis x plus 1 close parenthesis', 'generic', '\\sin(x + 1)'],
  ['the quantity x plus 1 squared', 'power', '\\left(x + 1\\right)^2'],
  ['the quantity x plus 1 over 2', 'fraction', '\\frac{x + 1}{2}'],
  ['start fraction x plus 1 over x minus 1 end fraction', 'generic', '\\frac{x + 1}{x - 1}'],
  ['start fraction 1 over start square root x end square root end fraction', 'generic', '\\frac{1}{\\sqrt{x}}'],
  ['start square root x squared plus one end square root', 'generic', '\\sqrt{x^2 + 1}'],
  ['start parentheses a plus b end parentheses squared', 'generic', '\\left(a + b\\right)^2'],
  ['x start subscript 1 end subscript', 'generic', 'x_1'],
  ['start superscript 2 end superscript', 'generic', '^2'],
  ['begin fraction 3 over 4 end fraction', 'generic', '\\frac{3}{4}'],
  ['x to the power of minus two', 'generic', 'x^{-2}'],
  ['the cube of the quantity x minus one', 'power', '\\left(x - 1\\right)^3'],
  ['the square of the quantity x plus one', 'power', '\\left(x + 1\\right)^2'],
  ['the square root of the quantity x squared plus one', 'root', '\\sqrt{x^2 + 1}'],
  ['the quantity x plus 1', 'quantity', '\\left(x + 1\\right)'],
];

test('spoken grammar covers parentheses, decimals, scripts, function notation and dictation blocks', () => {
  for (const [text, pattern, expected] of SPOKEN_GRAMMAR_CASES) {
    const result = naturalLanguageToLatex(text);
    assert.equal(result.ok, true, text);
    assert.equal(result.pattern, pattern, text);
    assert.equal(result.latex, expected, text);
  }
});
