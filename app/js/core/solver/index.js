/**
 * Formularly equation solver — public module entry point.
 *
 * Pure ES modules with no runtime dependencies and no dynamic evaluation.
 * Every export works in browsers, Office document panes, and Node 20+.
 */

export * as rat from './rational.js';
export * as cplx from './complex.js';
export * as ast from './ast.js';
export * as parser from './parser.js';
export * as poly from './polynomial.js';
export * as roots from './roots.js';
export * as linear from './linear.js';
export * as nonlinear from './nonlinear.js';
export * as latex from './latex.js';
export * as solver from './solve.js';

export {
  solve, solveEquation, solveSystem, solvePolynomial, solvePolynomialCore,
  solveNumeric, verifySolution,
} from './solve.js';
export { ParseError, parseExpression, parseEquation, parseProblem, tokenize } from './parser.js';
export { rational, fromNumber, parseRational, parseDecimal, toString as rationalToString } from './rational.js';
export { toLatex, toPlain, equationToLatex, equationToPlain, solutionsToLatex } from './latex.js';
