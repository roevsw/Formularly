/**
 * Fixed-width integer bit operations with two's-complement semantics.
 *
 * Pure ES module, no external dependencies. A word is stored as the canonical
 * unsigned BigInt bit pattern in [0, 2^width). Signed interpretation is a view
 * of that pattern (toSigned / formatWord), so results can be chained without
 * guessing whether an operand was signed.
 *
 * Word widths are arbitrary integers from 1 to MAX_WIDTH; 8, 16, 32 and 64
 * are exported as the common presets in WORD_SIZES. Operations wrap modulo
 * 2^width. Shift counts are non-negative and shift in zeros (or the sign bit
 * for arithmetic right shift); counts at or above the width produce 0 (or an
 * all-ones pattern for arithmetic right shift of a negative value). Rotations
 * reduce the count modulo the width.
 */

import {
  BaseError,
  formatInteger,
  normalizeBase,
  parseInteger,
  toBigInt,
} from './bases.js';

export const DEFAULT_WIDTH = 32;
export const MAX_WIDTH = 65536;
export const WORD_SIZES = Object.freeze([8, 16, 32, 64]);

/** Validate a word width; undefined selects DEFAULT_WIDTH. */
export function validateWidth(width) {
  if (width === undefined || width === null) return DEFAULT_WIDTH;
  if (typeof width !== 'number' || !Number.isInteger(width) || width < 1 || width > MAX_WIDTH) {
    throw new RangeError(`Word width must be an integer from 1 to ${MAX_WIDTH}`);
  }
  return width;
}

/** Bit mask with the low `width` bits set. */
export function maskOf(width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  return (1n << BigInt(w)) - 1n;
}

/** Modulus 2^width as a BigInt. */
export function modulusOf(width = DEFAULT_WIDTH) {
  return 1n << BigInt(validateWidth(width));
}

/** Range and mask information for a word width. */
export function wordInfo(width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  const modulus = 1n << BigInt(w);
  const half = modulus >> 1n;
  return {
    width: w,
    modulus,
    mask: modulus - 1n,
    minSigned: -half,
    maxSigned: half - 1n,
    maxUnsigned: modulus - 1n,
  };
}

function wrapBig(value, width) {
  const modulus = 1n << BigInt(width);
  const reduced = value % modulus;
  return reduced < 0n ? reduced + modulus : reduced;
}

/**
 * Coerce a BigInt, integer number or integer literal string to the canonical
 * unsigned width-bit pattern in [0, 2^width). Out-of-range values wrap modulo
 * 2^width. Options: base/inputBase for string literals (default "auto").
 */
export function coerceWord(value, width = DEFAULT_WIDTH, options = {}) {
  const w = validateWidth(width);
  let v;
  if (typeof value === 'string') {
    v = parseInteger(value, { base: options.base ?? options.inputBase ?? 'auto' });
  } else {
    v = toBigInt(value);
  }
  return wrapBig(v, w);
}

/** Alias for coerceWord: interpret a value as an unsigned width-bit word. */
export function toUnsigned(value, width = DEFAULT_WIDTH, options = {}) {
  return coerceWord(value, width, options);
}

/** Interpret a value as a signed two's-complement integer of the given width. */
export function toSigned(value, width = DEFAULT_WIDTH, options = {}) {
  const w = validateWidth(width);
  const u = coerceWord(value, w, options);
  const half = 1n << BigInt(w - 1);
  return u >= half ? u - (1n << BigInt(w)) : u;
}

/** True when the value's sign bit is set for the given width. */
export function isNegative(value, width = DEFAULT_WIDTH, options = {}) {
  return toSigned(value, width, options) < 0n;
}

/** True when a mathematical integer fits in a signed word of this width. */
export function fitsSigned(value, width = DEFAULT_WIDTH, options = {}) {
  const w = validateWidth(width);
  const v = typeof value === 'string' ? parseInteger(value, { base: options.base ?? 'auto' }) : toBigInt(value);
  const half = 1n << BigInt(w - 1);
  return v >= -half && v < half;
}

/** True when a mathematical integer fits in an unsigned word of this width. */
export function fitsUnsigned(value, width = DEFAULT_WIDTH, options = {}) {
  const w = validateWidth(width);
  const v = typeof value === 'string' ? parseInteger(value, { base: options.base ?? 'auto' }) : toBigInt(value);
  return v >= 0n && v < (1n << BigInt(w));
}

/* -------------------------------------------------------------------------- */
/* Bitwise logic                                                              */
/* -------------------------------------------------------------------------- */

/** Bitwise AND of two width-bit words; returns the unsigned bit pattern. */
export function bitAnd(a, b, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  return (coerceWord(a, w) & coerceWord(b, w)) & maskOf(w);
}

/** Bitwise OR of two width-bit words. */
export function bitOr(a, b, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  return (coerceWord(a, w) | coerceWord(b, w)) & maskOf(w);
}

/** Bitwise XOR of two width-bit words. */
export function bitXor(a, b, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  return (coerceWord(a, w) ^ coerceWord(b, w)) & maskOf(w);
}

/** Bitwise NOT (one's complement) within the given width. */
export function bitNot(a, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  return (~coerceWord(a, w)) & maskOf(w);
}

/** Bitwise NAND: NOT (a AND b). */
export function bitNand(a, b, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  return (~(coerceWord(a, w) & coerceWord(b, w))) & maskOf(w);
}

/** Bitwise NOR: NOT (a OR b). */
export function bitNor(a, b, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  return (~(coerceWord(a, w) | coerceWord(b, w))) & maskOf(w);
}

/** Bitwise XNOR: NOT (a XOR b). */
export function bitXnor(a, b, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  return (~(coerceWord(a, w) ^ coerceWord(b, w))) & maskOf(w);
}

/* -------------------------------------------------------------------------- */
/* Shifts and rotations                                                       */
/* -------------------------------------------------------------------------- */

function toShiftCount(count) {
  let n;
  if (typeof count === 'bigint') {
    n = count;
  } else if (typeof count === 'number') {
    if (!Number.isFinite(count) || !Number.isInteger(count)) {
      throw new RangeError('Shift count must be an integer');
    }
    n = BigInt(count);
  } else {
    throw new TypeError('Shift count must be an integer');
  }
  if (n < 0n) throw new RangeError('Shift count must not be negative');
  return n;
}

/** Left shift within the width; bits shifted out are discarded. */
export function shiftLeft(a, count, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  const u = coerceWord(a, w);
  const n = toShiftCount(count);
  if (n >= BigInt(w)) return 0n;
  return (u << n) & maskOf(w);
}

/** Logical (zero-filling) right shift. */
export function shiftRightLogical(a, count, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  const u = coerceWord(a, w);
  const n = toShiftCount(count);
  if (n >= BigInt(w)) return 0n;
  return u >> n;
}

/** Arithmetic (sign-extending) right shift; returns the unsigned bit pattern. */
export function shiftRightArithmetic(a, count, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  const u = coerceWord(a, w);
  const n = toShiftCount(count);
  const signed = toSigned(u, w);
  if (n >= BigInt(w)) return signed < 0n ? maskOf(w) : 0n;
  return (signed >> n) & maskOf(w);
}

function rotationCount(count, width) {
  const n = toShiftCount(count) % BigInt(width);
  return Number(n);
}

/** Rotate left by `count` bits; count is reduced modulo the width. */
export function rotateLeft(a, count, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  const u = coerceWord(a, w);
  const n = rotationCount(count, w);
  if (n === 0) return u;
  const mask = maskOf(w);
  return ((u << BigInt(n)) | (u >> BigInt(w - n))) & mask;
}

/** Rotate right by `count` bits; count is reduced modulo the width. */
export function rotateRight(a, count, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  const u = coerceWord(a, w);
  const n = rotationCount(count, w);
  if (n === 0) return u;
  const mask = maskOf(w);
  return ((u >> BigInt(n)) | (u << BigInt(w - n))) & mask;
}

/* -------------------------------------------------------------------------- */
/* Individual bits and population counts                                      */
/* -------------------------------------------------------------------------- */

function validateBitIndex(index, width) {
  let idx;
  if (typeof index === 'bigint') {
    if (index < 0n || index >= BigInt(width)) {
      throw new RangeError(`Bit index must be from 0 to ${width - 1}`);
    }
    idx = Number(index);
  } else if (typeof index === 'number' && Number.isInteger(index)) {
    if (index < 0 || index >= width) {
      throw new RangeError(`Bit index must be from 0 to ${width - 1}`);
    }
    idx = index;
  } else {
    throw new TypeError('Bit index must be an integer');
  }
  return idx;
}

/** Bit at position index (0 = least significant): 0n or 1n. */
export function bitAt(a, index, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  const idx = validateBitIndex(index, w);
  return (coerceWord(a, w) >> BigInt(idx)) & 1n;
}

/** Bit at position index as a boolean. */
export function testBit(a, index, width = DEFAULT_WIDTH) {
  return bitAt(a, index, width) === 1n;
}

/** Return a copy with bit index set. */
export function setBit(a, index, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  const idx = validateBitIndex(index, w);
  return (coerceWord(a, w) | (1n << BigInt(idx))) & maskOf(w);
}

/** Return a copy with bit index cleared. */
export function clearBit(a, index, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  const idx = validateBitIndex(index, w);
  return (coerceWord(a, w) & ~(1n << BigInt(idx))) & maskOf(w);
}

/** Return a copy with bit index inverted. */
export function toggleBit(a, index, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  const idx = validateBitIndex(index, w);
  return (coerceWord(a, w) ^ (1n << BigInt(idx))) & maskOf(w);
}

/** Number of set bits in the unsigned word pattern. */
export function popcount(a, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  let u = coerceWord(a, w);
  let count = 0;
  while (u !== 0n) {
    u &= u - 1n;
    count++;
  }
  return count;
}

/** Number of significant bits in the unsigned word pattern (0 for zero). */
export function bitLength(a, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  const u = coerceWord(a, w);
  return u === 0n ? 0 : u.toString(2).length;
}

/** Number of leading zero bits in the width-bit pattern. */
export function leadingZeros(a, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  return w - bitLength(a, w);
}

/** Number of trailing zero bits in the width-bit pattern (width for zero). */
export function trailingZeros(a, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  const u = coerceWord(a, w);
  if (u === 0n) return w;
  return (u & -u).toString(2).length - 1;
}

/* -------------------------------------------------------------------------- */
/* Wrapping arithmetic                                                        */
/* -------------------------------------------------------------------------- */

/** Addition modulo 2^width. */
export function addWrap(a, b, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  return (coerceWord(a, w) + coerceWord(b, w)) & maskOf(w);
}

/** Subtraction modulo 2^width. */
export function subWrap(a, b, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  return wrapBig(coerceWord(a, w) - coerceWord(b, w), w);
}

/** Multiplication modulo 2^width. */
export function mulWrap(a, b, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  return (coerceWord(a, w) * coerceWord(b, w)) & maskOf(w);
}

/** Two's-complement negation modulo 2^width. */
export function negWrap(a, width = DEFAULT_WIDTH) {
  const w = validateWidth(width);
  return wrapBig(-coerceWord(a, w), w);
}

/* -------------------------------------------------------------------------- */
/* Word literals and display                                                  */
/* -------------------------------------------------------------------------- */

/**
 * Parse a literal into a width-bit word.
 *
 * Options: base (default "auto"; prefixes such as 0x and 0b are understood),
 * signed (default true — return the signed interpretation), wrap (default
 * true — out-of-range values wrap modulo 2^width; when false a RangeError is
 * thrown instead).
 */
export function parseWord(text, width = DEFAULT_WIDTH, options = {}) {
  const w = validateWidth(width);
  const { base = 'auto', signed = true, wrap = true } = options;
  const v = typeof text === 'string' ? parseInteger(text, { base }) : toBigInt(text);
  if (!wrap) {
    if (signed) {
      if (!fitsSigned(v, w)) {
        throw new RangeError(`Value ${v} does not fit in a signed ${w}-bit word`);
      }
    } else if (!fitsUnsigned(v, w)) {
      throw new RangeError(`Value ${v} does not fit in an unsigned ${w}-bit word`);
    }
  }
  const u = coerceWord(v, w);
  return signed ? toSigned(u, w) : u;
}

function digitsForWidth(bits, radix) {
  if (bits <= 0) return 0;
  const target = 1n << BigInt(bits);
  const baseBig = BigInt(radix);
  let capacity = 1n;
  let digits = 0;
  while (capacity < target) {
    capacity *= baseBig;
    digits++;
  }
  return digits;
}

/**
 * Format a width-bit word for display.
 *
 * Options:
 *   base        output base, default 10 (number or name: 2/'bin', 16/'hex', …)
 *   signed      interpret the word as signed two's complement (default true)
 *   pattern     'twos-complement' (default) or 'sign-magnitude'; in decimal the
 *               signed value is printed either way
 *   uppercase   A-Z digits (default true)
 *   prefix      0b / 0o / 0x for bases 2 / 8 / 16 (default false)
 *   pad         pad non-decimal patterns to the full word width (default false)
 *   minDigits   explicit minimum digit count for the magnitude
 *   group       group size for digits (default 0)
 *   groupSeparator separator for groups (default " ")
 *   inputBase   base used to parse a string value (default "auto")
 *
 * In bases other than 10 a signed word is shown as its full bit pattern in
 * two's-complement form (for example -1 in an 8-bit word is FF in hex and
 * 11111111 in binary), matching programmer-calculator display.
 */
export function formatWord(value, width = DEFAULT_WIDTH, options = {}) {
  const w = validateWidth(width);
  const {
    base = 10,
    signed = true,
    pattern = 'twos-complement',
    uppercase = true,
    prefix = false,
    pad = false,
    minDigits,
    group = 0,
    groupSeparator = ' ',
    inputBase = 'auto',
  } = options;
  const radix = normalizeBase(base ?? 10);
  if (pattern !== 'twos-complement' && pattern !== 'sign-magnitude') {
    throw new BaseError(
      'INVALID_PATTERN',
      `Unknown word display pattern "${pattern}"; expected twos-complement or sign-magnitude`,
      { pattern },
    );
  }
  if (minDigits !== undefined && (!Number.isInteger(minDigits) || minDigits < 0)) {
    throw new RangeError('minDigits must be a non-negative integer');
  }
  const u = coerceWord(value, w, { base: inputBase });

  if (radix === 10) {
    const v = signed ? toSigned(u, w) : u;
    return formatInteger(v, 10, {
      uppercase,
      prefix,
      minDigits: minDigits ?? 0,
      group,
      groupSeparator,
    });
  }

  if (signed && pattern === 'twos-complement') {
    const full = digitsForWidth(w, radix);
    const md = minDigits !== undefined ? minDigits : (pad ? full : 0);
    return formatInteger(u, radix, {
      uppercase,
      prefix,
      minDigits: md,
      group,
      groupSeparator,
    });
  }

  if (!signed) {
    const full = digitsForWidth(w, radix);
    const md = minDigits !== undefined ? minDigits : (pad ? full : 0);
    return formatInteger(u, radix, {
      uppercase,
      prefix,
      minDigits: md,
      group,
      groupSeparator,
    });
  }

  // Signed sign-magnitude display (a sign and w-1 magnitude bits).
  const s = toSigned(u, w);
  const full = digitsForWidth(w - 1, radix);
  const md = minDigits !== undefined ? minDigits : (pad ? full : 0);
  return formatInteger(s, radix, {
    uppercase,
    prefix,
    minDigits: md,
    group,
    groupSeparator,
  });
}

/**
 * Format one word in all four programmer-calculator bases at once.
 * Returns { bin, oct, dec, hex }.
 */
export function formatWordAll(value, width = DEFAULT_WIDTH, options = {}) {
  const w = validateWidth(width);
  const {
    signed = true,
    uppercase = true,
    pad = false,
    group = 0,
    groupSeparator = ' ',
    inputBase = 'auto',
  } = options;
  const u = coerceWord(value, w, { base: inputBase });
  return {
    bin: formatWord(u, w, { base: 2, signed, uppercase, pad, group, groupSeparator }),
    oct: formatWord(u, w, { base: 8, signed, uppercase, pad, group, groupSeparator }),
    dec: formatWord(u, w, { base: 10, signed, uppercase, pad, group, groupSeparator }),
    hex: formatWord(u, w, { base: 16, signed, uppercase, pad, group, groupSeparator }),
  };
}

/* Short aliases for assembly-style call sites. */
export const band = bitAnd;
export const bor = bitOr;
export const bxor = bitXor;
export const bnot = bitNot;
export const shl = shiftLeft;
export const shr = shiftRightLogical;
export const sar = shiftRightArithmetic;
export const rol = rotateLeft;
export const ror = rotateRight;
