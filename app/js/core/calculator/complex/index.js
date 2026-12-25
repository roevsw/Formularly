/**
 * Public entry point for the complex number engine.
 */

export {
  Rational,
  NumericError,
  DivisionByZeroError,
  bigintAbs,
  bigintGcd,
  bigintSqrt,
  bigintNthRootFloor,
  bigintBitLength,
  isPerfectSquareBigInt,
  isPerfectNthPowerBigInt,
  pow10,
  decimalExponent,
  formatRational,
  formatFloat,
  terminatingDecimalString,
  fractionString,
} from './numeric.js';

export {
  Complex,
  ComplexError,
  complex,
  fromPolar,
  cis,
  exactTrigFromDegrees,
  exactPolarDegrees,
  specialSinCosDegrees,
} from './complex.js';

export {
  formatComplex,
  formatPolar,
  toLatex,
} from './format.js';

export {
  tokenize,
  parse,
  evaluate,
  tryEvaluate,
  parseComplex,
  evaluateComplex,
  builtinFunctionNames,
  ComplexParseError,
  ComplexEvalError,
} from './parse.js';
