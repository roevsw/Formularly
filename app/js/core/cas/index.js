/**
 * Formularly symbolic CAS — public entry point.
 *
 * Pure ES module, no build step, no eval, no runtime dependencies.
 */

export {
  CasError,
  ParseError,
  DivisionByZeroError,
  LimitError,
} from './errors.js';

export {
  Rational,
  Q,
  radicalDecompose,
  rootParts,
  gcdBig,
  lcmBig,
  isqrtBig,
  irootBig,
  irootExact,
  factorBigInt,
  divisorsBigInt,
} from './rational.js';

export {
  ZERO,
  ONE,
  NEG_ONE,
  num,
  sym,
  add,
  sub,
  mul,
  div,
  pow,
  inv,
  neg,
  func,
  toNode,
  isExpr,
  exprKey,
  exprEquals,
  exprDegree,
  freeSymbols,
  childrenOf,
  mapExpr,
  hasType,
  nodeCount,
  canonicalFunctionName,
} from './expr.js';

export { parse, parseEquation, tokenize } from './parser.js';

export {
  Poly,
  exprToRational,
  polyToExpr,
  rationalToExpr,
  cancelRational,
  factorPoly,
  factorPolyToExpr,
  factorUnivariateDense,
  denseFromPoly,
  univariateToPoly,
} from './poly.js';

export {
  simplify,
  expand,
  factor,
  cancel,
  combine,
  partialFractions,
  partialFractionTerms,
  substitute,
  differentiate,
  evaluate,
  evaluateNumeric,
  simplifyEquation,
  rewriteAll,
  complexity,
} from './cas.js';

export { toLatex, toText, renderLatex } from './latex.js';

import * as RationalModule from './rational.js';
import * as ExprModule from './expr.js';
import * as ParserModule from './parser.js';
import * as PolyModule from './poly.js';
import * as CasModule from './cas.js';
import * as LatexModule from './latex.js';

const api = {
  ...CasModule,
  parse: ParserModule.parse,
  parseEquation: ParserModule.parseEquation,
  tokenize: ParserModule.tokenize,
  toLatex: LatexModule.toLatex,
  toText: LatexModule.toText,
  renderLatex: LatexModule.renderLatex,
  Rational: RationalModule.Rational,
  Q: RationalModule.Q,
  Poly: PolyModule.Poly,
  exprToRational: PolyModule.exprToRational,
  polyToExpr: PolyModule.polyToExpr,
  rationalToExpr: PolyModule.rationalToExpr,
  cancelRational: PolyModule.cancelRational,
  factorPoly: PolyModule.factorPoly,
  factorPolyToExpr: PolyModule.factorPolyToExpr,
  factorUnivariateDense: PolyModule.factorUnivariateDense,
  num: ExprModule.num,
  sym: ExprModule.sym,
  add: ExprModule.add,
  sub: ExprModule.sub,
  mul: ExprModule.mul,
  div: ExprModule.div,
  pow: ExprModule.pow,
  neg: ExprModule.neg,
  func: ExprModule.func,
};

export default api;
