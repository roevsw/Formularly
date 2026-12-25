/**
 * Formatting for complex numbers: rectangular and polar text, exact fractions
 * or decimal renderings, and LaTeX output suitable for the equation editor.
 */

import {
  Rational,
  formatRational,
  formatFloat,
  fractionString,
  terminatingDecimalString,
} from './numeric.js';
import { Complex } from './complex.js';

function normalizeOptions(options = {}) {
  let exact = options.exact ?? 'auto';
  if (exact === true) exact = 'fraction';
  else if (exact === false) exact = 'decimal';
  if (!['auto', 'fraction', 'decimal'].includes(exact)) {
    throw new RangeError(`Unknown exact mode: ${exact}`);
  }
  const precision = options.precision ?? 12;
  const notation = options.notation || 'auto';
  const rounding = options.rounding || 'half-up';
  if (!Number.isInteger(precision) || precision < 1 || precision > 1000) {
    throw new RangeError('precision must be an integer between 1 and 1000');
  }
  if (!['auto', 'normal', 'scientific', 'engineering'].includes(notation)) {
    throw new RangeError(`Unknown notation: ${notation}`);
  }
  if (!['half-up', 'half-even', 'half-down', 'truncate'].includes(rounding)) {
    throw new RangeError(`Unknown rounding mode: ${rounding}`);
  }
  const stripTrailingZeros = options.stripTrailingZeros !== false;
  return {
    exact,
    precision,
    notation,
    rounding,
    stripTrailingZeros,
    mixed: options.mixed === true,
    angleUnit: options.angleUnit || 'rad',
    polarSyntax: options.polarSyntax || 'angle',
  };
}

function formatExactNumber(rat, opts) {
  if (rat.isInteger()) return rat.n.toString();
  if (opts.exact === 'fraction') return fractionString(rat, { mixed: opts.mixed });
  if (opts.exact === 'decimal') {
    return formatRational(rat, {
      precision: opts.precision,
      notation: opts.notation,
      rounding: opts.rounding,
      stripTrailingZeros: opts.stripTrailingZeros,
    });
  }
  // auto: show a short terminating decimal, otherwise keep the exact fraction
  const terminating = terminatingDecimalString(rat, opts.precision);
  if (terminating !== null) return terminating;
  return fractionString(rat, { mixed: opts.mixed });
}

function formatNumberPart(rat, numericValue, opts) {
  if (rat) return formatExactNumber(rat, opts);
  return formatFloat(numericValue, {
    precision: opts.precision,
    notation: opts.notation,
    rounding: opts.rounding,
    stripTrailingZeros: opts.stripTrailingZeros,
  });
}

function wrapImaginaryCoefficient(text) {
  if (text === '1') return 'i';
  if (text === '-1') return '-i';
  const needsParens = text.includes('/') || /\s/.test(text) || /e[+-]/i.test(text);
  return needsParens ? `(${text})i` : `${text}i`;
}

function formatRect(z, opts) {
  if (z.isNaN()) return 'NaN';
  const reZero = z.exact ? z.reRat.n === 0n : z.re === 0;
  const imZero = z.exact ? z.imRat.n === 0n : z.im === 0;
  if (reZero && imZero) return '0';
  const reStr = reZero ? '' : formatNumberPart(z.exact ? z.reRat : null, z.re, opts);
  if (imZero) return reStr;
  const negIm = z.exact ? z.imRat.n < 0n : z.im < 0;
  const magRat = z.exact ? z.imRat.abs() : null;
  const magNum = z.exact ? magRat.toNumber() : Math.abs(z.im);
  const magStr = formatNumberPart(magRat, magNum, opts);
  const imagText = wrapImaginaryCoefficient(magStr);
  if (reZero) return `${negIm ? '-' : ''}${imagText}`;
  return `${reStr}${negIm ? '-' : '+'}${imagText}`;
}

function angleSuffix(unit) {
  if (unit === 'deg') return '°';
  if (unit === 'grad') return ' grad';
  return '';
}

/**
 * Format a complex number in polar form.
 * Options: angleUnit ('rad'|'deg'|'grad'), polarSyntax ('angle'|'trig'|'exp').
 */
export function formatPolar(value, options = {}) {
  const z = Complex.from(value);
  const opts = normalizeOptions(options);
  if (z.isNaN()) return 'NaN';
  if (z.isZero()) return '0';
  const unit = opts.angleUnit;
  if (!['rad', 'deg', 'grad'].includes(unit)) throw new RangeError(`Unknown angle unit: ${unit}`);
  if (!['angle', 'trig', 'exp', 'cis'].includes(opts.polarSyntax)) {
    throw new RangeError(`Unknown polar syntax: ${opts.polarSyntax}`);
  }
  const r = z.abs();
  const theta = unit === 'deg' ? z.argDegrees() : unit === 'grad' ? z.argGradians() : z.arg();
  const numberOpts = {
    precision: opts.precision,
    notation: opts.notation,
    rounding: opts.rounding,
    stripTrailingZeros: opts.stripTrailingZeros,
  };
  const rStr = formatFloat(r, numberOpts);
  const thetaStr = formatFloat(theta, numberOpts);
  const suffix = angleSuffix(unit);
  if (opts.polarSyntax === 'angle') return `${rStr}∠${thetaStr}${suffix}`;
  if (opts.polarSyntax === 'cis') return `${rStr} cis(${thetaStr}${suffix})`;
  if (opts.polarSyntax === 'trig') {
    return `${rStr}(cos(${thetaStr}${suffix}) + i sin(${thetaStr}${suffix}))`;
  }
  return `${rStr}e^(i·${thetaStr}${suffix})`;
}

/**
 * Format a complex number as text.
 *
 * Options:
 *   form         'rect' (default) | 'polar'
 *   exact        'auto' | 'fraction' | 'decimal'
 *   precision    significant digits for decimal output (default 12)
 *   notation     'auto' | 'normal' | 'scientific' | 'engineering'
 *   rounding     'half-up' | 'half-even' | 'half-down' | 'truncate'
 *   angleUnit    'rad' | 'deg' | 'grad' (polar form)
 *   polarSyntax  'angle' | 'trig' | 'exp' (polar form)
 */
export function formatComplex(value, options = {}) {
  const z = Complex.from(value);
  const opts = normalizeOptions(options);
  const form = options.form || 'rect';
  if (!['rect', 'polar'].includes(form)) throw new RangeError(`Unknown form: ${form}`);
  if (form === 'polar') return formatPolar(z, options);
  return formatRect(z, opts);
}

function latexNumberFromFloat(x, opts) {
  if (Number.isNaN(x)) return '\\mathrm{NaN}';
  if (x === Infinity) return '\\infty';
  if (x === -Infinity) return '-\\infty';
  const plain = formatFloat(x, {
    precision: opts.precision,
    notation: opts.notation,
    rounding: opts.rounding,
    stripTrailingZeros: opts.stripTrailingZeros,
  });
  return latexFromPlain(plain);
}

function latexFromPlain(text) {
  return text.replace(/e([+-]?\d+)/i, (_, exponent) => {
    const normalized = exponent.startsWith('+') ? exponent.slice(1) : exponent;
    return `\\times 10^{${normalized}}`;
  });
}

function latexExactNumber(rat, opts) {
  if (rat.isInteger()) return rat.n.toString();
  if (opts.exact === 'decimal') {
    const plain = formatRational(rat, {
      precision: opts.precision,
      notation: opts.notation,
      rounding: opts.rounding,
      stripTrailingZeros: opts.stripTrailingZeros,
    });
    return latexFromPlain(plain);
  }
  if (opts.exact === 'auto') {
    const terminating = terminatingDecimalString(rat, opts.precision);
    if (terminating !== null) return latexFromPlain(terminating);
  }
  const neg = rat.n < 0n;
  const n = neg ? -rat.n : rat.n;
  const d = rat.d;
  if (opts.mixed && n > d) {
    const whole = n / d;
    const rem = n % d;
    return `${neg ? '-' : ''}${whole}\\frac{${rem}}{${d}}`;
  }
  return `${neg ? '-' : ''}\\frac{${n}}{${d}}`;
}

function latexNumberPart(rat, numericValue, opts) {
  if (rat) return latexExactNumber(rat, opts);
  return latexNumberFromFloat(numericValue, opts);
}

function latexRect(z, opts) {
  if (z.isNaN()) return '\\mathrm{NaN}';
  const reZero = z.exact ? z.reRat.n === 0n : z.re === 0;
  const imZero = z.exact ? z.imRat.n === 0n : z.im === 0;
  if (reZero && imZero) return '0';
  const reStr = reZero ? '' : latexNumberPart(z.exact ? z.reRat : null, z.re, opts);
  if (imZero) return reStr;
  const negIm = z.exact ? z.imRat.n < 0n : z.im < 0;
  const magRat = z.exact ? z.imRat.abs() : null;
  const magNum = z.exact ? magRat.toNumber() : Math.abs(z.im);
  const magStr = latexNumberPart(magRat, magNum, opts);
  let imagText;
  if (magStr === '1') imagText = 'i';
  else if (magStr.includes('\\frac')) imagText = `${magStr}i`;
  else imagText = `${magStr}i`;
  if (reZero) return `${negIm ? '-' : ''}${imagText}`;
  return `${reStr}${negIm ? '-' : '+'}${imagText}`;
}

function latexPolar(z, options, opts) {
  if (z.isNaN()) return '\\mathrm{NaN}';
  if (z.isZero()) return '0';
  const unit = opts.angleUnit;
  if (!['rad', 'deg', 'grad'].includes(unit)) throw new RangeError(`Unknown angle unit: ${unit}`);
  const syntax = options.polarSyntax || 'trig';
  if (!['trig', 'exp', 'angle', 'cis'].includes(syntax)) {
    throw new RangeError(`Unknown polar syntax: ${syntax}`);
  }
  const r = z.abs();
  const theta = unit === 'deg' ? z.argDegrees() : unit === 'grad' ? z.argGradians() : z.arg();
  const numberOpts = {
    precision: opts.precision,
    notation: opts.notation,
    rounding: opts.rounding,
    stripTrailingZeros: opts.stripTrailingZeros,
  };
  const rStr = latexNumberFromFloat(r, numberOpts);
  const thetaStr = latexNumberFromFloat(theta, numberOpts);
  const suffix = unit === 'deg' ? '^\\circ' : unit === 'grad' ? '\\,\\mathrm{grad}' : '';
  if (syntax === 'trig') {
    return `${rStr}\\left(\\cos ${thetaStr}${suffix}+i\\sin ${thetaStr}${suffix}\\right)`;
  }
  if (syntax === 'exp') {
    return `${rStr}e^{i${thetaStr}${suffix}}`;
  }
  if (syntax === 'cis') {
    return `${rStr}\\operatorname{cis}\\left(${thetaStr}${suffix}\\right)`;
  }
  return `${rStr}\\angle ${thetaStr}${suffix}`;
}

/**
 * Render a complex number as LaTeX without surrounding math delimiters.
 * Accepts the same options as formatComplex, plus polarSyntax for polar form.
 */
export function toLatex(value, options = {}) {
  const z = Complex.from(value);
  const opts = normalizeOptions(options);
  const form = options.form || 'rect';
  if (!['rect', 'polar'].includes(form)) throw new RangeError(`Unknown form: ${form}`);
  if (form === 'polar') return latexPolar(z, options, opts);
  return latexRect(z, opts);
}

export { Rational };
