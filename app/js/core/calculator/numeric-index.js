/**
 * Calculator numeric core — public entry point.
 *
 *   import { CalcNumber, normalizePolicy, add, div, sin, formatValue }
 *     from './core/calculator/index.js';
 *
 * Sub-modules:
 *   errors.js    structured CalcError codes
 *   rounding.js  rounding modes shared by every layer
 *   rational.js  exact BigInt rationals and integer combinatorics
 *   decimal.js   arbitrary-precision decimals, constants and elementary functions
 *   format.js    fraction/decimal/scientific/engineering/LaTeX formatting
 *   exact.js     CalcNumber exact-vs-decimal value layer and policy
 */

export * from './errors.js';
export * from './rounding.js';
export * from './rational.js';
export * from './format.js';
export * from './exact.js';

export {
  Decimal,
  DecimalContext,
  defaultContext,
  MAX_EXPONENT,
  pow10,
  digitCount,
  roundRaw,
  roundDecimal,
  piAt,
  eAt,
  ln2At,
  ln10At,
  expRaw,
  lnRaw,
  sinCosRaw,
  atanRaw,
  asinRaw,
  acosRaw,
} from './decimal.js';

export * as decimal from './decimal.js';
export * as rational from './rational.js';
export * as format from './format.js';
export * as exact from './exact.js';
