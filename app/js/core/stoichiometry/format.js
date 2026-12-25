/**
 * Number formatting for chemistry results.
 *
 * Stoichiometry results are reported to three significant figures by default
 * (the convention used throughout the calculator), while molar masses keep
 * five significant figures from the atomic-weight table with insignificant
 * trailing zeros removed.
 */

const FLOAT_EPS = Number.EPSILON;

function roundToSignificant(value, sigFigs) {
  if (value === 0) return 0;
  const sign = value < 0 ? -1 : 1;
  const abs = Math.abs(value);
  const exponent = Math.floor(Math.log10(abs));
  const decimals = sigFigs - 1 - exponent;
  const scale = Math.pow(10, decimals);
  const roundedAbs = Math.floor(abs * scale * (1 + 4 * FLOAT_EPS) + 0.5) / scale;
  return sign * roundedAbs;
}

export function formatSignificant(value, sigFigs = 3, options = {}) {
  const { trim = false } = options;
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new TypeError(`formatSignificant expected a finite number, received ${String(value)}`);
  }
  if (!Number.isInteger(sigFigs) || sigFigs < 1 || sigFigs > 15) {
    throw new RangeError(`sigFigs must be an integer from 1 to 15, received ${String(sigFigs)}`);
  }
  if (value === 0) return '0';

  const rounded = roundToSignificant(value, sigFigs);
  if (rounded === 0) return '0';
  const exponent = Math.floor(Math.log10(Math.abs(rounded)));

  // Very large or very small magnitudes use scientific notation.
  if (exponent >= 6 || exponent <= -5) {
    const mantissa = rounded / Math.pow(10, exponent);
    let mantissaText = mantissa.toFixed(sigFigs - 1);
    if (trim) mantissaText = trimFraction(mantissaText);
    return `${mantissaText}×10^${exponent}`;
  }

  const decimals = Math.max(0, sigFigs - 1 - exponent);
  let text = rounded.toFixed(decimals);
  if (trim) text = trimFraction(text);
  return text;
}

function trimFraction(text) {
  if (!text.includes('.')) return text;
  return text.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
}

/** Format a number with a fixed number of decimal places (no trailing-zero trimming). */
export function formatFixed(value, decimals = 2) {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new TypeError(`formatFixed expected a finite number, received ${String(value)}`);
  }
  return value.toFixed(decimals);
}

/** Format a value with its unit, e.g. "35.7 g". */
export function formatQuantity(value, unit, sigFigs = 3, options = {}) {
  const number = formatSignificant(value, sigFigs, options);
  if (!unit) return number;
  if (unit === '%') return `${number} %`;
  return `${number} ${unit}`;
}

/** Format a percentage to two decimal places, e.g. "11.19 %". */
export function formatPercent(value, decimals = 2) {
  return `${formatFixed(value, decimals)} %`;
}

/** Round a number to a fixed number of decimal places, returning a number. */
export function roundTo(value, decimals = 2) {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new TypeError(`roundTo expected a finite number, received ${String(value)}`);
  }
  const sign = value < 0 ? -1 : 1;
  const scale = Math.pow(10, decimals);
  return sign * Math.floor(Math.abs(value) * scale * (1 + 4 * FLOAT_EPS) + 0.5) / scale;
}

export default { formatSignificant, formatFixed, formatQuantity, formatPercent, roundTo };
