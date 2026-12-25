/**
 * Exact number-base parsing, formatting and conversion.
 *
 * Pure ES module, no external dependencies. Integers are arbitrary-precision
 * BigInt values; fractional literals and rational inputs use the exact shape
 * { numerator: bigint, denominator: bigint } with denominator > 0 and
 * gcd(|numerator|, denominator) = 1.
 *
 * Literal syntax
 *   [sign] [prefix | radix#] digits [ "." digits ] [subscript-base]
 *
 *   sign           +, - or U+2212 MINUS SIGN
 *   prefix         0b (2), 0o (8), 0d (10), 0x (16), case-insensitive
 *   radix#         2#1010, 16#FF.8 — the radix is written in decimal
 *   subscript      FF₁₆, 101.1₂ — Unicode subscripts U+2080..U+2089
 *   digits         0-9 and A-Z (case-insensitive), bases 2..36
 *   separators     "_" or a single space-like character between digits
 *
 * Bases 2..36 are supported everywhere. Conversion of fractional values is
 * exact when the expansion terminates in the target base; otherwise the caller
 * chooses a precision and a rounding mode, or asks for repeating notation.
 */

export const MIN_BASE = 2;
export const MAX_BASE = 36;
export const DEFAULT_PRECISION = 20;

/** Canonical rounding mode names accepted by formatRational(). */
export const ROUNDING_MODES = Object.freeze([
  'half-up',
  'half-down',
  'half-even',
  'truncate',
  'away-from-zero',
  'ceil',
  'floor',
]);

/** Prefixes used when the prefix option is enabled. */
export const BASE_PREFIXES = Object.freeze({ 2: '0b', 8: '0o', 16: '0x' });

const PREFIX_TO_BASE = Object.freeze({ b: 2, o: 8, d: 10, x: 16 });
const ROUNDING_ALIASES = Object.freeze({
  'half-up': 'half-up',
  'half-away-from-zero': 'half-up',
  'half-down': 'half-down',
  'half-toward-zero': 'half-down',
  'half-even': 'half-even',
  'bankers': 'half-even',
  'banker': 'half-even',
  'truncate': 'truncate',
  'trunc': 'truncate',
  'toward-zero': 'truncate',
  'towards-zero': 'truncate',
  'away-from-zero': 'away-from-zero',
  'up': 'away-from-zero',
  'ceil': 'ceil',
  'ceiling': 'ceil',
  'floor': 'floor',
});

/**
 * Error thrown for malformed literals, unsupported bases and invalid options.
 * `code` is stable and machine-readable; `position` is a 1-based index into
 * the original input string where one can be identified.
 */
export class BaseError extends Error {
  constructor(code, message, details = {}) {
    super(message);
    this.name = 'BaseError';
    this.code = code;
    Object.assign(this, details);
  }
}

/* -------------------------------------------------------------------------- */
/* Digits and base names                                                      */
/* -------------------------------------------------------------------------- */

/** Value of an ASCII digit character (0-9, A-Z, a-z), or -1 when not a digit. */
export function digitValue(ch) {
  if (typeof ch !== 'string' || ch.length === 0) return -1;
  const code = ch.charCodeAt(0);
  if (code >= 48 && code <= 57) return code - 48;
  if (code >= 65 && code <= 90) return code - 55;
  if (code >= 97 && code <= 122) return code - 87;
  return -1;
}

/** Character for a digit value 0..35; `uppercase` selects A-Z or a-z. */
export function digitChar(value, uppercase = true) {
  if (!Number.isInteger(value) || value < 0 || value > 35) {
    throw new RangeError(`Digit value must be an integer from 0 to 35, got ${value}`);
  }
  if (value < 10) return String(value);
  return String.fromCharCode((uppercase ? 65 : 97) + value - 10);
}

/**
 * Normalise a base given as a number or a name ('bin', 'oct', 'dec', 'hex',
 * 'binary', 'octal', 'decimal', 'hexadecimal', 'base16', '16').
 */
export function normalizeBase(base) {
  if (typeof base === 'number') {
    if (Number.isInteger(base) && base >= MIN_BASE && base <= MAX_BASE) return base;
    throw new BaseError('INVALID_BASE', `Base must be an integer from ${MIN_BASE} to ${MAX_BASE}, got ${base}`, { base });
  }
  if (typeof base === 'string') {
    const raw = base.trim().toLowerCase();
    const named = {
      bin: 2, binary: 2,
      oct: 8, octal: 8,
      dec: 10, decimal: 10,
      hex: 16, hexadecimal: 16,
    };
    if (Object.prototype.hasOwnProperty.call(named, raw)) return named[raw];
    const match = /^(?:base\s*)?([0-9]{1,2})$/.exec(raw);
    if (match) {
      const n = Number(match[1]);
      if (n >= MIN_BASE && n <= MAX_BASE) return n;
    }
    throw new BaseError('INVALID_BASE', `Unknown base "${base}"`, { base });
  }
  throw new BaseError('INVALID_BASE', `Base must be a number or name, got ${typeof base}`, { base });
}

/** Human-readable name for a base: binary, octal, decimal, hexadecimal or "base N". */
export function baseName(base) {
  const n = normalizeBase(base);
  if (n === 2) return 'binary';
  if (n === 8) return 'octal';
  if (n === 10) return 'decimal';
  if (n === 16) return 'hexadecimal';
  return `base ${n}`;
}

/* -------------------------------------------------------------------------- */
/* Small BigInt helpers                                                       */
/* -------------------------------------------------------------------------- */

function absBig(value) {
  return value < 0n ? -value : value;
}

function gcdBig(a, b) {
  let x = absBig(a);
  let y = absBig(b);
  while (y !== 0n) {
    const t = x % y;
    x = y;
    y = t;
  }
  return x === 0n ? 1n : x;
}

function isWhitespace(ch) {
  return /\s/u.test(ch);
}

function isSeparator(ch) {
  return ch === '_' || isWhitespace(ch);
}

function isAsciiAlnum(ch) {
  const c = ch.charCodeAt(0);
  return (c >= 48 && c <= 57) || (c >= 65 && c <= 90) || (c >= 97 && c <= 122);
}

function isSubscriptDigit(ch) {
  const c = ch.charCodeAt(0);
  return c >= 0x2080 && c <= 0x2089;
}

function subscriptDigitValue(ch) {
  return ch.charCodeAt(0) - 0x2080;
}

function trimBounds(input) {
  let start = 0;
  let end = input.length;
  while (start < end && isWhitespace(input[start])) start++;
  while (end > start && isWhitespace(input[end - 1])) end--;
  return { start, end };
}

function isAutoBase(base) {
  if (base === undefined || base === null || base === 0 || base === false) return true;
  if (typeof base === 'string') {
    const t = base.trim().toLowerCase();
    return t === '' || t === 'auto';
  }
  return false;
}

/* -------------------------------------------------------------------------- */
/* Literal parsing                                                            */
/* -------------------------------------------------------------------------- */

function parseSubscriptSpec(input, start, end) {
  let j = start;
  let digits = '';
  while (j < end && isSubscriptDigit(input[j])) {
    digits += String(subscriptDigitValue(input[j]));
    j++;
  }
  const base = Number(digits);
  if (!Number.isInteger(base) || base < MIN_BASE || base > MAX_BASE) {
    throw new BaseError(
      'INVALID_BASE',
      `Base subscript ${digits} is outside ${MIN_BASE}..${MAX_BASE}`,
      { position: start + 1, input, base },
    );
  }
  return { base, next: j, position: start + 1 };
}

function parseLiteralInternal(text, options = {}) {
  if (typeof text !== 'string') {
    throw new TypeError('Base literal must be a string');
  }
  const input = text;
  const { start, end } = trimBounds(input);
  if (start >= end) {
    throw new BaseError('EMPTY', 'Expected a number literal', { position: 0, input });
  }

  let explicitBase = null;
  if (!isAutoBase(options.base)) {
    explicitBase = normalizeBase(options.base);
  }

  let i = start;
  let negative = false;
  if (input[i] === '+' || input[i] === '-' || input[i] === '\u2212') {
    negative = input[i] !== '+';
    i++;
    if (i >= end) {
      throw new BaseError('INVALID_SYNTAX', `Missing digits after sign at position ${i + 1}`, { position: i + 1, input });
    }
  }

  /** Base specifiers written in the literal itself (prefix, radix# or suffix). */
  const syntacticBases = [];

  // Prefix form: 0b, 0o, 0d, 0x.
  let usedPrefix = false;
  if (i + 1 < end && input[i] === '0') {
    const prefixBase = PREFIX_TO_BASE[input[i + 1].toLowerCase()];
    if (prefixBase !== undefined) {
      syntacticBases.push({ base: prefixBase, kind: 'prefix', position: i + 1 });
      i += 2;
      usedPrefix = true;
    }
  }

  // Ada-style radix form: 16#FF.8 (only when no prefix was consumed).
  if (!usedPrefix) {
    let j = i;
    while (j < end && input[j] >= '0' && input[j] <= '9') j++;
    if (j > i && j < end && input[j] === '#') {
      const radixText = input.slice(i, j);
      const radix = Number(radixText);
      if (!Number.isInteger(radix) || radix < MIN_BASE || radix > MAX_BASE) {
        throw new BaseError(
          'INVALID_BASE',
          `Radix ${radixText} is outside ${MIN_BASE}..${MAX_BASE}`,
          { position: i + 1, input, base: radix },
        );
      }
      syntacticBases.push({ base: radix, kind: 'radix', position: i + 1 });
      i = j + 1;
    }
  }

  const intDigits = [];
  const fracDigits = [];
  let sawDigit = false;
  let prevWasDigit = false;
  let sawPoint = false;
  let pointPos = -1;
  let suffix = null;

  // Integer part.
  while (i < end) {
    const ch = input[i];
    if (ch === '.') {
      sawPoint = true;
      pointPos = i;
      prevWasDigit = false;
      i++;
      break;
    }
    if (isSubscriptDigit(ch)) {
      suffix = parseSubscriptSpec(input, i, end);
      i = suffix.next;
      break;
    }
    if (isSeparator(ch)) {
      if (!prevWasDigit || i + 1 >= end || !isAsciiAlnum(input[i + 1])) {
        throw new BaseError('SEPARATOR', `Misplaced digit separator at position ${i + 1}`, { position: i + 1, input });
      }
      prevWasDigit = false;
      i++;
      continue;
    }
    if (!isAsciiAlnum(ch)) {
      throw new BaseError('INVALID_DIGIT', `Invalid digit "${ch}" at position ${i + 1}`, { position: i + 1, input, digit: ch });
    }
    intDigits.push({ value: digitValue(ch), ch, pos: i + 1 });
    sawDigit = true;
    prevWasDigit = true;
    i++;
  }

  // Fraction part.
  if (sawPoint) {
    let fracCount = 0;
    while (i < end) {
      const ch = input[i];
      if (isSubscriptDigit(ch)) {
        suffix = parseSubscriptSpec(input, i, end);
        i = suffix.next;
        break;
      }
      if (isSeparator(ch)) {
        if (!prevWasDigit || i + 1 >= end || !isAsciiAlnum(input[i + 1])) {
          throw new BaseError('SEPARATOR', `Misplaced digit separator at position ${i + 1}`, { position: i + 1, input });
        }
        prevWasDigit = false;
        i++;
        continue;
      }
      if (!isAsciiAlnum(ch)) {
        throw new BaseError('INVALID_DIGIT', `Invalid digit "${ch}" at position ${i + 1}`, { position: i + 1, input, digit: ch });
      }
      fracDigits.push({ value: digitValue(ch), ch, pos: i + 1 });
      fracCount++;
      sawDigit = true;
      prevWasDigit = true;
      i++;
    }
    if (fracCount === 0) {
      throw new BaseError(
        'MISSING_DIGITS',
        `Expected at least one digit after the radix point at position ${pointPos + 1}`,
        { position: pointPos + 1, input },
      );
    }
  }

  if (!sawDigit) {
    const pos = Math.min(i + 1, end);
    throw new BaseError('MISSING_DIGITS', 'Expected at least one digit', { position: pos, input });
  }

  if (suffix) {
    if (i < end) {
      throw new BaseError(
        'INVALID_SYNTAX',
        `Unexpected character "${input[i]}" after base suffix at position ${i + 1}`,
        { position: i + 1, input },
      );
    }
    if (syntacticBases.length > 0) {
      throw new BaseError('BASE_CONFLICT', 'A literal may carry only one base specifier', { position: suffix.position, input });
    }
    syntacticBases.push({ base: suffix.base, kind: 'suffix', position: suffix.position });
  }

  // Resolve the base: explicit option, literal specifier, or decimal.
  if (syntacticBases.length > 1) {
    throw new BaseError('BASE_CONFLICT', 'A literal may carry only one base specifier', {
      position: syntacticBases[1].position,
      input,
    });
  }
  let base;
  if (syntacticBases.length === 1) {
    const spec = syntacticBases[0];
    if (explicitBase !== null && explicitBase !== spec.base) {
      throw new BaseError(
        'BASE_CONFLICT',
        `Literal base ${spec.base} does not match the requested base ${explicitBase}`,
        { position: spec.position, input, base: explicitBase, literalBase: spec.base },
      );
    }
    base = spec.base;
  } else {
    base = explicitBase === null ? 10 : explicitBase;
  }

  // Validate every digit against the resolved base.
  for (const list of [intDigits, fracDigits]) {
    for (const d of list) {
      if (d.value < 0 || d.value >= base) {
        throw new BaseError(
          'INVALID_DIGIT',
          `Digit "${d.ch}" is not valid in base ${base} at position ${d.pos}`,
          { position: d.pos, input, digit: d.ch, base },
        );
      }
    }
  }

  const baseBig = BigInt(base);
  let intValue = 0n;
  for (const d of intDigits) intValue = intValue * baseBig + BigInt(d.value);
  let fracValue = 0n;
  for (const d of fracDigits) fracValue = fracValue * baseBig + BigInt(d.value);

  let numerator;
  let denominator;
  if (fracDigits.length === 0) {
    numerator = intValue;
    denominator = 1n;
  } else {
    denominator = baseBig ** BigInt(fracDigits.length);
    numerator = intValue * denominator + fracValue;
  }
  const g = gcdBig(numerator, denominator);
  numerator /= g;
  denominator /= g;
  if (negative && numerator !== 0n) numerator = -numerator;

  return {
    numerator,
    denominator,
    base,
    hasFraction: sawPoint,
    pointPosition: pointPos + 1,
  };
}

/**
 * Parse an integer literal in any base 2..36 to a BigInt.
 *
 * Accepts signs, 0b/0o/0d/0x prefixes, radix# notation, Unicode base
 * subscripts and digit separators. A fractional literal is accepted only when
 * its value is an exact integer (for example "1.0" or "10.₂"); otherwise a
 * BaseError with code NOT_INTEGER is thrown.
 */
export function parseInteger(text, options = {}) {
  const parsed = parseLiteralInternal(text, options);
  if (parsed.denominator !== 1n) {
    throw new BaseError(
      'NOT_INTEGER',
      `"${text}" is not an integer literal`,
      { input: text, position: parsed.hasFraction ? parsed.pointPosition : 1 },
    );
  }
  return parsed.numerator;
}

/**
 * Parse an integer or fractional base literal to an exact reduced rational.
 * Returns { numerator, denominator, base }; denominator is always positive.
 */
export function parseRational(text, options = {}) {
  const parsed = parseLiteralInternal(text, options);
  return {
    numerator: parsed.numerator,
    denominator: parsed.denominator,
    base: parsed.base,
  };
}

/**
 * Parse a decimal number string, including scientific notation (1.5e-3), to
 * an exact reduced rational. This is decimal-only: prefixed literals such as
 * 0xFF are rejected. The exponent magnitude is limited by options.maxExponent
 * (default 100000) so malformed input cannot allocate unbounded BigInts.
 */
export function parseDecimal(text, options = {}) {
  if (typeof text !== 'string') {
    throw new TypeError('Decimal literal must be a string');
  }
  const input = text;
  const { start, end } = trimBounds(input);
  if (start >= end) {
    throw new BaseError('EMPTY', 'Expected a decimal number', { position: 0, input });
  }
  let i = start;
  let negative = false;
  if (input[i] === '+' || input[i] === '-' || input[i] === '\u2212') {
    negative = input[i] !== '+';
    i++;
    if (i >= end) {
      throw new BaseError('INVALID_SYNTAX', `Missing digits after sign at position ${i + 1}`, { position: i + 1, input });
    }
  }

  const digits = [];
  let sawPoint = false;
  let pointPos = -1;
  let sawDigit = false;
  let prevWasDigit = false;
  let j = i;

  while (j < end) {
    const ch = input[j];
    if (ch === 'e' || ch === 'E') break;
    if (ch === '.') {
      if (sawPoint) {
        throw new BaseError('INVALID_SYNTAX', `Unexpected second decimal point at position ${j + 1}`, { position: j + 1, input });
      }
      sawPoint = true;
      pointPos = j;
      prevWasDigit = false;
      j++;
      continue;
    }
    if (isSeparator(ch)) {
      if (!prevWasDigit || j + 1 >= end || !(input[j + 1] >= '0' && input[j + 1] <= '9')) {
        throw new BaseError('SEPARATOR', `Misplaced digit separator at position ${j + 1}`, { position: j + 1, input });
      }
      prevWasDigit = false;
      j++;
      continue;
    }
    if (ch >= '0' && ch <= '9') {
      digits.push({ value: ch.charCodeAt(0) - 48, pos: j + 1, afterPoint: sawPoint });
      sawDigit = true;
      prevWasDigit = true;
      j++;
      continue;
    }
    throw new BaseError(
      'INVALID_DIGIT',
      `Invalid decimal digit "${ch}" at position ${j + 1}`,
      { position: j + 1, input, digit: ch },
    );
  }

  if (!sawDigit) {
    throw new BaseError('MISSING_DIGITS', 'Expected at least one digit', { position: Math.min(j + 1, end), input });
  }
  if (sawPoint && !digits.some(d => d.afterPoint)) {
    throw new BaseError(
      'MISSING_DIGITS',
      `Expected at least one digit after the decimal point at position ${pointPos + 1}`,
      { position: pointPos + 1, input },
    );
  }

  let exponent = 0;
  if (j < end && (input[j] === 'e' || input[j] === 'E')) {
    const expPos = j;
    j++;
    let expNegative = false;
    if (j < end && (input[j] === '+' || input[j] === '-' || input[j] === '\u2212')) {
      expNegative = input[j] !== '+';
      j++;
    }
    let expDigits = '';
    while (j < end && input[j] >= '0' && input[j] <= '9') {
      expDigits += input[j];
      j++;
    }
    if (expDigits.length === 0) {
      throw new BaseError('MISSING_DIGITS', `Expected exponent digits at position ${j + 1}`, { position: j + 1, input });
    }
    if (j < end) {
      throw new BaseError(
        'INVALID_SYNTAX',
        `Unexpected character "${input[j]}" after exponent at position ${j + 1}`,
        { position: j + 1, input },
      );
    }
    if (expDigits.replace(/^0+/, '').length > 7) {
      throw new BaseError('EXPONENT_RANGE', 'Exponent is too large', { position: expPos + 1, input });
    }
    exponent = Number(expDigits) * (expNegative ? -1 : 1);
    const maxExponent = options.maxExponent ?? 100000;
    if (!Number.isInteger(maxExponent) || maxExponent < 0) {
      throw new RangeError('maxExponent must be a non-negative integer');
    }
    if (Math.abs(exponent) > maxExponent) {
      throw new BaseError(
        'EXPONENT_RANGE',
        `Exponent ${exponent} is outside the supported range ±${maxExponent}`,
        { position: expPos + 1, input },
      );
    }
  }

  if (j < end) {
    throw new BaseError(
      'INVALID_SYNTAX',
      `Unexpected character "${input[j]}" at position ${j + 1}`,
      { position: j + 1, input },
    );
  }

  let intValue = 0n;
  let fracValue = 0n;
  let fracLength = 0;
  for (const d of digits) {
    if (d.afterPoint) {
      fracValue = fracValue * 10n + BigInt(d.value);
      fracLength++;
    } else {
      intValue = intValue * 10n + BigInt(d.value);
    }
  }

  let numerator = intValue * (10n ** BigInt(fracLength)) + fracValue;
  let denominator;
  const scale = fracLength - exponent;
  if (scale >= 0) {
    denominator = 10n ** BigInt(scale);
  } else {
    numerator *= 10n ** BigInt(-scale);
    denominator = 1n;
  }
  const g = gcdBig(numerator, denominator);
  numerator /= g;
  denominator /= g;
  if (negative && numerator !== 0n) numerator = -numerator;
  return { numerator, denominator };
}

/**
 * Parse any numeric literal accepted by the calculator into an exact reduced
 * rational { numerator, denominator, base }.
 *
 * A literal that carries an explicit base (0b/0o/0d/0x prefix, radix# form or
 * Unicode base subscript) or an explicit options.base is parsed by
 * parseRational(); everything else is parsed by parseDecimal(), so scientific
 * notation such as 1.5e-3 works. This is the single entry point a tokenizer or
 * expression evaluator needs for numeric literals.
 */
export function parseNumericLiteral(text, options = {}) {
  if (typeof text !== 'string') {
    throw new TypeError('Numeric literal must be a string');
  }
  const { start, end } = trimBounds(text);
  let i = start;
  if (i < end && (text[i] === '+' || text[i] === '-' || text[i] === '\u2212')) i++;
  const rest = text.slice(i, end);
  const explicitBase = !isAutoBase(options.base)
    || /^0[xXbBoOdD]/.test(rest)
    || /^[0-9]+#/.test(rest)
    || /[\u2080-\u2089]/.test(rest);
  if (explicitBase) return parseRational(text, options);
  const parsed = parseDecimal(text, options);
  return { numerator: parsed.numerator, denominator: parsed.denominator, base: 10 };
}

/* -------------------------------------------------------------------------- */
/* Value coercion                                                             */
/* -------------------------------------------------------------------------- */

/** Coerce a BigInt, safe integer number or integer literal string to BigInt. */
export function toBigInt(value, options = {}) {
  if (typeof value === 'bigint') return value;
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) {
      throw new BaseError('INVALID_NUMBER', 'Expected a finite integer', { input: String(value) });
    }
    if (!Number.isInteger(value)) {
      throw new BaseError('NOT_INTEGER', `${value} is not an integer`, { input: String(value) });
    }
    if (!Number.isSafeInteger(value)) {
      throw new BaseError(
        'UNSAFE_INTEGER',
        'Integer is outside the safe range; pass a BigInt or a decimal string instead',
        { input: String(value) },
      );
    }
    return BigInt(value);
  }
  if (typeof value === 'string') return parseInteger(value, options);
  throw new TypeError('Expected a BigInt, integer number or integer literal string');
}

/**
 * Coerce a rational input to { numerator, denominator } in lowest terms.
 * Accepts bigint, finite number, base-literal string, or an object with
 * numerator/denominator (also n/d for convenience) as bigint, number or string.
 */
export function toRational(value, options = {}) {
  if (typeof value === 'bigint') return { numerator: value, denominator: 1n };
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) {
      throw new BaseError('INVALID_NUMBER', 'Expected a finite number', { input: String(value) });
    }
    if (Number.isInteger(value) && Number.isSafeInteger(value)) {
      return { numerator: BigInt(value), denominator: 1n };
    }
    // Shortest round-trip decimal representation of the number.
    const parsed = parseDecimal(String(value));
    return { numerator: parsed.numerator, denominator: parsed.denominator };
  }
  if (typeof value === 'string') {
    const parsed = parseRational(value, { base: options.fromBase ?? 'auto' });
    return { numerator: parsed.numerator, denominator: parsed.denominator };
  }
  if (value && typeof value === 'object') {
    const numRaw = value.numerator !== undefined ? value.numerator : value.n;
    const denRaw = value.denominator !== undefined ? value.denominator : value.d;
    if (numRaw === undefined || denRaw === undefined) {
      throw new TypeError('Rational value requires numerator and denominator');
    }
    const part = raw => {
      if (typeof raw === 'bigint') return raw;
      if (typeof raw === 'number') return toBigInt(raw);
      if (typeof raw === 'string') return parseInteger(raw, { base: 10 });
      throw new TypeError('Rational numerator and denominator must be bigint, number or string');
    };
    let n = part(numRaw);
    let d = part(denRaw);
    if (d === 0n) {
      throw new BaseError('ZERO_DENOMINATOR', 'Denominator must not be zero');
    }
    if (d < 0n) {
      n = -n;
      d = -d;
    }
    const g = gcdBig(n, d);
    return { numerator: n / g, denominator: d / g };
  }
  throw new TypeError('Unsupported rational value');
}

/* -------------------------------------------------------------------------- */
/* Formatting                                                                 */
/* -------------------------------------------------------------------------- */

function groupDigits(digits, size, separator) {
  if (size <= 0 || digits.length <= size) return digits;
  let out = '';
  for (let i = 0; i < digits.length; i++) {
    if (i > 0 && (digits.length - i) % size === 0) out += separator;
    out += digits[i];
  }
  return out;
}

function normalizeRounding(mode) {
  if (typeof mode !== 'string') {
    throw new BaseError('INVALID_ROUNDING_MODE', 'Rounding mode must be a string');
  }
  const key = mode.trim().toLowerCase().replace(/_/g, '-');
  const canonical = ROUNDING_ALIASES[key];
  if (!canonical) {
    throw new BaseError(
      'INVALID_ROUNDING_MODE',
      `Unknown rounding mode "${mode}"; expected one of ${ROUNDING_MODES.join(', ')}`,
      { mode },
    );
  }
  return canonical;
}

/**
 * Format an integer in any base 2..36.
 *
 * Options:
 *   uppercase       A-Z digits (default true)
 *   prefix          add 0b / 0o / 0x for bases 2 / 8 / 16 (default false)
 *   minDigits       zero-pad the magnitude to at least this many digits
 *   group           group size for the integer part, 0 disables (default 0)
 *   groupSeparator  separator inserted between groups (default " ")
 *   showPlus        prefix positive values with "+" (default false)
 *   inputBase       base used to parse a string value (default "auto")
 */
export function formatInteger(value, base = 10, options = {}) {
  const radix = normalizeBase(base ?? 10);
  const {
    uppercase = true,
    prefix = false,
    minDigits = 0,
    group = 0,
    groupSeparator = ' ',
    showPlus = false,
    inputBase = 'auto',
  } = options;
  if (!Number.isInteger(minDigits) || minDigits < 0) {
    throw new RangeError('minDigits must be a non-negative integer');
  }
  if (!Number.isInteger(group) || group < 0) {
    throw new RangeError('group must be a non-negative integer');
  }
  if (typeof groupSeparator !== 'string') {
    throw new TypeError('groupSeparator must be a string');
  }

  const v = toBigInt(value, { base: inputBase });
  const negative = v < 0n;
  const magnitude = negative ? -v : v;
  let digits = magnitude.toString(radix);
  if (uppercase) digits = digits.toUpperCase();
  if (digits.length < minDigits) {
    digits = '0'.repeat(minDigits - digits.length) + digits;
  }
  if (group > 0) digits = groupDigits(digits, group, groupSeparator);
  const sign = negative ? '-' : (showPlus && v > 0n ? '+' : '');
  const pre = prefix ? (BASE_PREFIXES[radix] ?? '') : '';
  return sign + pre + digits;
}

function shouldRoundUp(remainder, denominator, mode, negative, lastDigit) {
  const twice = remainder * 2n;
  switch (mode) {
    case 'truncate':
      return false;
    case 'away-from-zero':
      return true;
    case 'ceil':
      return !negative;
    case 'floor':
      return negative;
    case 'half-up':
      return twice >= denominator;
    case 'half-down':
      return twice > denominator;
    case 'half-even':
      if (twice > denominator) return true;
      if (twice < denominator) return false;
      return lastDigit % 2 === 1;
    default:
      throw new BaseError('INVALID_ROUNDING_MODE', `Unknown rounding mode "${mode}"`);
  }
}

/**
 * Format a rational number in any base 2..36 with exact or rounded digits.
 *
 * Input: bigint, finite number, base-literal string (parsed in options.fromBase,
 * default "auto"), or { numerator, denominator } (also { n, d }).
 *
 * Options:
 *   precision        maximum fraction digits (default 20); when the expansion
 *                    terminates earlier the exact digits are used
 *   rounding         'half-up' (default), 'half-down', 'half-even',
 *                    'truncate', 'away-from-zero', 'ceil', 'floor'
 *   trim             drop trailing zero fraction digits (default true); when
 *                    false the fraction is padded to `precision` digits
 *   repeat           render a repeating expansion as 0.1(6); ignores precision
 *                    and rounding, terminates exactly
 *   maxCycle         safety limit on fraction digits explored while looking
 *                    for a repetend with repeat:true (default 10000)
 *   radixPoint       character between integer and fraction (default ".")
 *   uppercase, prefix, group, groupSeparator — as for formatInteger
 */
export function formatRational(value, base = 10, options = {}) {
  const radix = normalizeBase(base ?? 10);
  const {
    precision = DEFAULT_PRECISION,
    rounding = 'half-up',
    trim = true,
    repeat = false,
    maxCycle = 10000,
    radixPoint = '.',
    uppercase = true,
    prefix = false,
    group = 0,
    groupSeparator = ' ',
    fromBase = 'auto',
  } = options;
  if (!Number.isInteger(precision) || precision < 0) {
    throw new RangeError('precision must be a non-negative integer');
  }
  if (!Number.isInteger(maxCycle) || maxCycle < 1) {
    throw new RangeError('maxCycle must be a positive integer');
  }
  if (typeof radixPoint !== 'string' || radixPoint.length === 0) {
    throw new TypeError('radixPoint must be a non-empty string');
  }
  if (typeof groupSeparator !== 'string') {
    throw new TypeError('groupSeparator must be a string');
  }
  if (!Number.isInteger(group) || group < 0) {
    throw new RangeError('group must be a non-negative integer');
  }
  const mode = normalizeRounding(rounding);

  const rational = toRational(value, { fromBase });
  const negative = rational.numerator < 0n;
  const absNumerator = negative ? -rational.numerator : rational.numerator;
  const denominator = rational.denominator;
  const baseBig = BigInt(radix);

  const intPart = absNumerator / denominator;
  let remainder = absNumerator % denominator;

  const render = (intValue, fractionText, isZero) => {
    let intDigits = intValue.toString(radix);
    if (uppercase) intDigits = intDigits.toUpperCase();
    if (group > 0) intDigits = groupDigits(intDigits, group, groupSeparator);
    const sign = negative && !isZero ? '-' : '';
    const pre = prefix ? (BASE_PREFIXES[radix] ?? '') : '';
    return sign + pre + intDigits + (fractionText ? radixPoint + fractionText : '');
  };

  if (repeat) {
    const digits = [];
    const seen = new Map();
    let r = remainder;
    let cycleStart = -1;
    while (r !== 0n) {
      const prior = seen.get(r);
      if (prior !== undefined) {
        cycleStart = prior;
        break;
      }
      if (digits.length >= maxCycle) {
        throw new BaseError(
          'CYCLE_LIMIT',
          `No repetend found within ${maxCycle} fraction digits in base ${radix}`,
          { base: radix, maxCycle },
        );
      }
      seen.set(r, digits.length);
      const shifted = r * baseBig;
      digits.push(Number(shifted / denominator));
      r = shifted % denominator;
    }
    let fracText = '';
    if (digits.length > 0) {
      if (cycleStart >= 0) {
        const prefixDigits = digits.slice(0, cycleStart);
        const cycleDigits = digits.slice(cycleStart);
        fracText = prefixDigits.map(d => digitChar(d, uppercase)).join('')
          + '(' + cycleDigits.map(d => digitChar(d, uppercase)).join('') + ')';
      } else {
        fracText = digits.map(d => digitChar(d, uppercase)).join('');
      }
    }
    const isZero = intPart === 0n && digits.length === 0;
    return render(intPart, fracText, isZero);
  }

  const digits = [];
  let r = remainder;
  for (let k = 0; k < precision && r !== 0n; k++) {
    const shifted = r * baseBig;
    digits.push(Number(shifted / denominator));
    r = shifted % denominator;
  }

  let roundedUp = false;
  if (r !== 0n) {
    const lastDigit = digits.length > 0 ? digits[digits.length - 1] : Number(intPart % baseBig);
    roundedUp = shouldRoundUp(r, denominator, mode, negative, lastDigit);
  }

  let finalInt = intPart;
  if (roundedUp) {
    let carry = true;
    for (let i = digits.length - 1; i >= 0 && carry; i--) {
      digits[i] += 1;
      if (digits[i] >= radix) {
        digits[i] = 0;
      } else {
        carry = false;
      }
    }
    if (carry) finalInt += 1n;
  }

  if (!trim) {
    while (digits.length < precision) digits.push(0);
  } else {
    while (digits.length > 0 && digits[digits.length - 1] === 0) digits.pop();
  }

  const isZero = finalInt === 0n && digits.every(d => d === 0);
  const fracText = digits.map(d => digitChar(d, uppercase)).join('');
  return render(finalInt, fracText, isZero);
}

/**
 * Convert a base literal from one base to another. `fromBase` accepts the same
 * values as parseRational (including 'auto'), `toBase` is the output base, and
 * options are forwarded to formatRational.
 */
export function convertBase(text, fromBase, toBase, options = {}) {
  const parsed = parseRational(text, { base: fromBase });
  return formatRational(
    { numerator: parsed.numerator, denominator: parsed.denominator },
    toBase,
    options,
  );
}

/**
 * True when the rational's expansion in the given base terminates (the reduced
 * denominator has no prime factors other than those of the base).
 */
export function isTerminating(value, base = 10, options = {}) {
  const radix = normalizeBase(base ?? 10);
  const rational = toRational(value, { fromBase: options.fromBase ?? 'auto' });
  let d = rational.denominator;
  const baseBig = BigInt(radix);
  while (true) {
    const g = gcdBig(d, baseBig);
    if (g === 1n) break;
    d /= g;
  }
  return d === 1n;
}
