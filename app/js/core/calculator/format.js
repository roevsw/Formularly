/**
 * Number formatting: fractions, terminating and recurring decimals,
 * normal/scientific/engineering notation, significant figures, digit
 * grouping, and LaTeX output.
 *
 * All formatting is driven by plain option objects so the calculator UI and
 * the service can share the same rendering rules.
 */

import { CalcError, ErrorCodes } from './errors.js';
import { normalizeRounding } from './rounding.js';
import { Rational } from './rational.js';
import { Decimal, roundDecimal } from './decimal.js';

const SUPERSCRIPT_DIGITS = ['⁰', '¹', '²', '³', '⁴', '⁵', '⁶', '⁷', '⁸', '⁹'];

function checkPositiveInt(value, name) {
  if (!Number.isInteger(value) || value < 1) {
    throw new CalcError(ErrorCodes.INVALID_PRECISION, `${name} must be a positive integer`, { [name]: value });
  }
  return value;
}

function minusSign(options) {
  return options && options.minus === 'unicode' ? '\u2212' : '-';
}

function groupDigits(text, separator) {
  if (!separator || text.length <= 3) return text;
  let out = '';
  for (let i = 0; i < text.length; i += 1) {
    if (i > 0 && (text.length - i) % 3 === 0) out += separator;
    out += text[i];
  }
  return out;
}

function superscript(text) {
  return String(text).replace(/-/g, '\u207b').replace(/[0-9]/g, (d) => SUPERSCRIPT_DIGITS[Number(d)]);
}

function exponentSuffix(exp, style, minus) {
  const sign = exp < 0 ? minus : '';
  const digits = String(Math.abs(exp));
  if (style === 'unicode') return `\u00d710${exp < 0 ? '\u207b' : ''}${superscript(digits)}`;
  if (style === 'times') return `\u00d710^${sign}${digits}`;
  return `e${exp < 0 ? '-' : ''}${digits}`;
}

function splitPlain(negative, digits, order, trim) {
  let intPart;
  let fracPart;
  if (order >= 0) {
    if (digits.length <= order + 1) {
      intPart = digits + '0'.repeat(order + 1 - digits.length);
      fracPart = '';
    } else {
      intPart = digits.slice(0, order + 1);
      fracPart = digits.slice(order + 1);
    }
  } else {
    intPart = '0';
    fracPart = '0'.repeat(-order - 1) + digits;
  }
  if (trim) fracPart = fracPart.replace(/0+$/, '');
  return { intPart, fracPart, negative };
}

/**
 * Format a Decimal.
 *
 * @param {Decimal|string|number} value
 * @param {object} [options]
 * @param {'auto'|'normal'|'scientific'|'engineering'} [options.notation='auto']
 * @param {number} [options.precision]      significant digits (default: all digits of the value)
 * @param {string} [options.rounding='half-even']
 * @param {boolean} [options.trim=true]     drop trailing fractional zeros; false pads to precision
 * @param {boolean|string} [options.group=false]  digit grouping (true uses groupSeparator)
 * @param {string} [options.groupSeparator=',']
 * @param {string} [options.decimalSeparator='.']
 * @param {'e'|'times'|'unicode'} [options.exponentStyle='e']
 * @param {number} [options.scientificAbove=12]  auto notation switches at 10^this
 * @param {'-'|'unicode'} [options.minus='-']
 * @returns {string}
 */
export function formatDecimal(value, options = {}) {
  let dec;
  if (value instanceof Decimal) dec = value;
  else if (typeof value === 'number') dec = Decimal.fromNumber(value);
  else dec = Decimal.fromString(String(value));
  const rounding = normalizeRounding(options.rounding ?? 'half-even');
  const precision = options.precision == null ? null : checkPositiveInt(options.precision, 'precision');
  const trim = options.trim !== false;
  const rounded = precision == null ? dec : roundDecimal(dec, precision, rounding);
  if (rounded.coeff === 0n) return '0';

  const minus = minusSign(options);
  const exponentStyle = options.exponentStyle ?? 'e';
  const decimalSeparator = options.decimalSeparator ?? '.';
  const groupSeparator = options.group === true ? (options.groupSeparator ?? ',') : (typeof options.group === 'string' ? options.group : '');
  let notation = options.notation ?? 'auto';
  if (notation === 'auto') {
    const o = rounded.order();
    const above = options.scientificAbove ?? 12;
    notation = o < -4 || o >= above ? 'scientific' : 'normal';
  }

  if (notation === 'scientific' || notation === 'engineering') {
    let digits = rounded.coeff.toString();
    let order = rounded.order();
    if (!trim && precision != null && digits.length < precision) digits = digits.padEnd(precision, '0');
    let intDigits;
    let exp;
    if (notation === 'scientific') {
      intDigits = 1;
      exp = order;
    } else {
      exp = Math.floor(order / 3) * 3;
      intDigits = order - exp + 1;
    }
    let intPart;
    let fracPart;
    if (digits.length <= intDigits) {
      intPart = digits + '0'.repeat(intDigits - digits.length);
      fracPart = '';
    } else {
      intPart = digits.slice(0, intDigits);
      fracPart = digits.slice(intDigits);
    }
    if (trim) fracPart = fracPart.replace(/0+$/, '');
    if (groupSeparator) intPart = groupDigits(intPart, groupSeparator);
    let mantissa = fracPart ? `${intPart}${decimalSeparator}${fracPart}` : intPart;
    if (exp === 0 && options.omitExponentZero !== false) return `${rounded.sign < 0 ? minus : ''}${mantissa}`;
    return `${rounded.sign < 0 ? minus : ''}${mantissa}${exponentSuffix(exp, exponentStyle, minus)}`;
  }

  let digits = rounded.coeff.toString();
  if (!trim && precision != null && digits.length < precision) digits = digits.padEnd(precision, '0');
  const { intPart, fracPart } = splitPlain(rounded.sign < 0, digits, rounded.order(), trim);
  const groupedInt = groupSeparator ? groupDigits(intPart, groupSeparator) : intPart;
  const body = fracPart ? `${groupedInt}${decimalSeparator}${fracPart}` : groupedInt;
  return `${rounded.sign < 0 ? minus : ''}${body}`;
}

/**
 * Exact terminating decimal of a rational, or null when the denominator has
 * prime factors other than 2 and 5.
 * @returns {{negative: boolean, digits: string, scale: number}|null}
 */
export function terminatingDecimal(r) {
  const rat = r instanceof Rational ? r : Rational.fromString(String(r));
  if (rat.n === 0n) return { negative: false, digits: '0', scale: 0 };
  let d = rat.d;
  let a = 0;
  let b = 0;
  while (d % 2n === 0n) { d /= 2n; a += 1; }
  while (d % 5n === 0n) { d /= 5n; b += 1; }
  if (d !== 1n) return null;
  const k = Math.max(a, b);
  const m = (rat.n < 0n ? -rat.n : rat.n) * 2n ** BigInt(k - a) * 5n ** BigInt(k - b);
  return { negative: rat.n < 0n, digits: m.toString(), scale: k };
}

/**
 * Long division of a rational, exposing the non-repeating and repeating
 * digit blocks. Returns null when the repeating cycle exceeds `maxCycle`.
 *
 * @returns {{negative: boolean, integerPart: string, nonRepeating: string,
 *            repeating: string, terminates: boolean}|null}
 */
export function repeatingDecimal(r, { maxCycle = 2000 } = {}) {
  const rat = r instanceof Rational ? r : Rational.fromString(String(r));
  const negative = rat.n < 0n;
  let n = negative ? -rat.n : rat.n;
  const d = rat.d;
  const integerPart = (n / d).toString();
  let rem = n % d;
  if (rem === 0n) return { negative, integerPart, nonRepeating: '', repeating: '', terminates: true };
  const seen = new Map();
  const digits = [];
  let cycleStart = -1;
  while (rem !== 0n) {
    const key = rem.toString();
    if (seen.has(key)) {
      cycleStart = seen.get(key);
      break;
    }
    seen.set(key, digits.length);
    if (digits.length > maxCycle) return null;
    rem *= 10n;
    digits.push(Number(rem / d));
    rem %= d;
  }
  if (cycleStart < 0) {
    return { negative, integerPart, nonRepeating: digits.join(''), repeating: '', terminates: true };
  }
  return {
    negative,
    integerPart,
    nonRepeating: digits.slice(0, cycleStart).join(''),
    repeating: digits.slice(cycleStart).join(''),
    terminates: false,
  };
}

/** Format an integer with optional digit grouping. */
export function formatInteger(value, options = {}) {
  const n = typeof value === 'bigint' ? value : BigInt(value);
  const minus = minusSign(options);
  const groupSeparator = options.group === true ? (options.groupSeparator ?? ',') : (typeof options.group === 'string' ? options.group : '');
  const mag = (n < 0n ? -n : n).toString();
  const grouped = groupSeparator ? groupDigits(mag, groupSeparator) : mag;
  return `${n < 0n ? minus : ''}${grouped}`;
}

/**
 * Format a Rational.
 *
 * @param {Rational|string} value
 * @param {object} [options]
 * @param {'fraction'|'mixed'|'decimal'|'recurring'} [options.style='fraction']
 * @param {number} [options.precision=20]  significant digits for decimal output
 * @param {string} [options.rounding='half-even']
 * @param {boolean} [options.recurring=false]  use repeating-decimal notation when non-terminating
 * @param {number} [options.maxCycle=2000]
 * plus every option accepted by formatDecimal for decimal output
 * @returns {string}
 */
export function formatRational(value, options = {}) {
  const rat = value instanceof Rational ? value : Rational.fromString(String(value));
  const minus = minusSign(options);
  const style = options.style ?? 'fraction';
  if (style === 'fraction') {
    if (rat.d === 1n) return formatInteger(rat.n, options);
    const num = (rat.n < 0n ? -rat.n : rat.n).toString();
    return `${rat.n < 0n ? minus : ''}${num}/${rat.d}`;
  }
  if (style === 'mixed') {
    if (rat.d === 1n) return formatInteger(rat.n, options);
    const negative = rat.n < 0n;
    const a = negative ? -rat.n : rat.n;
    const whole = a / rat.d;
    const rem = a % rat.d;
    if (whole === 0n) return `${negative ? minus : ''}${rem}/${rat.d}`;
    return `${negative ? minus : ''}${whole} ${rem}/${rat.d}`;
  }

  const precision = options.precision == null ? 20 : checkPositiveInt(options.precision, 'precision');
  const rounding = normalizeRounding(options.rounding ?? 'half-even');
  const notation = options.notation ?? (style === 'scientific' || style === 'engineering' ? style : 'auto');

  if (style === 'recurring' || options.recurring) {
    const rep = repeatingDecimal(rat, { maxCycle: options.maxCycle ?? 2000 });
    if (rep && rep.terminates) {
      return formatDecimal(Decimal.fromRational(rat, Math.max(precision, 1), rounding), {
        ...options,
        notation: options.notation ?? 'normal',
        precision: undefined,
      });
    }
    if (rep && rep.repeating.length <= (options.maxCycle ?? 2000)) {
      const body = rep.nonRepeating
        ? `${rep.integerPart}.${rep.nonRepeating}(${rep.repeating})`
        : `${rep.integerPart}.(${rep.repeating})`;
      return `${rep.negative ? minus : ''}${body}`;
    }
  }

  const rounded = Decimal.fromRational(rat, precision, rounding);
  return formatDecimal(rounded, { ...options, precision, notation });
}

/** Convenience wrapper for JavaScript numbers (read through their decimal text). */
export function formatNumber(x, options = {}) {
  return formatDecimal(Decimal.fromNumber(x), options);
}

// ---------------------------------------------------------------------------
// LaTeX output
// ---------------------------------------------------------------------------

function latexExponentSuffix(exp) {
  return `\\times 10^{${exp}}`;
}

/** LaTeX rendering of a Decimal: plain, scientific or engineering. */
export function toLatexDecimal(value, options = {}) {
  let dec;
  if (value instanceof Decimal) dec = value;
  else if (typeof value === 'number') dec = Decimal.fromNumber(value);
  else dec = Decimal.fromString(String(value));
  const rounding = normalizeRounding(options.rounding ?? 'half-even');
  const precision = options.precision == null ? null : checkPositiveInt(options.precision, 'precision');
  const trim = options.trim !== false;
  const rounded = precision == null ? dec : roundDecimal(dec, precision, rounding);
  if (rounded.coeff === 0n) return '0';
  let notation = options.notation ?? 'auto';
  if (notation === 'auto') {
    const o = rounded.order();
    const above = options.scientificAbove ?? 12;
    notation = o < -4 || o >= above ? 'scientific' : 'normal';
  }
  const sign = rounded.sign < 0 ? '-' : '';
  if (notation === 'normal') {
    let digits = rounded.coeff.toString();
    if (!trim && precision != null && digits.length < precision) digits = digits.padEnd(precision, '0');
    const { intPart, fracPart } = splitPlain(rounded.sign < 0, digits, rounded.order(), trim);
    return `${sign}${fracPart ? `${intPart}.${fracPart}` : intPart}`;
  }
  let digits = rounded.coeff.toString();
  const order = rounded.order();
  if (!trim && precision != null && digits.length < precision) digits = digits.padEnd(precision, '0');
  let intDigits;
  let exp;
  if (notation === 'engineering') {
    exp = Math.floor(order / 3) * 3;
    intDigits = order - exp + 1;
  } else {
    exp = order;
    intDigits = 1;
  }
  let intPart;
  let fracPart;
  if (digits.length <= intDigits) {
    intPart = digits + '0'.repeat(intDigits - digits.length);
    fracPart = '';
  } else {
    intPart = digits.slice(0, intDigits);
    fracPart = digits.slice(intDigits);
  }
  if (trim) fracPart = fracPart.replace(/0+$/, '');
  const mantissa = fracPart ? `${intPart}.${fracPart}` : intPart;
  if (exp === 0) return `${sign}${mantissa}`;
  return `${sign}${mantissa}${latexExponentSuffix(exp)}`;
}

/**
 * LaTeX rendering of a Rational.
 * styles: 'fraction' (default), 'mixed', 'decimal', 'recurring'.
 */
export function toLatexRational(value, options = {}) {
  const rat = value instanceof Rational ? value : Rational.fromString(String(value));
  const style = options.style ?? 'fraction';
  if (style === 'fraction') {
    if (rat.d === 1n) return rat.n.toString();
    const sign = rat.n < 0n ? '-' : '';
    const num = rat.n < 0n ? -rat.n : rat.n;
    return `${sign}\\frac{${num}}{${rat.d}}`;
  }
  if (style === 'mixed') {
    if (rat.d === 1n) return rat.n.toString();
    const sign = rat.n < 0n ? '-' : '';
    const a = rat.n < 0n ? -rat.n : rat.n;
    const whole = a / rat.d;
    const rem = a % rat.d;
    if (whole === 0n) return `${sign}\\frac{${rem}}{${rat.d}}`;
    return `${sign}${whole}\\frac{${rem}}{${rat.d}}`;
  }
  if (style === 'recurring' || options.recurring) {
    const rep = repeatingDecimal(rat, { maxCycle: options.maxCycle ?? 2000 });
    if (rep && rep.terminates) {
      const digits = rep.nonRepeating;
      const body = digits ? `${rep.integerPart}.${digits}` : rep.integerPart;
      return `${rep.negative ? '-' : ''}${body}`;
    }
    if (rep) {
      const head = rep.nonRepeating ? `${rep.integerPart}.${rep.nonRepeating}` : `${rep.integerPart}.`;
      return `${rep.negative ? '-' : ''}${head}\\overline{${rep.repeating}}`;
    }
  }
  const precision = options.precision == null ? 20 : checkPositiveInt(options.precision, 'precision');
  return toLatexDecimal(Decimal.fromRational(rat, precision, normalizeRounding(options.rounding ?? 'half-even')), {
    ...options,
    precision,
  });
}

export default {
  formatDecimal,
  formatRational,
  formatInteger,
  formatNumber,
  terminatingDecimal,
  repeatingDecimal,
  toLatexDecimal,
  toLatexRational,
};
