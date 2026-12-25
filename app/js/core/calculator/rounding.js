/**
 * Rounding modes shared by the exact and decimal layers.
 *
 * The names follow the widely used decimal-arithmetic convention:
 *
 *   half-even   nearest; exact ties go to the even neighbour (default)
 *   half-up     nearest; exact ties go away from zero
 *   half-down   nearest; exact ties go toward zero
 *   half-odd    nearest; exact ties go to the odd neighbour
 *   up          away from zero
 *   down        toward zero (alias: trunc)
 *   ceiling     toward +infinity (alias: ceil)
 *   floor       toward -infinity
 *
 * "Half-up" means ties away from zero, not toward +infinity; the directed
 * modes `ceiling` and `floor` cover the asymmetric cases.
 */

import { CalcError, ErrorCodes } from './errors.js';

export const ROUNDING_MODES = Object.freeze([
  'half-even', 'half-up', 'half-down', 'half-odd',
  'up', 'down', 'trunc', 'ceiling', 'floor',
]);

const ALIASES = new Map(Object.entries({
  'half-even': 'half-even',
  'half-up': 'half-up',
  'half-down': 'half-down',
  'half-odd': 'half-odd',
  'up': 'up',
  'down': 'down',
  'trunc': 'trunc',
  'ceiling': 'ceiling',
  'floor': 'floor',
  'bankers': 'half-even',
  'bankers-rounding': 'half-even',
  'half-away-from-zero': 'half-up',
  'half-toward-zero': 'half-down',
  'away-from-zero': 'up',
  'toward-zero': 'down',
  'truncate': 'trunc',
  'ceil': 'ceiling',
  'toward-positive': 'ceiling',
  'toward-negative': 'floor',
}));

/**
 * Resolve a rounding-mode name (case-insensitive, underscores accepted).
 * @param {string} [mode]
 * @returns {string}
 */
export function normalizeRounding(mode) {
  const raw = mode == null ? 'half-even' : String(mode).trim().toLowerCase().replace(/_/g, '-');
  const resolved = ALIASES.get(raw);
  if (!resolved) {
    throw new CalcError(ErrorCodes.INVALID_ROUNDING, `Unknown rounding mode "${mode}"`, { mode });
  }
  return resolved;
}

/**
 * Decide whether a magnitude is incremented at the rounding position.
 *
 * @param {string} rounding  rounding mode name
 * @param {object} state
 * @param {1|-1} state.sign          sign of the value being rounded
 * @param {-1|0|1} state.cmpHalf     comparison of the discarded tail with half an ulp
 *                                   (-1 below, 0 exact tie, 1 above)
 * @param {boolean} state.anyRemainder  true when anything non-zero is discarded
 * @param {0|1} state.lastDigit       parity of the last kept digit (0 even, 1 odd)
 * @returns {boolean}  true when the magnitude of the kept digits must grow by one ulp
 */
export function roundingIncrement(rounding, { sign, cmpHalf, anyRemainder, lastDigit }) {
  switch (normalizeRounding(rounding)) {
    case 'down':
    case 'trunc':
      return false;
    case 'up':
      return !!anyRemainder;
    case 'ceiling':
      return !!anyRemainder && sign > 0;
    case 'floor':
      return !!anyRemainder && sign < 0;
    case 'half-up':
      // cmpHalf === 0 is an exact tie; half-up sends ties away from zero.
      return cmpHalf >= 0;
    case 'half-down':
      return cmpHalf > 0;
    case 'half-even':
      return cmpHalf > 0 || (cmpHalf === 0 && lastDigit === 1);
    case 'half-odd':
      return cmpHalf > 0 || (cmpHalf === 0 && lastDigit === 0);
    default:
      // normalizeRounding has already validated the name.
      return false;
  }
}
